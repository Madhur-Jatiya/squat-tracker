# SquatTracker — AI Squat Standards Coach

Consumer-facing side-view barbell squat analysis application built for the Novulis Hiring Assignment. It extracts the supplied reference document (*The Squat*, Reference pp. 1–35 / combined PDF pp. 4–38) into a decoupled, inspectable agent skill, tracks body landmarks and barbell path from newly uploaded videos, and delivers timestamped, citation-grounded coaching feedback with explicit uncertainty handling.

## Code Structure

```text
squat-tracker/
├── skills/        # Decoupled agent skill (squat_skill.md, squat_criteria.json)
├── backend/       # FastAPI server (main.py), CV pipeline (cv_analyzer.py), skill agent (skill_agent.py)
├── frontend/      # Next.js 14 UI, synced <video>+<canvas> overlay player, Light/Dark theme
├── docs/          # Developer Guide, Build Note, AI Verification, PM Walkthrough Guide
└── docker-compose.yml
```

For a full file-by-file breakdown, data-flow diagram, and API reference, see the **[Developer Guide](docs/DEVELOPER_GUIDE.md)**.

## Architecture Overview

- **`skills/` (Document-Derived Agent Skill)**
  - [`skills/squat_skill.md`](skills/squat_skill.md): Human-readable instructions, Reference page & Figure citations, side-view assessability rules, and anti-hallucination constraints.
  - [`skills/squat_criteria.json`](skills/squat_criteria.json): Structured criteria specification read dynamically at runtime.
  - Updating either file immediately updates assessments via **Re-evaluate Video with Updated Skill** without modifying application code.
- **`backend/` (FastAPI + MediaPipe + OpenCV + Skill Agent)**
  - `cv_analyzer.py`: Video validation, frame sampling, MediaPipe Pose landmark extraction, side-profile & framing checks, Hough-circle + template-matching barbell plate tracking (distinguishing **observed** vs. **estimated** points), rep segmentation, and clean keyframe capture.
  - `skill_agent.py`: Loads `skills/` fresh per request. Supports **Gemini** (`GEMINI_API_KEY`) or **OpenAI** (`OPENAI_API_KEY`) multimodal evaluation on keyframes + CV telemetry, and includes a transparent **deterministic skill fallback** when no API key is configured.
  - `main.py`: Async job API (`POST /api/jobs` for file uploads, `POST /api/jobs/youtube` for direct YouTube URLs via `yt-dlp` + Node.js runtime, `GET /api/jobs/{id}`, `POST /api/jobs/{id}/reassess`, `GET /api/skill`).
- **`frontend/` (Next.js 14 + TypeScript + Tailwind CSS)**
  - Dual input flow (local video upload or direct YouTube / Shorts URL) with format/size/duration guidance, live upload/download & analysis progress, and clear failure handling.
  - Synchronized `<video>` + `<canvas>` overlay player (`0.25x` / `0.5x` / `1x`, frame step, rep-bottom jump shortcuts, solid observed vs. dashed estimated encoding).
  - Structured per-rep finding cards with Reference page citations, clickable timestamps, and an interactive **Skill Inspector** modal.

## Setup Instructions

### Prerequisites
- Python 3.10+
- Node.js 20+

### Option A: Run Both Services with Docker Compose (Recommended)
```powershell
docker compose up --build
```
Open `http://127.0.0.1:3000` (backend health: `http://127.0.0.1:8000/api/health`).
- `skills/` is live-mounted into the backend container so edits to `skills/squat_skill.md` take effect immediately without rebuilding.

### Option B: Run Locally Without Docker

#### 1. Configure Environment (Optional LLM Key)
Copy `.env.example` to `.env` and optionally set `GEMINI_API_KEY` or `OPENAI_API_KEY`:
```bash
cp .env.example .env
```
- **Required env vars for LLM Skill Agent**: `GEMINI_API_KEY` (default model `gemini-flash-latest`) or `OPENAI_API_KEY` (default model `gpt-4o-mini`), and `LLM_PROVIDER=auto|gemini|openai`.
- If no key is provided, the app runs the **Deterministic Skill Fallback** and explicitly discloses this in the UI and API response.

### 2. Start the Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000
```

### 3. Start the Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://127.0.0.1:3000`.

## Project Documentation
- [Developer Guide (Architecture, Code Structure & API Reference)](docs/DEVELOPER_GUIDE.md)
- [Build Note (Architecture, Tools, Time, Costs, Trade-offs & Limitations)](docs/BUILD_NOTE.md)
- [AI Usage & Verification Evidence](docs/AI_USAGE_AND_VERIFICATION.md)
- [15-Minute Senior PM Walkthrough Guide](docs/PM_WALKTHROUGH_GUIDE.md)

## Demo Video Link
https://drive.google.com/file/d/1D7bDjVD-BenryAXUSCOliIA93QTJfFvq/view?usp=drive_link 
