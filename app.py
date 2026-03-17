#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Streamlit Application for Meta Competitive Spend Categorisation 2.0
AI Detection Pipeline with Email Delivery
"""

import streamlit as st
import pandas as pd
import time
import os
import tempfile
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from pathlib import Path
import logging
from datetime import datetime
from io import BytesIO

from ai_detection_consolidated import load_excel_data
from core.orchestrator import run_pipeline

log_dir = Path("logs")
log_dir.mkdir(exist_ok=True)
log_filename = f"app_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
log_file = log_dir / log_filename

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),  # Console output
        logging.FileHandler(log_file, encoding='utf-8')  # File output
    ],
    force=True
)
logger = logging.getLogger(__name__)
logger.info(f"Logging initialized - logs will be saved to: {log_file}")

# Page configuration
st.set_page_config(
    page_title="AI Creative Detection",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for better styling
st.markdown("""
    <style>
    .main-header {
        font-size: 2.5rem;
        font-weight: bold;
        color: #1f77b4;
        text-align: center;
        margin-bottom: 2rem;
    }
    .info-box {
        padding: 1rem;
        border-radius: 0.5rem;
        background-color: #f0f2f6;
        margin: 1rem 0;
    }
    .success-box {
        padding: 1rem;
        border-radius: 0.5rem;
        background-color: #d4edda;
        border: 1px solid #c3e6cb;
        margin: 1rem 0;
    }
    .error-box {
        padding: 1rem;
        border-radius: 0.5rem;
        background-color: #f8d7da;
        border: 1px solid #f5c6cb;
        margin: 1rem 0;
    }
    </style>
    """, unsafe_allow_html=True)

def get_file_size_mb(file_path):
    """Get file size in megabytes."""
    if not os.path.exists(file_path):
        return 0
    return os.path.getsize(file_path) / (1024 * 1024)

def _write_df_to_xlsx(df: pd.DataFrame, path: str) -> None:
    with pd.ExcelWriter(path, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Results')


def _split_dataframe(df: pd.DataFrame, max_mb: float) -> list:
    """
    Return a list of DataFrame slices that each produce an xlsx attachment
    no larger than *max_mb*.  Sizes are measured from real written files;
    any chunk that is still over the limit after the initial split is
    bisected recursively until it fits.
    """
    if df.empty:
        return [df]

    with tempfile.NamedTemporaryFile(delete=False, suffix='.xlsx') as tmp:
        full_path = tmp.name
    try:
        _write_df_to_xlsx(df, full_path)
        full_mb = get_file_size_mb(full_path)
    finally:
        try:
            os.unlink(full_path)
        except Exception:
            pass

    if full_mb <= max_mb:
        return [df]

    total_rows = len(df)
    bytes_per_row = (full_mb * 1024 * 1024) / total_rows
    max_bytes = max_mb * 1024 * 1024 * 0.85          # 15% safety margin
    rows_per_chunk = max(1, int(max_bytes / bytes_per_row))

    # Build initial chunks then verify each one
    pending = [
        df.iloc[s : s + rows_per_chunk].copy()
        for s in range(0, total_rows, rows_per_chunk)
    ]
    verified = []
    while pending:
        chunk = pending.pop(0)
        with tempfile.NamedTemporaryFile(delete=False, suffix='.xlsx') as tmp:
            p = tmp.name
        try:
            _write_df_to_xlsx(chunk, p)
            chunk_mb = get_file_size_mb(p)
        finally:
            try:
                os.unlink(p)
            except Exception:
                pass
        if chunk_mb <= max_mb or len(chunk) == 1:
            verified.append(chunk)
        else:
            mid = len(chunk) // 2
            pending.insert(0, chunk.iloc[mid:].copy())
            pending.insert(0, chunk.iloc[:mid].copy())

    return verified


def send_email(to_email, subject, body, attachment_path=None, attachment_filename=None):
    """Send a single email with an optional attachment."""
    try:
        import json as _json
        config_path = "permissions/config.json"
        if not os.path.exists(config_path):
            logger.error(f"Config file not found: {config_path}")
            return False
        with open(config_path) as f:
            config = _json.load(f)

        smtp_server   = config.get('smtp_server', 'smtp.gmail.com')
        smtp_port     = config.get('smtp_port', 587)
        sender_email  = config.get('sender_email', '')
        sender_pass   = config.get('sender_password', '')

        if not sender_email or not sender_pass:
            logger.error("sender_email / sender_password missing from config.json")
            return False

        if attachment_path and os.path.exists(attachment_path):
            if get_file_size_mb(attachment_path) > 25:
                logger.error("Attachment exceeds Gmail 25 MB limit")
                return False

        msg = MIMEMultipart()
        msg['From']    = sender_email
        msg['To']      = to_email
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))

        if attachment_path and os.path.exists(attachment_path):
            fname = attachment_filename or os.path.basename(attachment_path)
            with open(attachment_path, "rb") as f:
                part = MIMEBase('application', 'octet-stream')
                part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header('Content-Disposition', f'attachment; filename="{fname}"')
            msg.attach(part)

        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()
        server.login(sender_email, sender_pass)
        server.sendmail(sender_email, to_email, msg.as_string())
        server.quit()

        logger.info(f"Email sent to {to_email}: {subject}")
        return True

    except Exception as e:
        logger.error(f"Error sending email: {e}")
        return False


def send_email_batch(to_email, base_subject, base_body, df, max_size_mb=20):
    """
    Send *df* as one or more emails so no attachment exceeds *max_size_mb*.
    File sizes are measured from real written xlsx files.
    Returns (emails_sent, total_parts, error_or_None).
    """
    try:
        chunks      = _split_dataframe(df, max_size_mb)
        total_parts = len(chunks)
        total_rows  = len(df)
        success_count = 0
        temp_files: list = []

        for part_num, chunk in enumerate(chunks, start=1):
            start_row = sum(len(c) for c in chunks[:part_num - 1]) + 1
            end_row   = start_row + len(chunk) - 1

            if total_parts == 1:
                attach_name = "ai_detection_results.xlsx"
                subject     = base_subject
                body        = base_body
            else:
                attach_name = f"ai_detection_results_part_{part_num}_of_{total_parts}.xlsx"
                subject     = f"{base_subject} — Part {part_num} of {total_parts}"
                body = (
                    f"{base_body}\n\n"
                    f"{'─' * 40}\n"
                    f"Part {part_num} of {total_parts}\n"
                    f"Rows {start_row:,} – {end_row:,}  (of {total_rows:,} total)\n"
                )

            with tempfile.NamedTemporaryFile(
                delete=False, suffix='.xlsx', prefix=f'part{part_num}_'
            ) as tmp:
                tmp_path = tmp.name
            temp_files.append(tmp_path)
            _write_df_to_xlsx(chunk, tmp_path)

            logger.info(
                f"Sending part {part_num}/{total_parts} "
                f"({len(chunk)} rows, {get_file_size_mb(tmp_path):.1f} MB)…"
            )
            if send_email(to_email, subject, body, tmp_path,
                          attachment_filename=attach_name):
                success_count += 1
                if part_num < total_parts:
                    time.sleep(2)
            else:
                logger.error(f"Failed to send part {part_num}/{total_parts}")

        for f in temp_files:
            try:
                if os.path.exists(f):
                    os.unlink(f)
            except Exception:
                pass

        if success_count == total_parts:
            return (success_count, total_parts, None)
        return (success_count, total_parts,
                f"Only {success_count} of {total_parts} parts sent")

    except Exception as e:
        logger.error(f"Error in send_email_batch: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return (0, 0, str(e))

def process_file(uploaded_file, user_email, progress_bar, status_text):
    """
    Process the uploaded Excel file and return results.
    
    Args:
        uploaded_file: Uploaded file object
        user_email: User's email address
        progress_bar: Streamlit progress bar
        status_text: Streamlit status text placeholder
    """
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix='.xlsx') as tmp_file:
            tmp_file.write(uploaded_file.getvalue())
            tmp_file_path = tmp_file.name

        status_text.text("📊 Loading Excel file...")
        progress_bar.progress(5)

        df = load_excel_data(tmp_file_path)
        total_rows = len(df)
        
        status_text.text(f"📊 Loaded {total_rows} rows. Starting AI detection...")
        progress_bar.progress(10)
        
        config_file = "permissions/config.json"

        status_text.text(f"🚀 Processing {total_rows} rows — starting 15 parallel browser sessions…")
        progress_bar.progress(10)

        def progress_callback(stage: str, done: int, total: int) -> None:
            if stage == "browser_init":
                pct = 10 + int((done / max(total, 1)) * 10)
                status_text.text(f"🌐 Starting browser sessions: {done}/{total} ready")
                progress_bar.progress(min(pct, 90))
            elif stage == "browser":
                status_text.text(f"✅ All {done} browser sessions ready — processing rows…")
                progress_bar.progress(20)
            elif stage == "keyword":
                status_text.text(f"🔍 Keyword pre-filter: {done} instant matches found")
            elif stage == "download":
                pct = 20 + int((done / max(total, 1)) * 70)
                status_text.text(f"⬇️ Downloading & analysing: {done}/{total} rows")
                progress_bar.progress(min(pct, 90))

        final_df = run_pipeline(
            df=df,
            config_file=config_file,
            link_col="link",
            creative_col="creative",
            product_col="product",
            progress_cb=progress_callback,
            pool_size=15,
        )
        
        # Save results to temporary file
        output_filename = f"ai_detection_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        output_path = os.path.join(tempfile.gettempdir(), output_filename)
        
        # Use ExcelWriter to properly save Excel file
        with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
            final_df.to_excel(writer, index=False, sheet_name='Results')
        
        status_text.text("📧 Preparing email...")
        progress_bar.progress(95)
        
        # Prepare email
        ai_count = len(final_df[final_df['Is AI'] == 'Yes'])
        non_ai_count = len(final_df[final_df['Is AI'] == 'No'])
        
        email_subject = f"AI Detection Results - {total_rows} Creatives Processed"
        email_body = f"""
