# Developer Guide — Architecture & Code Structure

This guide helps new developers understand how **SquatTracker** is structured, how data flows from video input to coaching output, and how to extend or debug any part of the system.

---

## 1. System Architecture & Critical Path

SquatTracker separates **ingestion**, **deterministic computer vision**, **document-derived domain rules**, and **interactive visualization** into four decoupled layers:

```mermaid
flowchart LR
    UI["Frontend (Next.js 14 + Canvas)"] -->|"POST /api/jobs (File) or /api/jobs/youtube (URL)"| API["FastAPI Server (backend/main.py)"]
    API -->|"yt-dlp + Node.js (YouTube only)"| VID["Video File (input.mp4 / .webm)"]
    API --> CV["CV Engine (backend/cv_analyzer.py)"]
    VID --> CV
    CV -->|"cv_result.json + keyframes/*.jpg"| AG["Skill Agent (backend/skill_agent.py)"]
    SK["skills/squat_skill.md + squat_criteria.json"] -->|"Read fresh per request"| AG
    AG -->|"Gemini / OpenAI OR Deterministic Fallback"| API
    API -->|"result.json via GET /api/jobs/{id}"| UI
```

### End-to-End Request Lifecycle
1. **Job Creation (`backend/main.py`)**:
   - File upload (`POST /api/jobs`) or YouTube URL (`POST /api/jobs/youtube`) creates a workspace directory `backend/jobs/<job_id>/` and starts a background task.
   - The frontend polls `GET /api/jobs/{job_id}` every `900ms`, tracking `status.json` progress (`uploaded` / `downloading_youtube` → `pose_and_bar_tracking` → `skill_assessment` → `completed` / `failed`).
2. **Computer Vision Telemetry (`backend/cv_analyzer.py`)**:
   - Samples frames up to `~24 fps` (`TARGET_ANALYSIS_FPS`), preserving exact original `frame` numbers and `t` timestamps.
   - Runs **MediaPipe Pose** (`0.10.21`) for body landmarks + per-joint `visibility` scores, checks side-profile alignment (`median_lr_spread_ratio`), and marks keypoints `observed` vs. `unassessable`.
   - Tracks the barbell plate via multi-scale `cv2.HoughCircles` + concentric sleeve-hub scoring + template matching (`cv2.TM_CCOEFF_NORMED`), falling back to `estimated_from_landmarks` or `unavailable` when no plate locks.
   - Segments repetitions from smoothed vertical hip motion, computes per-rep biomechanical metrics, and writes clean JPEG keyframes (`standing.jpg`, `rep_N_bottom.jpg`, `rep_N_ascent.jpg`) plus `cv_result.json`.
3. **Skill Evaluation (`backend/skill_agent.py`)**:
   - Loads `skills/squat_skill.md` and `skills/squat_criteria.json` fresh from disk on every call.
   - Routes according to `LLM_PROVIDER` (`auto`, `gemini`, `openai`):
     - **Gemini**: Tries `[GEMINI_MODEL, "gemini-flash-latest", "gemini-flash-lite-latest"]` using `X-goog-api-key` header auth, automatically failing over on `404` / `429` / `503`.
     - **OpenAI**: Calls `gpt-4o-mini` (or `OPENAI_MODEL`) with JSON response mode.
     - **Deterministic Fallback**: If no key is set or all configured API calls fail, `_deterministic_skill_fallback()` evaluates `skills/squat_criteria.json` locally and discloses the exact reason in `engine.note`.
   - Saves the combined payload to `result.json`.
4. **Synchronized Playback & Re-Evaluation (`frontend/`)**:
   - `AnnotatedVideoPlayer.tsx` plays `/api/jobs/{id}/video` in `<video>` while drawing frame-matched overlays onto `<canvas>` (`requestAnimationFrame`), mapping normalized `[0, 1]` coordinates into the rendered `object-contain` video box.
   - `SkillInspectorModal.tsx` displays `GET /api/skill` and invokes `POST /api/jobs/{id}/reassess` to re-run step 3 over cached `cv_result.json` + keyframes after editing `skills/`.

---

## 2. Repository & Code Structure

