#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Audio transcription for radio creatives.

Strategy
--------
1. OpenAI Whisper API (whisper-1)  — preferred.  Fast, accurate, no GPU,
   costs ~$0.006 / minute.  Requires an OpenAI API key.
2. Local openai-whisper model      — fallback.  Runs on CPU (slow) or GPU
   (fast).  Uses the "base" model by default; override with the
   WHISPER_LOCAL_MODEL env-var (e.g. "small", "medium").
3. Returns empty string            — if both paths fail (logged as warning).

The transcript is then passed through the same text_is_ai() + LLM pipeline
used for image/video creatives, so no special-casing is needed downstream.
"""

import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Maximum audio file size the OpenAI API accepts (25 MB)
WHISPER_API_MAX_MB = 24.9
# Local Whisper model size — override with WHISPER_LOCAL_MODEL env var
DEFAULT_LOCAL_MODEL = "base"


def transcribe_audio(audio_path: str, openai_api_key: Optional[str] = None) -> str:
    """
    Transcribe *audio_path* to plain text.

    Parameters
    ----------
    audio_path     : path to an MP3 / WAV / AAC / OGG / M4A / FLAC file
    openai_api_key : if provided, uses the OpenAI Whisper API; otherwise
                     falls back to the local openai-whisper package

    Returns
    -------
    Transcribed text (stripped), or ``""`` on failure.
    """
    path = Path(audio_path)
    if not path.exists():
        logger.error("Transcription: file not found — %s", audio_path)
        return ""
    if path.stat().st_size == 0:
        logger.warning("Transcription: empty file — %s", audio_path)
        return ""

    if openai_api_key:
        text = _transcribe_via_api(path, openai_api_key)
        if text:
            return text
        logger.warning(
            "Whisper API failed for %s — falling back to local model", path.name
        )

    return _transcribe_locally(path)


# ---------------------------------------------------------------------------
# OpenAI Whisper API
# ---------------------------------------------------------------------------

def _transcribe_via_api(path: Path, api_key: str) -> str:
    """POST to OpenAI's audio/transcriptions endpoint (whisper-1 model)."""
    size_mb = path.stat().st_size / (1024 * 1024)
    if size_mb > WHISPER_API_MAX_MB:
        logger.warning(
            "Audio file %.1f MB exceeds API limit %.0f MB — using local model",
            size_mb,
            WHISPER_API_MAX_MB,
        )
        return ""

    try:
        from openai import OpenAI  # type: ignore[import]

        client = OpenAI(api_key=api_key)
        with open(path, "rb") as f:
            response = client.audio.transcriptions.create(
                model="whisper-1",
                file=f,
                response_format="text",
            )
        # response is a str when response_format="text"
        text: str = response if isinstance(response, str) else getattr(response, "text", str(response))
        text = text.strip()
        logger.info(
            "Whisper API: transcribed %s → %d chars", path.name, len(text)
        )
        return text

    except Exception as exc:
        logger.error("Whisper API error (%s): %s", path.name, exc)
        return ""


# ---------------------------------------------------------------------------
# Local openai-whisper model
# ---------------------------------------------------------------------------

_local_model_cache: dict = {}  # model_name → whisper.Model (loaded once per process)


def _transcribe_locally(path: Path) -> str:
    """Run a local Whisper model (CPU or GPU)."""
    model_name = os.getenv("WHISPER_LOCAL_MODEL", DEFAULT_LOCAL_MODEL)
    try:
        import whisper  # type: ignore[import]
    except ImportError:
        logger.error(
            "openai-whisper not installed — run: pip install openai-whisper. "
            "Cannot transcribe %s",
            path.name,
        )
        return ""

    try:
        if model_name not in _local_model_cache:
            logger.info("Loading local Whisper model '%s'…", model_name)
            _local_model_cache[model_name] = whisper.load_model(model_name)

        model = _local_model_cache[model_name]
        result = model.transcribe(str(path), fp16=False)
        text: str = result.get("text", "").strip()
        logger.info(
            "Local Whisper (%s): transcribed %s → %d chars",
            model_name,
            path.name,
            len(text),
        )
        return text

    except Exception as exc:
        logger.error("Local Whisper error (%s): %s", path.name, exc)
        return ""
