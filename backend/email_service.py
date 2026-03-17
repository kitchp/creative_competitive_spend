"""
Email delivery service — no Streamlit dependency.

send_email_batch() splits the result DataFrame into as many parts as needed
so that no single attachment exceeds MAX_ATTACHMENT_MB (default 20 MB).

Splitting strategy
------------------
1. Write the full DataFrame to a temp file and measure the real file size.
2. If it fits in one email → send it.
3. If not → derive bytes-per-row from the measured size, apply a 15%
   safety margin, compute rows-per-chunk, then write and verify every chunk.
   Any chunk that still exceeds the limit is bisected recursively so the
   guarantee always holds regardless of data skew.
4. Each chunk is attached as a clearly named file:
     ai_detection_results_part_1_of_4.xlsx
   and the subject / body include the part index, row range, and total.
"""

import json
import logging
import math
import os
import smtplib
import tempfile
import time
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd

logger = logging.getLogger(__name__)

MAX_ATTACHMENT_MB: float = 20.0   # stay well inside Gmail's 25 MB hard limit
SMTP_SEND_DELAY: float = 2.0      # seconds between emails (rate-limit safety)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _file_size_mb(path: str) -> float:
    try:
        return os.path.getsize(path) / (1024 * 1024)
    except OSError:
        return 0.0


def _write_chunk(df: pd.DataFrame, path: str) -> None:
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Results")


def _split_dataframe(df: pd.DataFrame, max_mb: float) -> List[pd.DataFrame]:
    """
    Return a list of DataFrame chunks that each produce an xlsx file
    no larger than *max_mb* when written.

    Uses the actual measured size of the full DataFrame to derive the
    initial rows-per-chunk estimate, then verifies every chunk and
    bisects any that are still over the limit.
    """
    if df.empty:
        return [df]

    # Measure the full file size once
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        full_path = tmp.name
    try:
        _write_chunk(df, full_path)
        full_mb = _file_size_mb(full_path)
    finally:
        _safe_delete(full_path)

    if full_mb <= max_mb:
        return [df]

    # Derive rows-per-chunk from real byte density (with 15% safety margin)
    total_rows = len(df)
    bytes_per_row = (full_mb * 1024 * 1024) / total_rows
    max_bytes = max_mb * 1024 * 1024 * 0.85          # 15% headroom
    rows_per_chunk = max(1, int(max_bytes / bytes_per_row))

    # Build initial chunks
    chunks: List[pd.DataFrame] = []
    start = 0
    while start < total_rows:
        chunks.append(df.iloc[start : start + rows_per_chunk].copy())
        start += rows_per_chunk

    # Verify each chunk and bisect any that are still over the limit
    verified: List[pd.DataFrame] = []
    pending = chunks
    while pending:
        chunk = pending.pop(0)
        with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
            p = tmp.name
        try:
            _write_chunk(chunk, p)
            size = _file_size_mb(p)
        finally:
            _safe_delete(p)

        if size <= max_mb or len(chunk) == 1:
            verified.append(chunk)
        else:
            # Bisect
            mid = len(chunk) // 2
            pending.insert(0, chunk.iloc[mid:].copy())
            pending.insert(0, chunk.iloc[:mid].copy())

    return verified


def _safe_delete(path: str) -> None:
    try:
        if os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass


