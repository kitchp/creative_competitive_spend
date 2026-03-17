#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Orchestrator — coordinates the browser pool, downloads, and AI analysis.

Architecture
============
Phase 1  — keyword pre-filter (no browser, instant)
Phase 2  — BrowserPool initialises N Chrome sessions concurrently (parallel login)
Phase 3  — ThreadPoolExecutor(N workers) fans out across rows needing browser

Per-row pipeline
----------------
Step 1  Keyword / brand check on creative + product + brand columns  (no browser)
Step 2  Radio → transcription sub-pipeline                           (browser brief)
Step 3  Browser: extract media URLs + preview text                   (browser brief)
        ↑ browser slot is RELEASED after this step ↑
Step 4  Download images / video in parallel                          (no browser)
Step 5  OCR + LLM analysis                                           (no browser)

The browser slot is held ONLY during Step 2 or 3 (URL extraction, ~5–30 s).
Downloads, OCR, and LLM all run concurrently without any browser contention,
which is the main throughput win over the previous single-browser design.
"""

import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict, List, Optional

import pandas as pd

from core.ai_detection import analyse_assets, text_is_ai
from core.browser_pool import BrowserPool
from core.downloader import download_media_from_url
from core.transcription import transcribe_audio

logger = logging.getLogger(__name__)

DEFAULT_POOL_SIZE = 15


# ---------------------------------------------------------------------------
# Per-row processing
# ---------------------------------------------------------------------------

def process_single_row(
    row_dict: Dict,
    pool: BrowserPool,
    config: Dict,
    link_col: str = "link",
    creative_col: str = "creative",
    product_col: str = "product",
    max_images: int = 3,
) -> Dict:
    """
    Process one row through the full detection pipeline.

    The browser slot from *pool* is acquired only for URL extraction and
    released before downloads / OCR / LLM, so those phases run in parallel
    across all worker threads without any browser contention.
    """
    result: Dict = {
        "row_index": row_dict.get("_index", 0),
        "creative": row_dict.get(creative_col, ""),
        "product": row_dict.get(product_col, ""),
        "link": row_dict.get(link_col, ""),
        "Is AI": "No",
        "ai_source": "none",
        "browser_status": "pending",
        "download_status": "pending",
        "llm_status": "unavailable",
        "error": None,
    }

    try:
        row_idx = result["row_index"]
        logger.info("[ROW %s] ======== START ========", row_idx)

        creative_url = str(row_dict.get(link_col) or "").strip()
        if not creative_url:
            logger.warning("[ROW %s] No creative URL — skipping", row_idx)
            result["browser_status"] = "skipped"
            result["download_status"] = "skipped"
            return result

        creative_text = str(row_dict.get(creative_col) or "")
        product_text  = str(row_dict.get(product_col)  or "")
        brand_text    = str(row_dict.get("brand")       or "") if pd.notna(row_dict.get("brand")) else ""

        # ------------------------------------------------------------------
        # STEP 1 — Keyword / brand check (no browser needed)
        # ------------------------------------------------------------------
        logger.info("[ROW %s] STEP 1: keyword/brand check", row_idx)
        combined = f"{brand_text} {product_text} {creative_text}".strip()
        prod_creative = f"{product_text} {creative_text}".strip()

        if (
            text_is_ai(combined, product_text)
            or text_is_ai(brand_text, product_text)
            or text_is_ai(prod_creative, product_text)
        ):
            logger.info("[ROW %s] → AI detected via keyword/brand (early exit)", row_idx)
            result["Is AI"]           = "Yes"
            result["ai_source"]       = "keyword/brand in creative/product"
            result["browser_status"]  = "skipped"
            result["download_status"] = "skipped"
            result["llm_status"]      = "not_needed"
            return result

        # ------------------------------------------------------------------
        # STEP 2 — Radio → transcription pipeline
        # ------------------------------------------------------------------
        media_group = str(
            row_dict.get("media_group")
            or row_dict.get("Media Group")
            or row_dict.get("MEDIA_GROUP")
            or row_dict.get("mediagroup")
            or row_dict.get("media type")
            or row_dict.get("media_type")
            or ""
        ).strip()

        if media_group.upper() in ("RADIO", "RADIO SPOT", "RADIO AD"):
            logger.info("[ROW %s] STEP 2: radio creative (media_group=%r) — transcription pipeline",
                        row_idx, media_group)
            return _process_radio(
                row_dict=row_dict,
                result=result,
                pool=pool,
                config=config,
                creative_url=creative_url,
                creative_text=creative_text,
                product_text=product_text,
                max_images=max_images,
            )

        # ------------------------------------------------------------------
        # STEP 3 — Browser: extract media URLs + preview text
        #          Browser slot is held ONLY for this block, then released.
        # ------------------------------------------------------------------
        logger.info("[ROW %s] STEP 3: browser URL extraction (acquiring slot)", row_idx)
        media_data: Dict = {}
        fresh_auth = None
        try:
            with pool.acquire(timeout=180) as (worker, auth):
                media_data = worker.extract_media_urls(creative_url)
                # Refresh auth cookies immediately so the downloader (Step 4)
                # has valid session credentials — browser slot still open here.
                fresh_auth = worker.refresh_auth() or auth
        except Exception as exc:
            logger.error("[ROW %s] STEP 3 browser error: %s", row_idx, exc)
            result["browser_status"] = "failed"
            result["error"] = str(exc)
            return result

        extraction_ok = media_data.get("extraction_successful", False)
        result["browser_status"] = "success" if extraction_ok else "failed"

        if not extraction_ok:
            result["error"] = media_data.get("error", "extraction failed")
            return result

        video_urls   = media_data.get("video_urls",   [])
        image_urls   = media_data.get("image_urls",   [])
        preview_text = media_data.get("preview_text", "")

        # Strict preview-text relevance gate (prevent Vivvix UI false-positives)
        if preview_text:
            preview_text = _strip_other_creatives(preview_text)
            cleaned_preview = _remove_ui_patterns(preview_text)
            if _preview_is_relevant(cleaned_preview, creative_text):
                if text_is_ai(cleaned_preview, product_text):
                    logger.info("[ROW %s] → AI in preview text (early exit)", row_idx)
                    result["Is AI"]           = "Yes"
                    result["ai_source"]       = "keyword/brand in preview text"
                    result["download_status"] = "skipped"
                    result["llm_status"]      = "not_needed"
                    return result

        # ------------------------------------------------------------------
        # STEP 4 — Download media  (no browser slot held)
        # ------------------------------------------------------------------
        logger.info("[ROW %s] STEP 4: downloading media (%d img, %d vid)",
                    row_idx, len(image_urls), len(video_urls))
        downloaded_files: List[str] = []
        temp_dir = "temporary_media"
        Path(temp_dir).mkdir(exist_ok=True)

        for i, url in enumerate(image_urls[:max_images]):
            fp = download_media_from_url(url, f"img_{row_idx}_{i}.jpg", fresh_auth, temp_dir)
            if fp:
                downloaded_files.append(fp)
                logger.debug("[ROW %s]   image %d downloaded: %s", row_idx, i, fp)

        for i, url in enumerate(video_urls[:1]):
            fp = download_media_from_url(url, f"vid_{row_idx}_{i}.mp4", fresh_auth, temp_dir)
            if fp:
                downloaded_files.append(fp)
                logger.debug("[ROW %s]   video downloaded: %s", row_idx, fp)
                break

        result["download_status"] = "success" if downloaded_files else "no_files"
        logger.info("[ROW %s]   %d files downloaded", row_idx, len(downloaded_files))

        # ------------------------------------------------------------------
        # STEP 5 — OCR + LLM  (no browser slot held)
        # ------------------------------------------------------------------
        logger.info("[ROW %s] STEP 5: OCR/LLM analysis", row_idx)
        openai_key = _get_openai_key(config)
        analysis = analyse_assets(
            {
                "creative":         creative_text,
                "product":          product_text,
                "preview_text":     preview_text,
                "downloaded_files": downloaded_files,
                "_row_index":       row_idx,
            },
            openai_key,
            max_images,
        )

        result["Is AI"]      = analysis.get("is_ai",       "No")
        result["ai_source"]  = analysis.get("ai_source",   "none")
        result["llm_status"] = analysis.get("llm_status",  "unavailable")
        if analysis.get("error"):
            result["error"] = analysis["error"]

        # Clean up downloaded files
        for fp in downloaded_files:
            try:
                Path(fp).unlink(missing_ok=True)
            except Exception:
                pass

        logger.info(
            "[ROW %s] ======== DONE: Is AI=%s via %s ========",
            row_idx, result["Is AI"], result["ai_source"],
        )
        return result

    except Exception as exc:
        logger.exception("[ROW %s] Unhandled exception", result.get("row_index", "?"))
        result["error"]           = str(exc)
        result["browser_status"]  = "failed"
        return result


# ---------------------------------------------------------------------------
# Radio transcription sub-pipeline
# ---------------------------------------------------------------------------

def _process_radio(
    row_dict: Dict,
    result: Dict,
    pool: BrowserPool,
    config: Dict,
    creative_url: str,
    creative_text: str,
    product_text: str,
    max_images: int,
) -> Dict:
    """
    Radio-specific pipeline:

    R1. Use browser to load the creative page and extract audio URLs.
        (Browser slot released immediately after.)
    R2. Download the first available audio file.
    R3. Transcribe with Whisper (API preferred, local fallback).
    R4. Run the transcript through analyse_assets() — same keyword + LLM
        logic used for image/video creatives, so detection stays consistent.

    Falls back to ``Is AI = "unclear"`` with a descriptive ai_source if any
    step fails (no audio URL found, download fails, or transcription empty).
    """
    row_idx  = result["row_index"]
    temp_dir = "temporary_media"
    Path(temp_dir).mkdir(exist_ok=True)

    # Step R1 — extract audio URLs (brief browser hold)
    audio_urls: List[str] = []
    fresh_auth = None
    try:
        with pool.acquire(timeout=180) as (worker, auth):
            logger.info("[ROW %s] RADIO R1: extracting audio URLs", row_idx)
            media_data = worker.extract_media_urls(creative_url)
            audio_urls = media_data.get("audio_urls", [])
            fresh_auth = worker.refresh_auth() or auth
        result["browser_status"] = "success"
        logger.info("[ROW %s] RADIO R1: found %d audio URL(s)", row_idx, len(audio_urls))
    except Exception as exc:
        logger.error("[ROW %s] RADIO browser error: %s", row_idx, exc)
        result["Is AI"]          = "unclear"
        result["ai_source"]      = "radio/browser_failed"
        result["browser_status"] = "failed"
        result["error"]          = str(exc)
        return result

    if not audio_urls:
        # Last-resort: scrape any http URL from the preview text that looks like audio
        fallback = re.findall(
            r'https?://[^\s"\'<>]+\.(?:mp3|wav|aac|ogg|flac|m4a)(?:[?#][^\s"\'<>]*)?',
            media_data.get("preview_text", ""),
            re.IGNORECASE,
        )
        if fallback:
            logger.info("[ROW %s] RADIO: found %d fallback audio URL(s) in preview text", row_idx, len(fallback))
            audio_urls = fallback
        else:
            logger.warning("[ROW %s] RADIO: no audio URLs found via any method — page source may use JS-only player", row_idx)
            result["Is AI"]           = "unclear"
            result["ai_source"]       = "radio/no_audio_url"
            result["download_status"] = "skipped"
            result["llm_status"]      = "not_attempted"
            return result

    # Step R2 — download audio (no browser held)
    audio_path: Optional[str] = None
    for i, url in enumerate(audio_urls[:3]):
        # Preserve original extension; fall back to .mp3
        raw_path = url.split("?")[0]
        ext = Path(raw_path).suffix or ".mp3"
        fp = download_media_from_url(
            url, f"audio_{row_idx}_{i}{ext}", fresh_auth, temp_dir
        )
        if fp:
            audio_path = fp
            logger.info("[ROW %s] RADIO R2: audio downloaded → %s", row_idx, fp)
            break

    if not audio_path:
        logger.warning("[ROW %s] RADIO: all audio download attempts failed", row_idx)
        result["Is AI"]           = "unclear"
        result["ai_source"]       = "radio/download_failed"
        result["download_status"] = "failed"
        result["llm_status"]      = "not_attempted"
        return result

    result["download_status"] = "success"

    # Step R3 — transcribe
    openai_key = _get_openai_key(config)
    logger.info("[ROW %s] RADIO R3: transcribing %s", row_idx, audio_path)
    transcript = transcribe_audio(audio_path, openai_key)

    try:
        Path(audio_path).unlink(missing_ok=True)
    except Exception:
        pass

    if not transcript:
        logger.warning("[ROW %s] RADIO: transcription returned empty text", row_idx)
        result["Is AI"]     = "unclear"
        result["ai_source"] = "radio/transcription_empty"
        result["llm_status"] = "not_attempted"
        return result

    logger.info("[ROW %s] RADIO R3: transcript preview: %s…", row_idx, transcript[:140])

    # Step R4 — AI detection on transcript (reuses same pipeline as visual creatives)
    logger.info("[ROW %s] RADIO R4: running AI detection on transcript", row_idx)
    analysis = analyse_assets(
        {
            "creative":         creative_text,
            "product":          product_text,
            # Pass transcript as preview_text so text_is_ai() and LLM both see it
            "preview_text":     transcript,
            "downloaded_files": [],
            "_row_index":       row_idx,
        },
        openai_key,
        max_images=0,
    )

    result["Is AI"]     = analysis.get("is_ai",      "No")
    # Prefix the source to make it clear this came from audio transcription
    source = analysis.get("ai_source", "none")
    result["ai_source"] = f"radio/transcript_{source}" if source != "none" else "radio/transcript_no_match"
    result["llm_status"] = analysis.get("llm_status", "unavailable")
    if analysis.get("error"):
        result["error"] = analysis["error"]

    logger.info(
        "[ROW %s] RADIO: Is AI=%s via %s", row_idx, result["Is AI"], result["ai_source"]
    )
    return result


# ---------------------------------------------------------------------------
# Text helpers (shared by both pipelines)
# ---------------------------------------------------------------------------

_OTHER_CREATIVES_RE = re.compile(
    r"Other\s+Creatives|Other\s+Ads|Related\s+Creatives|Similar\s+Creatives",
    re.IGNORECASE,
)
_UI_PATTERNS_RE = re.compile(
    r"focus\s+ai|menu\s+options|chat\s+close|table\s+view|thumbnail\s+view"
    r"|chart\s+view|select\s+a\s+media|select\s+a\s+date\s+range"
    r"|type\s+to\s+search|read\s+write|read\s+only|return\s+to\s+home\s+page"
    r"|view\s+ad|creative\s+viewer|your\s+browser\s+does\s+not\s+support"
    r"|previous|next",
    re.IGNORECASE,
)


def _strip_other_creatives(text: str) -> str:
    m = _OTHER_CREATIVES_RE.search(text)
    return text[: m.start()].strip() if m else text


def _remove_ui_patterns(text: str) -> str:
    return _UI_PATTERNS_RE.sub("", text)


def _preview_is_relevant(preview: str, creative: str) -> bool:
    """Return True if preview contains ≥4 consecutive words from the creative name."""
    cl = creative.lower().strip()
    if not cl or len(cl) <= 10:
        return False
    words = [w.strip(".,!?;:") for w in cl.replace(",", " ").split() if len(w.strip(".,!?;:")) > 3]
    if len(words) < 4:
        return False
    pl = preview.lower()
    for i in range(len(words) - 3):
        if " ".join(words[i: i + 4]) in pl:
            return True
    return False


def _get_openai_key(config: Dict) -> Optional[str]:
    key = (
        config.get("openai_api_key")
        or config.get("OPENAI_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
    )
    return str(key).strip() if key else None


# ---------------------------------------------------------------------------
# Pipeline entry point
# ---------------------------------------------------------------------------

def run_pipeline(
    df: pd.DataFrame,
    config_file: str = "permissions/config.json",
    link_col: str = "link",
    creative_col: str = "creative",
    product_col: str = "product",
    progress_cb: Optional[Callable] = None,
    pool_size: int = DEFAULT_POOL_SIZE,
    # Legacy params — kept for call-site compatibility, no longer used
    max_workers_download: int = 8,
    max_workers_analysis: int = 4,
) -> pd.DataFrame:
    """
    Run the complete AI-detection pipeline on *df*.

    Parameters
    ----------
    pool_size
        Number of parallel Chrome sessions.  Each session stays alive for the
        full run; they are all logged in concurrently at startup.
    progress_cb
        Optional ``callback(stage: str, done: int, total: int)`` called at
        key milestones.  Stages: ``"browser_init"``, ``"browser"``,
        ``"keyword"``, ``"download"``.
    """
    config = _load_config(config_file)
    if not config:
        logger.error("Failed to load config — returning fallback results")
        out = df.copy()
        for col, val in [
            ("Is AI", "No"), ("ai_source", "config_load_failed"),
            ("browser_status", "failed"), ("download_status", "skipped"),
            ("llm_status", "unavailable"),
        ]:
            out[col] = val
        return out

    df_reset = df.reset_index(drop=True)
    total_rows = len(df_reset)

    # ------------------------------------------------------------------
    # Phase 1 — keyword pre-filter (no browser, instant)
    # ------------------------------------------------------------------
    logger.info("Phase 1: keyword pre-filter on %d rows", total_rows)
    keyword_results: List[Dict] = []
    rows_for_browser: List[Dict] = []

    for idx, row in df_reset.iterrows():
        rd = row.to_dict()
        rd["_index"] = idx
        c_txt = str(rd.get(creative_col) or "")
        p_txt = str(rd.get(product_col)  or "")
        b_txt = str(rd.get("brand")      or "") if pd.notna(rd.get("brand")) else ""
        combined = f"{b_txt} {p_txt} {c_txt}".strip()

        if (
            text_is_ai(combined, p_txt)
            or text_is_ai(b_txt, p_txt)
            or text_is_ai(f"{p_txt} {c_txt}".strip(), p_txt)
        ):
            keyword_results.append({
                "row_index":       idx,
                "Is AI":           "Yes",
                "ai_source":       "keyword/brand in creative/product",
                "browser_status":  "skipped",
                "download_status": "skipped",
                "llm_status":      "not_needed",
                "error":           None,
            })
        else:
            rows_for_browser.append(rd)

    logger.info(
        "Phase 1: %d keyword matches, %d rows need browser",
        len(keyword_results), len(rows_for_browser),
    )
    if progress_cb:
        progress_cb(stage="keyword", done=len(keyword_results), total=total_rows)

    # ------------------------------------------------------------------
    # Phase 2 — browser pool + parallel processing
    # ------------------------------------------------------------------
    browser_results: List[Dict] = []
    if rows_for_browser:
        actual_size = min(pool_size, len(rows_for_browser))
        logger.info("Phase 2: starting browser pool (%d slots)", actual_size)

        pool = BrowserPool(config_file, pool_size=actual_size)

        def _on_slot_ready(started: int, total: int) -> None:
            logger.info("Browser pool: %d/%d slots ready", started, total)
            if progress_cb:
                progress_cb(stage="browser_init", done=started, total=total)

        try:
            ready = pool.initialize(progress_cb=_on_slot_ready)
            logger.info(
                "Browser pool ready with %d/%d slots; dispatching %d rows",
                ready, actual_size, len(rows_for_browser),
            )
            if progress_cb:
                progress_cb(stage="browser", done=ready, total=actual_size)

            completed = 0
            with ThreadPoolExecutor(
                max_workers=ready,
                thread_name_prefix="pipeline",
            ) as executor:
                future_map = {
                    executor.submit(
                        process_single_row,
                        rd, pool, config, link_col, creative_col, product_col,
                    ): rd
                    for rd in rows_for_browser
                }

                for future in as_completed(future_map):
                    try:
                        browser_results.append(future.result())
                    except Exception as exc:
                        rd = future_map[future]
                        logger.error(
                            "[ROW %s] thread-level exception: %s",
                            rd.get("_index"), exc,
                        )
                        browser_results.append({
                            "row_index":       rd.get("_index", 0),
                            "Is AI":           "No",
                            "ai_source":       "thread_error",
                            "browser_status":  "failed",
                            "download_status": "failed",
                            "llm_status":      "unavailable",
                            "error":           str(exc),
                        })
                    finally:
                        completed += 1
                        if progress_cb:
                            progress_cb(
                                stage="download",
                                done=len(keyword_results) + completed,
                                total=total_rows,
                            )

        finally:
            pool.close_all()

    # ------------------------------------------------------------------
    # Assemble final DataFrame
    # ------------------------------------------------------------------
    all_results = keyword_results + browser_results
    results_df = (
        pd.DataFrame(all_results)
        .sort_values("row_index")
        .reset_index(drop=True)
    )
    out = df.copy().reset_index(drop=True)
    for col in ["Is AI", "ai_source", "browser_status", "download_status", "llm_status", "error"]:
        if col in results_df.columns and len(results_df) == len(out):
            out[col] = results_df[col].values

    logger.info("Pipeline complete: %d rows processed", len(out))
    return out


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------

def _load_config(config_file: str) -> Dict:
    search_paths = [
        config_file,
        os.path.join(os.getcwd(), config_file),
        os.path.abspath(config_file),
        os.path.join("/app", config_file),
        os.path.join("/app", "permissions", "config.json"),
        os.path.join(os.getcwd(), "permissions", "config.json"),
    ]
    for path in search_paths:
        try:
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    cfg = json.load(f)
                # Normalise API key — strip whitespace, collapse to None if empty
                for key in ("openai_api_key", "OPENAI_API_KEY"):
                    raw = str(cfg.get(key) or "").strip()
                    if raw:
                        cfg["openai_api_key"] = raw
                        break
                # Prefer environment variable if config has no key
                if not cfg.get("openai_api_key"):
                    env_key = os.environ.get("OPENAI_API_KEY", "").strip()
                    if env_key:
                        cfg["openai_api_key"] = env_key
                logger.info("Config loaded from: %s", path)
                return cfg
        except Exception:
            continue
    return {}
