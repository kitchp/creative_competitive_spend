# AI Creative Detection System

> Automatically classifies Meta competitive-spend creatives as AI-generated or not.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python)
![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?logo=fastapi)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker)

The system scrapes creative assets from [Vivvix](https://app.vivvix.com), downloads media (images, video, audio), and runs a multi-stage detection pipeline:

**keyword matching → OCR → LLM analysis → email delivery**

Results are returned as a numbered, split-safe Excel file delivered directly to the user's inbox.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  Frontend  (React + Vite + Tailwind)                            │
│  Upload Excel → live SSE progress → download results            │
└────────────────────────┬────────────────────────────────────────┘
                         │ REST + Server-Sent Events
┌────────────────────────▼────────────────────────────────────────┐
│  Backend  (FastAPI – backend/main.py)                           │
│  POST /api/jobs  →  daemon thread  →  run_pipeline()            │
└────────────────────────┬────────────────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────────────────┐
│  Orchestrator  (core/orchestrator.py)                           │
│                                                                 │
│  Phase 1  Keyword pre-filter  (no browser)                      │
│  Phase 2  BrowserPool initialises 15 Chrome sessions            │
│  Phase 3  ThreadPoolExecutor fans out across rows               │
│                                                                 │
│  Per row:                                                       │
│   1. Keyword / brand check           → instant match            │
│   2. Radio: download audio, Whisper  → transcript               │
│   3. Browser: extract media URLs     → release slot             │
│   4. Download images / video         → parallel, no browser     │
│   5. OCR + LLM analysis              → parallel, no browser     │
└───────────────┬──────────────────────────────┬─────────────────┘
                │                              │
    ┌───────────▼──────────┐      ┌────────────▼────────────┐
    │  BrowserPool         │      │  AI Detection           │
    │  core/browser_pool.py│      │  OCR + LLM pipeline     │
    │  15 persistent Chrome│      │  core/ai_detection.py   │
    │  sessions (Xvfb)     │      └─────────────────────────┘
    └──────────────────────┘
```

### Key design choices

| Concern | Solution |
|---|---|
| Vivvix detects headless Chrome | Chrome runs under Xvfb (virtual display) — never `--headless` |
| Throughput | 15 persistent browser sessions; browser slot held only during URL extraction (~5–30 s), then released so downloads/OCR/LLM run in parallel |
| Session timeout | `BrowserPool` health-checks each slot before use and re-logs in automatically; auth cookies refreshed every 30 uses |
| Radio creatives | Audio URL extracted, file downloaded, transcribed via OpenAI Whisper API (local model as fallback), transcript fed through the same LLM pipeline |
| Large result files | Full DataFrame written to disk and measured; split into ≤ 20 MB parts with bisection fallback. Each email is numbered "Part N of M" and includes the row range |
| Background jobs | Pipeline runs in a daemon thread; closing the browser tab does not stop processing — the final email is always delivered |

---

## Repository layout

```
.
├── app.py                        # Legacy Streamlit UI (local dev / fallback)
├── backend/
│   ├── main.py                   # FastAPI app — all REST endpoints
│   ├── jobs.py                   # Job state machine + thread-safe event queue
│   └── email_service.py          # SMTP delivery with automatic chunking
├── core/
│   ├── orchestrator.py           # Pipeline entry-point  (run_pipeline)
│   ├── browser_pool.py           # Pool of N persistent Chrome sessions
│   ├── browser_worker.py         # Single Chrome session (login, scrape, audio)
│   ├── downloader.py             # requests-based media downloader
│   ├── transcription.py          # Audio → text  (Whisper API / local model)
│   └── ai_detection.py           # OCR, frame extraction, LLM classification
├── frontend/
│   ├── src/
│   │   ├── pages/UploadPage.tsx  # File upload + job creation
│   │   ├── pages/JobPage.tsx     # Live progress via SSE + download button
│   │   ├── api/client.ts         # Typed API wrapper
│   │   └── types.ts              # Shared TypeScript interfaces
│   ├── package.json
│   └── vite.config.ts
├── ai_detection_consolidated.py  # load_excel_data helper
├── config.example.json           # Config template → copy to permissions/config.json
├── requirements.txt
├── Dockerfile                    # Single-container (selenium/standalone-chrome base)
├── Dockerfile.app                # App-only image (Selenium as a separate service)
├── docker-compose.yml            # App + standalone Selenium service
└── run_backend.sh                # Dev: start FastAPI with hot-reload
```

---

## Quick start

### 1. System dependencies

| Dependency | macOS | Linux (Ubuntu/Debian) |
|---|---|---|
| Google Chrome | [google.com/chrome](https://www.google.com/chrome) | `apt-get install -y google-chrome-stable` |
| Tesseract OCR | `brew install tesseract` | `apt-get install -y tesseract-ocr` |
| FFmpeg | `brew install ffmpeg` | `apt-get install -y ffmpeg` |
| Node.js ≥ 18 | `brew install node` | `apt-get install -y nodejs npm` |
| Xvfb *(Linux only)* | n/a | `apt-get install -y xvfb` |

### 2. Python environment

```bash
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configuration

```bash
cp config.example.json permissions/config.json
```

Edit `permissions/config.json`:

```json
{
  "username": "your_vivvix_username",
  "password": "your_vivvix_password",
  "openai_api_key": "sk-...",
  "sender_email": "you@gmail.com",
  "sender_password": "your_gmail_app_password",
  "smtp_server": "smtp.gmail.com",
  "smtp_port": 587
}
```

> **Gmail app password** — go to *Google Account → Security → 2-Step Verification → App passwords* and generate a dedicated password. Do **not** use your regular account password.

### 4. Run (React + FastAPI — recommended)

```bash
# Terminal 1 — backend
./run_backend.sh

# Terminal 2 — frontend
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**, upload an Excel file, enter your email, and click *Start Processing*.

### 5. Run (legacy Streamlit UI)

```bash
streamlit run app.py
```

---

## API reference

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/jobs` | Upload `.xlsx`, start pipeline. Returns `{ job_id, status }`. |
| `GET` | `/api/jobs/{id}` | Poll job state: `pending` → `running` → `done` / `failed`. |
| `GET` | `/api/jobs/{id}/stream` | Server-Sent Events — live `{ type, pct, message }` events. |
| `GET` | `/api/jobs/{id}/download` | Download result `.xlsx` (only when `done`). |
| `POST` | `/api/jobs/{id}/email` | Re-send results to an email address. |
| `GET` | `/api/config/status` | Check whether `config.json` is present and all required keys are set. |
| `PUT` | `/api/config` | Write (partial) credentials to `config.json`. |

Interactive docs: **http://localhost:8000/docs**

---

## Docker deployment

### Option A — single container (Cloud Run / simple VM)

Uses `selenium/standalone-chrome` as the base image so Chrome, ChromeDriver, and Xvfb are all pre-configured.

```bash
docker build -t ai-creative-detection .
docker run -p 8080:8080 \
  -e PORT=8080 \
  -v $(pwd)/permissions:/app/permissions \
  ai-creative-detection
```

### Option B — Docker Compose (GCE VM / local)

Runs the app and a dedicated Selenium node as separate services. The Selenium service supports up to 15 concurrent sessions.

```bash
docker compose up --build
```

Access the app at **http://localhost:8080**.

The Selenium node exposes a noVNC viewer at **http://localhost:7900** (password: `secret`) so you can watch browser sessions live — useful for debugging.

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8000` | FastAPI listen port |
| `SELENIUM_REMOTE_URL` | *(unset)* | If set, connects to a remote Selenium node instead of starting local Chrome |
| `WHISPER_LOCAL_MODEL` | `base` | Whisper model size for local transcription (`tiny`, `base`, `small`, `medium`, `large`) |

---

## Detection pipeline

Each row passes through these stages in order:

1. **Keyword / brand check** — instant regex match on the creative name, product, and brand columns against a configurable keyword list. If matched, the row is marked `Yes` immediately without hitting the browser.

2. **Radio transcription** *(radio media type only)* — the browser extracts the audio URL, the file is downloaded, and OpenAI Whisper transcribes it. The transcript is then fed into the LLM stage.

3. **Browser: media URL extraction** — a browser slot from the pool navigates to the Vivvix creative page and extracts all image, video, and audio URLs. The slot is released immediately after.

4. **Download** — media files are fetched in parallel using `requests` with the session cookies from the browser auth.

5. **OCR** — Tesseract extracts text from images and video keyframes.

6. **LLM analysis** — OpenAI GPT-4o-mini receives the OCR text (or radio transcript) and classifies whether the creative promotes AI-related products.

### Output columns

| Column | Values | Description |
|---|---|---|
| `Is AI` | `Yes` / `No` / `unclear` | Classification result |
| `ai_source` | `keyword`, `ocr`, `llm`, `radio_transcript` | Stage that produced the `Yes` verdict |
| `browser_status` | `ok` / `failed` / `skipped` | Browser extraction result |
| `download_status` | `ok` / `failed` / `skipped` | Media download result |
| `llm_status` | `yes` / `no` / `unavailable` / `error` | LLM call result |
| `error` | string or `null` | Error detail if any stage failed |

---

## Configuration reference

File location: `permissions/config.json` (git-ignored — never committed).

| Key | Required | Description |
|---|---|---|
| `username` | Yes | Vivvix login email |
| `password` | Yes | Vivvix password |
| `openai_api_key` | Yes | OpenAI API key (GPT-4o-mini + Whisper) |
| `sender_email` | Yes | Gmail address used to send results |
| `sender_password` | Yes | Gmail app password (not your account password) |
| `smtp_server` | No | SMTP host (default: `smtp.gmail.com`) |
| `smtp_port` | No | SMTP port (default: `587`) |
| `chrome_driver_path` | No | Explicit ChromeDriver path; leave empty to use `webdriver-manager` |

---

## Input file format

The Excel file must contain at minimum these columns (case-insensitive):

| Column | Description |
|---|---|
| `link` | Full URL of the Vivvix creative page |
| `creative` | Creative name / identifier |
| `product` | Product / brand name |

Additional columns are preserved in the output unchanged.

---

## Logs

Log files are written to `logs/` (git-ignored):

- `backend_YYYYMMDD_HHMMSS.log` — FastAPI + pipeline logs
- `app_YYYYMMDD_HHMMSS.log` — Streamlit app logs (legacy UI only)

Set `LOG_LEVEL=DEBUG` for verbose browser and OCR output.

---

## Troubleshooting

**Chrome fails to start inside Docker**
Ensure you are using `Dockerfile` (selenium base) or `docker-compose.yml`. The `selenium/standalone-chrome` image includes Xvfb and the correct ChromeDriver version pre-matched to the bundled Chrome.

**"Browser pool: every Chrome slot failed to initialise"**
Check that `username` and `password` in `config.json` are correct and that the Vivvix account has an active subscription. Run `docker compose up` and open **http://localhost:7900** to watch the login attempt live.

**OpenAI API errors**
Ensure `openai_api_key` is valid and has billing enabled. If the LLM call fails, the row is classified on keyword and OCR results only.

**Whisper transcription fails**
For the API path, the audio file must be under 25 MB. For the local model, install `pip install openai-whisper`. The `base` model runs on CPU; use `WHISPER_LOCAL_MODEL=small` for better accuracy at the cost of more RAM.

**Email not delivered**
Confirm `sender_email` and `sender_password` are set in `config.json`. Gmail requires an *app password* (not your regular password) when 2-Step Verification is enabled. Check `logs/` for the SMTP error detail.

**Results split across multiple emails**
This is expected for large datasets. Each email's subject includes "Part N of M" and the body shows the exact row range covered. All parts use the same column schema and can be concatenated in Excel or pandas.
