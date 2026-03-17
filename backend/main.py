#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FastAPI backend for AI Creative Detection System.

Endpoints:
  POST /api/jobs                  — Upload Excel, start pipeline, return job_id
  GET  /api/jobs/{id}             — Poll job status / summary
  GET  /api/jobs/{id}/stream      — SSE stream of live progress events
  GET  /api/jobs/{id}/download    — Download result .xlsx
  POST /api/jobs/{id}/email       — Re-send results email
  GET  /api/config/status         — Check if config.json is present & complete
  PUT  /api/config                — Update credentials in config.json
"""

import asyncio
import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncGenerator, Optional

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.email_service import send_email_batch
from backend.jobs import Job, JobStatus, JobStore

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
log_dir = Path("logs")
log_dir.mkdir(exist_ok=True)
log_file = log_dir / f"backend_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s  %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler(log_file, encoding="utf-8")],
    force=True,
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title="AI Creative Detection API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

job_store = JobStore()

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)
CONFIG_PATH = "permissions/config.json"
REQUIRED_CONFIG_KEYS = ["username", "password", "openai_api_key", "sender_email", "sender_password"]


# ---------------------------------------------------------------------------
# Background job runner (executes in its own daemon thread)
# ---------------------------------------------------------------------------

def _run_job(job_id: str, file_path: str, email: str) -> None:
    """Blocking pipeline runner — called from a daemon thread."""
    job = job_store.get(job_id)
    if job is None:
        return

    def push(pct: int, message: str) -> None:
        job.progress = pct
        job.message = message
        job.push_event({"type": "progress", "pct": pct, "message": message})
        logger.info("[%s] %3d%%  %s", job_id[:8], pct, message)

    job.status = JobStatus.RUNNING

    try:
        # Import here to avoid circular issues at module load
        from ai_detection_consolidated import load_excel_data
        from core.orchestrator import run_pipeline

        push(5, "Loading Excel file…")
        df = load_excel_data(file_path)
        total_rows = len(df)
        push(10, f"Loaded {total_rows} rows. Starting AI detection…")

        def progress_cb(stage: str, done: int, total: int) -> None:
            if stage == "browser_init":
                # Pool is starting up — N Chrome sessions logging in concurrently
                pct = 10 + int((done / max(total, 1)) * 10)
                push(pct, f"Starting browser sessions: {done}/{total} ready")
            elif stage == "browser":
                # All sessions ready — transition to processing
                push(20, f"All {done} browser sessions ready — processing rows…")
            elif stage == "keyword":
                # Phase 1 fast-path results
                push(12, f"Keyword pre-filter: {done} instant matches found")
            elif stage == "download":
                pct = 20 + int((done / max(total, 1)) * 70)
                push(pct, f"Processing: {done}/{total} rows complete")

        final_df = run_pipeline(
            df=df,
            config_file=CONFIG_PATH,
            link_col="link",
            creative_col="creative",
            product_col="product",
            progress_cb=progress_cb,
            pool_size=15,  # 15 persistent Chrome sessions running in parallel
        )

        push(91, "Saving results…")

        output_dir = UPLOAD_DIR / job_id
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = str(output_dir / "results.xlsx")
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            final_df.to_excel(writer, index=False, sheet_name="Results")
        job.output_path = output_path

        ai_count = int((final_df["Is AI"] == "Yes").sum())
        non_ai_count = int((final_df["Is AI"] == "No").sum())
        unclear_count = int((final_df["Is AI"] == "unclear").sum())
        source_breakdown: dict = {}
        if "ai_source" in final_df.columns:
            ai_df = final_df[final_df["Is AI"] == "Yes"]
            if len(ai_df):
                source_breakdown = ai_df["ai_source"].value_counts().to_dict()

        job.summary = {
            "total": total_rows,
            "ai_count": ai_count,
            "non_ai_count": non_ai_count,
            "unclear_count": unclear_count,
            "detection_rate": round(ai_count / max(total_rows, 1) * 100, 1),
            "source_breakdown": source_breakdown,
        }

        push(94, f"Sending results to {email}…")

        email_body = (
            f"Hello,\n\nYour AI detection analysis has completed.\n\n"
            f"Results Summary:\n"
            f"  Total creatives processed : {total_rows}\n"
            f"  AI-related detected       : {ai_count} ({ai_count / max(total_rows, 1) * 100:.1f}%)\n"
            f"  Non-AI creatives          : {non_ai_count}\n"
            f"  Unclear (radio)           : {unclear_count}\n\n"
            f"The detailed results are attached.\n\nBest regards,\nAI Detection Pipeline"
        )
        success_count, total_parts, email_err = send_email_batch(
            to_email=email,
            base_subject=f"AI Detection Results — {total_rows} Creatives Processed",
            base_body=email_body,
            df=final_df,
            config_path=CONFIG_PATH,
        )

        if success_count > 0:
            push(100, f"Complete! Results emailed to {email} ({total_parts} email(s)).")
        else:
            push(100, f"Complete! Results ready for download (email failed: {email_err}).")

        job.status = JobStatus.DONE
        job.completed_at = datetime.now(timezone.utc).isoformat()
        job.push_event({"type": "done", "summary": job.summary})

    except Exception as exc:
        import traceback as tb
        logger.error("[%s] Job failed: %s\n%s", job_id[:8], exc, tb.format_exc())
        job.status = JobStatus.FAILED
        job.error = str(exc)
        job.completed_at = datetime.now(timezone.utc).isoformat()
        job.push_event({"type": "error", "message": str(exc)})


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------

@app.post("/api/jobs", status_code=201)
async def create_job(
    file: UploadFile = File(...),
    email: str = Form(...),
):
    job_id = str(uuid.uuid4())
    upload_dir = UPLOAD_DIR / job_id
    upload_dir.mkdir(parents=True, exist_ok=True)

    safe_name = Path(file.filename or "upload.xlsx").name
    file_path = str(upload_dir / safe_name)
    contents = await file.read()
    with open(file_path, "wb") as f:
        f.write(contents)

    job = Job(job_id=job_id, email=email, file_path=file_path)
    job_store.add(job)

    thread = threading.Thread(
        target=_run_job,
        args=(job_id, file_path, email),
        daemon=True,
        name=f"pipeline-{job_id[:8]}",
    )
    thread.start()

    logger.info("Created job %s for %s (%d bytes)", job_id[:8], email, len(contents))
    return {"job_id": job_id, "status": "pending"}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(404, detail="Job not found")
    return job.to_dict()


@app.get("/api/jobs/{job_id}/stream")
async def stream_job(job_id: str):
    """Server-Sent Events endpoint — streams progress events to the browser."""
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(404, detail="Job not found")

    async def generate() -> AsyncGenerator[str, None]:
        last_idx = 0
        while True:
            new_events = job.get_events(from_idx=last_idx)
            for evt in new_events:
                yield f"data: {json.dumps(evt)}\n\n"
            last_idx += len(new_events)

            if job.status in (JobStatus.DONE, JobStatus.FAILED):
                # Drain any final events before closing
                final_events = job.get_events(from_idx=last_idx)
                for evt in final_events:
                    yield f"data: {json.dumps(evt)}\n\n"
                break

            await asyncio.sleep(0.3)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/jobs/{job_id}/download")
def download_results(job_id: str):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(404, detail="Job not found")
    if not job.output_path or not Path(job.output_path).exists():
        raise HTTPException(404, detail="Results not ready yet")
    return FileResponse(
        job.output_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"ai_detection_results_{job_id[:8]}.xlsx",
    )


class EmailRequest(BaseModel):
    email: Optional[str] = None


@app.post("/api/jobs/{job_id}/email")
def resend_email(job_id: str, body: EmailRequest):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(404, detail="Job not found")
    if job.status != JobStatus.DONE or not job.output_path:
        raise HTTPException(400, detail="Job results not available")

    to_email = body.email or job.email
    df = pd.read_excel(job.output_path, sheet_name="Results")
    summary = job.summary or {}

    email_body = (
        f"Hello,\n\nHere are your AI detection results.\n\n"
        f"Total processed: {summary.get('total', len(df))}\n"
        f"AI detected: {summary.get('ai_count', 0)}\n\n"
        f"Best regards,\nAI Detection Pipeline"
    )
    success_count, _, err = send_email_batch(
        to_email=to_email,
        base_subject="AI Detection Results (Resent)",
        base_body=email_body,
        df=df,
        config_path=CONFIG_PATH,
    )

    if success_count > 0:
        return {"ok": True, "message": f"Email sent to {to_email}"}
    raise HTTPException(500, detail=f"Failed to send email: {err}")


# ---------------------------------------------------------------------------
# Config management
# ---------------------------------------------------------------------------

@app.get("/api/config/status")
def config_status():
    exists = Path(CONFIG_PATH).exists()
    missing: list[str] = []
    if exists:
        try:
            with open(CONFIG_PATH) as f:
                cfg = json.load(f)
            missing = [k for k in REQUIRED_CONFIG_KEYS if not cfg.get(k)]
        except Exception:
            missing = REQUIRED_CONFIG_KEYS
    return {"exists": exists, "missing_keys": missing, "complete": exists and not missing}


class ConfigUpdate(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    openai_api_key: Optional[str] = None
    sender_email: Optional[str] = None
    sender_password: Optional[str] = None
    smtp_server: Optional[str] = None
    smtp_port: Optional[int] = None


@app.put("/api/config")
def update_config(update: ConfigUpdate):
    Path("permissions").mkdir(exist_ok=True)
    existing: dict = {}
    if Path(CONFIG_PATH).exists():
        try:
            with open(CONFIG_PATH) as f:
                existing = json.load(f)
        except Exception:
            pass

    for field, value in update.model_dump(exclude_none=True).items():
        existing[field] = value

    with open(CONFIG_PATH, "w") as f:
        json.dump(existing, f, indent=2)

    return {"ok": True, "message": "Configuration updated"}


# ---------------------------------------------------------------------------
# Serve built React frontend (production)
# ---------------------------------------------------------------------------
frontend_dist = Path("frontend/dist")
if frontend_dist.exists():
    # Mount API first, then SPA catch-all
    app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")
    logger.info("Serving frontend from %s", frontend_dist)
else:
    logger.info("No frontend/dist found — running in API-only mode")

    @app.get("/")
    def root():
        return {
            "message": "AI Creative Detection API",
            "docs": "/docs",
            "note": "Run 'npm run build' in frontend/ to serve the UI",
        }