```text
squat-tracker/
├── skills/                         # Decoupled coaching rules (no app code here)
│   ├── squat_skill.md              # Natural-language skill instructions & Ref pp. 1-35 citations
│   └── squat_criteria.json         # Structured criteria spec & side-view assessability flags
│
├── backend/                        # Python 3.10 FastAPI + CV + Skill Agent
│   ├── main.py                     # HTTP endpoints, async job runner, yt-dlp downloader, video/keyframe streaming
│   ├── cv_analyzer.py              # MediaPipe Pose, OpenCV plate tracker, rep segmentation, keyframe capture
│   ├── skill_agent.py              # Fresh skill loader, Gemini/OpenAI multimodal calls, deterministic fallback
│   ├── test_pipeline.py            # CLI verification script across sample videos
│   ├── requirements.txt            # Pinned Python dependencies
│   ├── Dockerfile                  # python:3.10-slim + OpenCV libs + Node.js (for yt-dlp)
│   ├── .dockerignore
│   └── jobs/                       # Runtime job artifacts (gitignored)
│       └── <job_id>/
│           ├── input.mp4           # Uploaded or downloaded video
│           ├── status.json         # Progress & status state
│           ├── cv_result.json      # Per-frame landmarks, bar path, rep metrics
│           ├── result.json         # Final CV + assessment + engine metadata
│           └── keyframes/          # standing.jpg, rep_N_bottom.jpg, rep_N_ascent.jpg
│
├── frontend/                       # Next.js 14 (App Router) + TypeScript + Tailwind CSS
│   ├── src/
│   │   ├── app/
│   │   │   ├── layout.tsx          # Root HTML shell, metadata, dark class default
│   │   │   ├── globals.css         # Tailwind directives + Light/Dark base body styles
│   │   │   └── page.tsx            # Upload/YouTube tabs, progress bar, theme toggle, results dashboard
│   │   ├── components/
│   │   │   ├── AnnotatedVideoPlayer.tsx  # Synced <video> + <canvas> overlay, speed/frame controls, HUD
│   │   │   └── SkillInspectorModal.tsx   # Live skill viewer + "Re-evaluate Video" trigger
│   │   └── types/
│   │       └── squat.ts            # TypeScript interfaces matching backend JSON contract
│   ├── tailwind.config.ts          # darkMode: "class" config
│   ├── package.json
│   ├── Dockerfile                  # node:20-alpine production Next.js build
│   └── .dockerignore
│
├── docs/                           # Architecture, PM, & verification docs
│   ├── DEVELOPER_GUIDE.md          # This guide
│   ├── BUILD_NOTE.md               # Architecture, models, time, costs, trade-offs, limitations
│   ├── AI_USAGE_AND_VERIFICATION.md# Bugs caught, sample & difficult video verification evidence
│   └── PM_WALKTHROUGH_GUIDE.md     # 15-minute product & technical walkthrough script
│
├── docker-compose.yml              # Runs backend (:8000) + frontend (:3000) together
├── start_app.ps1                   # Windows PowerShell local launcher for both servers
├── .env.example                    # Safe env var template (no secrets)
├── .dockerignore
├── .gitignore
└── README.md                       # Quick-start & overview
```

---

## 3. Backend API Reference

| Method & Endpoint | Purpose | Request / Notes |
|---|---|---|
| `GET /api/health` | Service status, active skill version, active `provider` (respecting `LLM_PROVIDER`), and upload limits | Used by frontend header badge and Docker healthcheck |
| `GET /api/skill` | Returns live `skills/squat_skill.md` and `skills/squat_criteria.json` from disk | Powers the **Inspect Skill & Rules** modal |
| `POST /api/jobs` | Upload local video (`multipart/form-data`, `file`) | Returns `{"job_id", "status": "processing"}` |
| `POST /api/jobs/youtube` | Submit YouTube/Shorts URL (`{"url": "..."}`) | Validates hostname & `<= 90s` / `100 MB`; downloads progressive MP4/WebM |
| `GET /api/jobs/{job_id}` | Poll job progress and retrieve final `result` once `completed` | Returns `stage`, `progress_pct`, `message`, `error`, `result` |
| `POST /api/jobs/{job_id}/reassess` | Re-run `evaluate_with_skill()` using existing `cv_result.json` + keyframes | Enables instant testing after editing `skills/` |
| `GET /api/jobs/{job_id}/video` | Streams original video with `FileResponse` | Supports range requests for browser `<video>` scrubbing |
| `GET /api/jobs/{job_id}/keyframes/{filename}` | Serves saved JPEG keyframes | Displayed as clickable rep-bottom thumbnails |

---

## 4. Common Developer Workflows

### Updating Coaching Rules Without Touching App Code
1. Edit [skills/squat_skill.md](file:///i:/Product%20Management/Jobs/Novulis/squat-tracker/skills/squat_skill.md) (and [skills/squat_criteria.json](file:///i:/Product%20Management/Jobs/Novulis/squat-tracker/skills/squat_criteria.json) if adding/modifying structured criteria).
2. No server restart or Docker rebuild is required (`skills/` is read fresh from disk and mounted at `/app/skills` in `docker-compose.yml`).
3. In the UI, click **Inspect Skill & Rules → Re-evaluate Video with Updated Skill** (or call `POST /api/jobs/{id}/reassess`).

### Debugging an Incorrect Verdict (CV vs. Skill Split)
1. Check `backend/jobs/<job_id>/cv_result.json` and the video canvas:
   - If joint dots, plate circle, or `bottom_frame` are misplaced → investigate [backend/cv_analyzer.py](file:///i:/Product%20Management/Jobs/Novulis/squat-tracker/backend/cv_analyzer.py).
   - If CV coordinates and angles match the video, but the verdict/explanation is wrong → inspect [skills/squat_skill.md](file:///i:/Product%20Management/Jobs/Novulis/squat-tracker/skills/squat_skill.md) or [backend/skill_agent.py](file:///i:/Product%20Management/Jobs/Novulis/squat-tracker/backend/skill_agent.py).

### Running Verification Checks
- **Frontend TypeScript & Tailwind CSS check**:
  ```powershell
  cd frontend
  .\node_modules\.bin\tsc.cmd --noEmit
  .\node_modules\.bin\tailwindcss.cmd -i src\app\globals.css -o $env:TEMP\check.css
  ```
- **Backend CV + Skill CLI check** (requires sample `.mp4` clips in `samples/`):
  ```powershell
  .\backend\.venv\Scripts\python.exe backend\test_pipeline.py
  ```
- **Rebuild Docker containers after editing `backend/` or `frontend/`**:
  ```powershell
  docker compose down
  docker compose up --build
  ```