def _load_smtp_config(config_path: str) -> Optional[dict]:
    if not os.path.exists(config_path):
        logger.error("Config file not found: %s", config_path)
        return None
    try:
        with open(config_path) as f:
            return json.load(f)
    except Exception as exc:
        logger.error("Failed to parse config: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def send_email(
    to_email: str,
    subject: str,
    body: str,
    attachment_path: Optional[str] = None,
    config_path: str = "permissions/config.json",
    attachment_filename: Optional[str] = None,
) -> bool:
    """
    Send a single email, optionally with one attachment.

    *attachment_filename* lets you override the on-disk temp-file name with
    something meaningful (e.g. ``ai_detection_results_part_1_of_4.xlsx``).
    """
    config = _load_smtp_config(config_path)
    if not config:
        return False

    smtp_server   = config.get("smtp_server", "smtp.gmail.com")
    smtp_port     = int(config.get("smtp_port", 587))
    sender_email  = config.get("sender_email", "")
    sender_pass   = config.get("sender_password", "")

    if not sender_email or not sender_pass:
        logger.error("sender_email / sender_password missing from config.json")
        return False

    if attachment_path and os.path.exists(attachment_path):
        size = _file_size_mb(attachment_path)
        if size > 25:
            logger.error("Attachment %.2f MB exceeds Gmail 25 MB limit", size)
            return False

    msg = MIMEMultipart()
    msg["From"]    = sender_email
    msg["To"]      = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    if attachment_path and os.path.exists(attachment_path):
        filename = attachment_filename or Path(attachment_path).name
        with open(attachment_path, "rb") as f:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(f.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{filename}"')
        msg.attach(part)

    try:
        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()
        server.login(sender_email, sender_pass)
        server.sendmail(sender_email, to_email, msg.as_string())
        server.quit()
        logger.info("Email sent to %s: %s", to_email, subject)
        return True
    except Exception as exc:
        logger.error("SMTP error sending to %s: %s", to_email, exc)
        return False


def send_email_batch(
    to_email: str,
    base_subject: str,
    base_body: str,
    df: pd.DataFrame,
    config_path: str = "permissions/config.json",
    max_size_mb: float = MAX_ATTACHMENT_MB,
) -> Tuple[int, int, Optional[str]]:
    """
    Send *df* as one or more emails so that no attachment exceeds
    *max_size_mb*.  File sizes are measured from actual written xlsx files,
    not estimated from row counts.

    Returns ``(emails_sent, total_parts, error_message_or_None)``.
    """
    try:
        chunks = _split_dataframe(df, max_size_mb)
        total_parts   = len(chunks)
        total_rows    = len(df)
        success_count = 0
        temp_files: List[str] = []

        for part_num, chunk in enumerate(chunks, start=1):
            start_row = sum(len(c) for c in chunks[:part_num - 1]) + 1
            end_row   = start_row + len(chunk) - 1

            # Descriptive attachment filename
            if total_parts == 1:
                attach_name = "ai_detection_results.xlsx"
            else:
                attach_name = f"ai_detection_results_part_{part_num}_of_{total_parts}.xlsx"

            # Write chunk to a named temp file
            with tempfile.NamedTemporaryFile(
                delete=False, suffix=".xlsx", prefix=f"part{part_num}_"
            ) as tmp:
                tmp_path = tmp.name
            temp_files.append(tmp_path)
            _write_chunk(chunk, tmp_path)

            chunk_mb = _file_size_mb(tmp_path)

            if total_parts == 1:
                subject = base_subject
                body    = base_body
            else:
                subject = f"{base_subject} — Part {part_num} of {total_parts}"
                body = (
                    f"{base_body}\n\n"
                    f"{'─' * 40}\n"
                    f"Part {part_num} of {total_parts}\n"
                    f"Rows {start_row:,} – {end_row:,}  (of {total_rows:,} total)\n"
                    f"Attachment size: {chunk_mb:.1f} MB\n"
                )

            logger.info(
                "Sending part %d/%d (%d rows, %.1f MB) to %s",
                part_num, total_parts, len(chunk), chunk_mb, to_email,
            )

            if send_email(
                to_email, subject, body, tmp_path, config_path,
                attachment_filename=attach_name,
            ):
                success_count += 1
                if part_num < total_parts:
                    time.sleep(SMTP_SEND_DELAY)
            else:
                logger.error("Failed to send part %d/%d", part_num, total_parts)

        for f in temp_files:
            _safe_delete(f)

        if success_count == total_parts:
            return (success_count, total_parts, None)
        return (
            success_count,
            total_parts,
            f"Only {success_count} of {total_parts} parts sent successfully",
        )

    except Exception as exc:
        logger.exception("Unexpected error in send_email_batch")
        return (0, 0, str(exc))
