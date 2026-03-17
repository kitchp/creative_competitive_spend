# =============================================================================
# Dockerfile.app — lightweight app-only image for docker-compose
#
# Chrome / ChromeDriver are NOT installed here.
# The app connects to the separate selenium/standalone-chrome service via
# the SELENIUM_REMOTE_URL environment variable (set in docker-compose.yml).
# =============================================================================

# Stage 1 — Build React frontend
FROM node:20-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2 — Python app (no Chrome)
FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc g++ make curl \
    # Tesseract OCR
    tesseract-ocr tesseract-ocr-eng \
    # FFmpeg (video frame extraction)
    ffmpeg \
    # OpenCV system deps
    libgl1 libglib2.0-0 libsm6 libxext6 libxrender-dev libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=frontend-builder /frontend/dist ./frontend/dist

ENV PORT=8000
ENV PYTHONUNBUFFERED=1

EXPOSE $PORT

HEALTHCHECK --interval=20s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:$PORT/api/config/status || exit 1

CMD uvicorn backend.main:app \
    --host 0.0.0.0 \
    --port $PORT \
    --workers 1 \
    --timeout-keep-alive 120
