# =============================================================================
# Dockerfile — single-container image for Cloud Run / standalone deployment
#
# Uses selenium/standalone-chrome as the base so Chrome and ChromeDriver
# are always version-matched and correctly configured. Python and the rest
# of the app are layered on top.
#
# For multi-service local/GCE deployment use docker-compose.yml instead,
# which pairs Dockerfile.app (no Chrome) with selenium/standalone-chrome.
# =============================================================================

# Stage 1 — Build React frontend
FROM node:20-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2 — Selenium Chrome base (Chrome + ChromeDriver pre-installed)
FROM selenium/standalone-chrome:latest

USER root

# Install Python + system deps on top of the Selenium Ubuntu base
RUN apt-get update && apt-get install -y \
    python3 python3-pip python3-dev python3-venv \
    # Tesseract OCR
    tesseract-ocr tesseract-ocr-eng \
    # FFmpeg (video frame extraction)
    ffmpeg \
    # OpenCV system deps (already mostly present, but ensure completeness)
    libgl1 libglib2.0-0 libsm6 libxext6 libxrender-dev libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Make python3/pip3 available as python/pip
RUN update-alternatives --install /usr/bin/python python /usr/bin/python3 1 \
    && update-alternatives --install /usr/bin/pip pip /usr/bin/pip3 1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=frontend-builder /frontend/dist ./frontend/dist

ENV PORT=8080
ENV PYTHONUNBUFFERED=1
# HEADLESS is intentionally NOT set here.
# browser_worker.py detects Docker via /.dockerenv and starts Xvfb via
# pyvirtualdisplay, then launches Chrome "headed" against that virtual
# display.  This bypasses Vivvix's headless-Chrome bot detection.
# Only set HEADLESS=true manually if you have confirmed the site allows it.

EXPOSE $PORT

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:$PORT/api/config/status || exit 1

# Run only the FastAPI app — Chrome is started on demand by browser_worker.py
# (the Selenium Server bundled in this image is NOT started)
CMD uvicorn backend.main:app \
    --host 0.0.0.0 \
    --port $PORT \
    --workers 1 \
    --timeout-keep-alive 120