Hello,

Your AI detection analysis has been completed successfully!

Results Summary:
- Total creatives processed: {total_rows}
- AI-related creatives detected: {ai_count} ({ai_count/total_rows*100:.1f}%)
- Non-AI creatives: {non_ai_count} ({non_ai_count/total_rows*100:.1f}%)

The detailed results are attached in the Excel file(s).

Detection Methods Used:
- Keyword/Brand detection
- OCR (Image and Video frame analysis)
- LLM analysis for context-aware detection

Thank you for using the AI Creative Detection System!

Best regards,
AI Detection Pipeline
        """
        
        file_size_mb = get_file_size_mb(output_path)
        status_text.text(f"📧 Preparing email (file size: {file_size_mb:.2f} MB)...")

        success_count, total_parts, error_msg = send_email_batch(
            to_email=user_email,
            base_subject=email_subject,
            base_body=email_body,
            df=final_df,
            max_size_mb=20  # Gmail limit is 25 MB, we use 20 MB to be safe
        )
        
        if success_count > 0:
            if total_parts > 1:
                status_text.text(f"✅ Processing complete! Sent {success_count} of {total_parts} emails successfully.")
                st.success(f"📧 **Email Sent**: Results split into {total_parts} emails due to file size. All {success_count} emails sent successfully!")
            else:
                status_text.text("✅ Processing complete! Email sent successfully.")
                st.success("📧 **Email Sent**: Results sent successfully!")
            progress_bar.progress(100)
            
            try:
                os.unlink(tmp_file_path)
                if os.path.exists(output_path):
                    os.unlink(output_path)
            except Exception:
                pass
            
            return final_df, True, None
        else:
            status_text.text(f"⚠️ Processing complete but email failed. Results saved.")
            if error_msg:
                st.warning(f"⚠️ **Email Error**: {error_msg}")
            progress_bar.progress(100)
            return final_df, False, output_path
        
    except Exception as e:
        logger.error(f"Error processing file: {e}")
        import traceback
        traceback.print_exc()
        return None, False, str(e)

def main():
    """Main Streamlit application."""
    st.markdown('<h1 class="main-header">🤖 AI Creative Detection System</h1>', unsafe_allow_html=True)
    st.markdown("---")

    with st.sidebar:
        st.header("📋 Instructions")
        st.markdown("""
        1. **Upload Excel File**: Upload your Meta Competitive AI Data Excel file
        2. **Enter Email**: Provide your email address for results delivery
        3. **Process**: Click the process button to start analysis
        4. **Wait**: The system will process all creatives and email you the results
        
        **Note**: Processing time depends on the number of creatives. 
        Large files may take several hours.
        """)
        
        st.header("⚙️ Configuration")
        st.info("Ensure `permissions/config.json` contains:\n- Vivvix credentials\n- OpenAI API key\n- Email SMTP settings")
        
        st.header("📊 Detection Methods")
        st.markdown("""
        - **Keyword Detection**: Fast detection of AI terms
        - **OCR Analysis**: Text extraction from images/videos
        - **LLM Analysis**: Context-aware AI detection
        """)
    
    # Main content
    col1, col2 = st.columns([2, 1])
    
    with col1:
        st.header("📤 Upload & Process")
        
        # File upload
        uploaded_file = st.file_uploader(
            "Upload Excel File",
            type=['xlsx', 'xls'],
            help="Upload your Meta Competitive AI Data Excel file"
        )
        
        # Email input
        user_email = st.text_input(
            "Email Address",
            placeholder="your.email@example.com",
            help="Enter your email address to receive the results"
        )
        
        # Process button
        process_button = st.button(
            "🚀 Start Processing",
            type="primary",
            use_container_width=True,
            disabled=(uploaded_file is None or not user_email)
        )
    
    with col2:
        st.header("📈 Statistics")
        
        if 'results' in st.session_state and st.session_state.results is not None:
            results_df = st.session_state.results
            total = len(results_df)
            ai_count = len(results_df[results_df['Is AI'] == 'Yes'])
            
            st.metric("Total Processed", total)
            st.metric("AI Detected", ai_count)
            st.metric("Detection Rate", f"{ai_count/total*100:.1f}%")
            
            if 'ai_source' in results_df.columns:
                st.subheader("Detection Methods")
                ai_df = results_df[results_df['Is AI'] == 'Yes']
                if len(ai_df) > 0:
                    source_counts = ai_df['ai_source'].value_counts()
                    for source, count in source_counts.head(5).items():
                        st.text(f"{source}: {count}")

    if process_button:
        if not uploaded_file:
            st.error("❌ Please upload an Excel file")
            return

        if not user_email or '@' not in user_email:
            st.error("❌ Please enter a valid email address")
            return

        if 'processing' not in st.session_state:
            st.session_state.processing = False

        if st.session_state.processing:
            st.warning("⚠️ Processing is already in progress. Please wait...")
            return

        st.session_state.processing = True

        progress_bar = st.progress(0)
        status_text = st.empty()
        results_container = st.container()

        try:
            results_df, email_sent, error_or_path = process_file(
                uploaded_file,
                user_email,
                progress_bar,
                status_text
            )

            if results_df is not None:
                st.session_state.results = results_df
                st.session_state.processing = False

                if email_sent:
                    st.success("✅ Processing complete! Check your email for the results.")
                else:
                    if isinstance(error_or_path, str) and os.path.exists(error_or_path):
                        st.warning(f"⚠️ Processing complete but email failed. Results saved to: {error_or_path}")
                        with open(error_or_path, 'rb') as f:
                            file_data = f.read()
                        st.download_button(
                            label="📥 Download Results",
                            data=file_data,
                            file_name=os.path.basename(error_or_path),
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        )
                    else:
                        st.error(f"❌ Error: {error_or_path}")
                
                with results_container:
                    st.header("📊 Results Preview")

                    col1, col2, col3, col4 = st.columns(4)
                    total = len(results_df)
                    ai_count = len(results_df[results_df['Is AI'] == 'Yes'])
                    non_ai_count = len(results_df[results_df['Is AI'] == 'No'])

                    with col1:
                        st.metric("Total Rows", total)
                    with col2:
                        st.metric("AI Detected", ai_count)
                    with col3:
                        st.metric("Non-AI", non_ai_count)
                    with col4:
                        st.metric("Detection Rate", f"{ai_count/total*100:.1f}%")

                    if 'ai_source' in results_df.columns:
                        st.subheader("Detection Method Breakdown")
                        ai_df = results_df[results_df['Is AI'] == 'Yes']
                        if len(ai_df) > 0:
                            source_counts = ai_df['ai_source'].value_counts()
                            st.bar_chart(source_counts)
                            st.subheader("Top Detection Methods")
                            method_df = pd.DataFrame({
                                'Method': source_counts.index,
                                'Count': source_counts.values,
                                'Percentage': (source_counts.values / len(ai_df) * 100).round(1)
                            })
                            st.dataframe(method_df, use_container_width=True)

                    st.subheader("Sample Results")
                    display_cols = ['creative', 'product', 'Is AI', 'ai_source']
                    available_cols = [col for col in display_cols if col in results_df.columns]
                    st.dataframe(results_df[available_cols].head(20), use_container_width=True)

                    st.subheader("Download Results")
                    output = BytesIO()
                    with pd.ExcelWriter(output, engine='openpyxl') as writer:
                        results_df.to_excel(writer, index=False, sheet_name='Results')
                    output.seek(0)
                    st.download_button(
                        label="📥 Download Full Results (Excel)",
                        data=output.getvalue(),
                        file_name=f"ai_detection_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    )
            else:
                st.session_state.processing = False
                st.error(f"❌ Processing failed: {error_or_path}")
        
        except Exception as e:
            st.session_state.processing = False
            st.error(f"❌ An error occurred: {str(e)}")
            logger.error(f"Error in main: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    main()

