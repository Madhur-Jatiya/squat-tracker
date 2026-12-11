# Build Note — SquatTracker (AI Squat Standards Coach)

Comprehensive engineering & product build note covering architecture, model/tool choices, actual time spent, approximate build and per-video operating costs, key trade-offs, and known limitations.

---

## 1. System Architecture

SquatTracker separates **video ingestion**, **deterministic computer vision**, **document-derived domain rules**, and **consumer presentation** into four modular layers:

```mermaid
flowchart LR
    U["User (Web UI: File Upload or YouTube URL)"] --> FE["Next.js 14 Frontend + Canvas Overlay"]
    FE -->|"POST /api/jobs or /api/jobs/youtube"| API["FastAPI Backend"]
    API -->|"yt-dlp + Node JS runtime"| DL["Progressive MP4/WebM"]
    API --> CV["CV Engine (MediaPipe Pose + OpenCV Plate Tracker)"]
    DL --> CV
    CV -->|"Frame Telemetry + Clean Keyframes"| AG["Skill Assessment Agent"]
    SK["skills/squat_skill.md + squat_criteria.json"] -->|"Loaded fresh per request"| AG
    AG -->|"Gemini / OpenAI or Deterministic Fallback"| API
    API -->|"Job Status + Annotated Telemetry + Cited Findings"| FE
```

### Layer Breakdown
1. **Decoupled Document-Derived Skill (`skills/squat_skill.md`, `skills/squat_criteria.json`)**
   - Extracted from `Document_for_skill.pdf` (*The Squat*, Reference pages 1–35 / combined PDF pages 4–38).
   - Loaded fresh from disk on every evaluation or re-evaluation (`POST /api/jobs/{id}/reassess`), enabling live rule updates without modifying or redeploying application code.
   - Explicitly classifies all 11 criteria by 2D side-view assessability (`assessable`, `partially_assessable`, `conditionally_assessable`, `not_assessable`) and forbids inventing numeric thresholds not present in the reference text.

2. **Video Ingestion & Job API (`backend/main.py`)**
   - Supports **local file uploads** (`.mp4`, `.mov`, `.webm`, `.mkv`, `.avi`) and **direct YouTube / YouTube Shorts URLs** (`POST /api/jobs/youtube`).
   - Enforces hostname allowlisting (`youtube.com`, `youtu.be`), max duration (`90s`), and max file size (`100 MB`) before processing, and selects progressive HTTPS H.264/WebM streams via `yt-dlp` so browser `<video>` playback and seeking work natively without requiring a system `ffmpeg` binary.

3. **Computer Vision Telemetry Engine (`backend/cv_analyzer.py`)**
   - **Pose Estimation**: `mediapipe==0.10.21` (`mp.solutions.pose.Pose`, `model_complexity=1`) extracts normalized body landmarks and per-landmark `visibility` scores at up to ~24 fps.
   - **Barbell Plate Tracker**: Multi-scale OpenCV Hough circle detection with concentric sleeve-hub and disc-uniformity scoring in an expanded upper-back ROI, tracked across frames via normalized cross-correlation template matching (`cv2.TM_CCOEFF_NORMED`) + local Hough refinement. Explicitly distinguishes `observed_plate_tracker` from `estimated_from_landmarks` or `unavailable`.
   - **Repetition Segmentation**: Smoothed hip vertical trajectory segments each rep's start, bottom turnaround, early ascent (`+300ms`), and completion, saving clean unannotated JPEG keyframes (`standing.jpg`, `rep_N_bottom.jpg`, `rep_N_ascent.jpg`).

4. **Skill-Driven Assessment Agent (`backend/skill_agent.py`)**
   - Supports **Gemini (`gemini-flash-latest` / `gemini-flash-lite-latest`)** and **OpenAI (`gpt-4o-mini`)** multimodal reasoning over compact CV telemetry + clean keyframes.
   - Includes a **Deterministic Skill Fallback** reading `skills/squat_criteria.json` directly when no LLM API key is configured, and discloses the active mode in both the API payload and UI header.

5. **Consumer Frontend (`frontend/`)**
   - Next.js 14 + TypeScript + Tailwind CSS with **Light & Dark theme** toggle (`localStorage`-persisted).
   - Synchronized `<video>` + `<canvas>` overlay player (`AnnotatedVideoPlayer.tsx`) offering `0.25x` / `0.5x` / `1x` playback, frame-stepping, clickable rep-bottom shortcuts, toggleable overlays, and solid (**Observed**) vs. dashed (**Estimated**) visual encoding.
   - Interactive **Skill Inspector** modal (`SkillInspectorModal.tsx`) for auditing rules and triggering instant re-assessment after skill edits.

---

## 2. Model & Tool Choices

| Component | Chosen Model / Tool | Version / Spec | Rationale |
|---|---|---|---|
| **Pose Estimation** | MediaPipe Pose | `0.10.21` (`model_complexity=1`) | Fast CPU inference, reliable 2D/3D side landmarks (`hip`, `knee`, `ankle`, `heel`, `foot_index`, `shoulder`, `ear`, `nose`), built-in per-joint visibility scores. |
| **Barbell Tracking** | OpenCV Hough + Template Matching | `opencv-contrib-python==4.10.0.84` | Zero training required; handles matte-black bumper plates better than sparse optical flow alone; avoids custom GPU detector overhead in a 4–6h build. |
| **Skill Reasoning LLM** | Gemini Flash / GPT-4o-mini | Multimodal JSON output | Low latency and ~\$0.001–\$0.005/video cost while supporting visual keyframe verification (eye gaze, plate occlusion, unrack/rerack). |
| **Fallback Rule Engine** | Deterministic Python evaluator | Reads `skills/squat_criteria.json` | Guarantees zero-key offline/local runnability with transparent mode disclosure. |
| **Backend API & Downloader** | FastAPI + Uvicorn + `yt-dlp` | `fastapi==0.115.6`, `yt-dlp>=2026.10.21` | Async job polling, range-capable video streaming, YouTube Shorts ingestion using local Node.js runtime (`--js-runtimes node`). |
| **Frontend UI** | Next.js 14 + Tailwind CSS | `next@14.2.18`, `react@18.3.1` | Rapid consumer UI polish, native HTML5 `<video>` + `<canvas>` sync, class-based Light/Dark theming. |

---

## 3. Actual Time Spent

Total time across initial build, real-video debugging, YouTube integration, and UI polish: **~1 hour 25 minutes** (well within the 4–6 hour time box).

| Phase | Actual Time | Key Activities |
|---|---|---|
| Planning & PDF Skill Extraction | ~15 min | Parsed Reference pp. 1–35 into `squat_skill.md` and `squat_criteria.json`; extracted YouTube sample link from PDF. |
| Backend CV & Skill Agent | ~25 min | Built FastAPI job pipeline, MediaPipe pose metrics, plate tracker, and multimodal/fallback agent. |
| Real-Video Debugging & Verification | ~20 min | Caught & fixed OpenCV `(K,1,2)` shape bug and 45 lb bumper-plate ROI/occlusion miss; tested `common_sample.mp4` + cropped/unsuitable clips. |
| Frontend UI, YouTube URL & Light Theme | ~25 min | Built synchronized canvas player, Skill Inspector, YouTube link tab (`POST /api/jobs/youtube`), Light/Dark toggle, and GitHub repo setup. |

---

## 4. Approximate Build & Per-Video Operating Costs

### Build Cost
- **Development / Infra Cost**: **\$0.00** (built and verified locally using open-source Python and Node.js tooling; no paid GPU instances required during development).

### Per-Video Operating Cost (Unit Economics)
Assuming a typical 10–15s clip (2–5 squat reps, ~240–360 analyzed frames, 2–6 bottom/ascent keyframes):

| Cost Component | Local Execution | Cloud Projection (At Scale) |
|---|---|---|
| **CV Pipeline (MediaPipe + OpenCV)** | **\$0.00 / video** (~3–8s CPU time) | **~\$0.0002 – \$0.0005 / video** (on standard 2-vCPU container @ ~\$0.04/hr) |
| **Multimodal Skill Agent (`gemini-flash-latest` / `gpt-4o-mini`)** | **~\$0.001 – \$0.005 / video** (~3.5k–5k input tokens incl. low-detail keyframes + ~1.2k–1.8k output tokens) | **~\$0.001 – \$0.005 / video** |
| **Deterministic Fallback Mode** | **\$0.00 / video** | **\$0.0002 – \$0.0005 / video** (compute only) |
| **Temporary Video Storage / Egress** | **\$0.00** (local disk) | **< \$0.001 / video** (ephemeral object storage with 24h TTL) |
| **Total Estimated COGS / Video** | **\$0.00 – \$0.005** | **~\$0.002 – \$0.007 / video** |

> **PM Unit-Economics Note**: At **< \$0.01 per analyzed set**, a consumer tier (\$12–\$19/month for 50–100 analyses) or B2B coach tier (\$49–\$99/month) yields **> 95% gross margin** on inference/compute.

---

## 5. Key Product & Architectural Trade-Offs

| Decision | Chosen Approach | Alternative Considered | Rationale |
|---|---|---|---|
| **Annotation Rendering** | Synchronized HTML5 `<video>` + `<canvas>` overlay | Server-side FFmpeg/OpenCV video re-encoding | Avoids re-encode latency and codec failures, keeps compute cheap, and lets users toggle layers, step frames, and inspect **Observed vs. Estimated** encoding interactively. |
| **CV + LLM Split vs. Pure VLM** | Deterministic CV telemetry + Skill-driven LLM | Sending raw video directly to a Vision-Language Model | Pure VLMs frequently hallucinate joint angles, rep timestamps, and counts. Deterministic CV anchors timestamps/angles repeatably while the LLM applies document reasoning and checks keyframes. |
| **Ambiguity Handling** | Explicit `cannot_assess` + anatomical-offset notes | Forcing a Pass/Fail verdict on every criterion | Preserves lifter and coach trust when 45 lb plates obscure the head, shoes are cropped, or 2D side views hide stance width and knee valgus. |
| **YouTube Format Selection** | Progressive HTTPS H.264/WebM (`yt-dlp` + Node) | HLS `m3u8` merge requiring global `ffmpeg` | Avoids requiring `ffmpeg` on every local evaluator's machine while guaranteeing native `<video>` playback and seeking in Chrome/Edge/Safari. |
| **Local Launch vs. Cloud Hosting** | Reproducible 1-command local launch (`start_app.ps1`) | Cloud deployment with GPU/FFmpeg workers | Maximizes verified functionality inside the 4–6h time box with zero hosting/auth friction; ready for Docker + Cloud Run / ECS deployment. |

---

## 6. Known Limitations

1. **Anatomical Landmark Offset (Ref p. 2, Fig 2-1)**: Standard pose keypoints locate hip and knee joint centers rather than the external *apex in the crease of the shorts* and *top edge of the patella*. Borderline reps within `±3°` of horizontal return `cannot_assess` with an explicit explanation rather than guessing.
2. **Inherent 2D Side-View Blind Spots**: Stance width, ~30° toe-out (Ref pp. 14, 19–20), lateral "knees out" tracking (Ref pp. 14, 22, 33), and grip width/wrist symmetry (Ref pp. 27–29) cannot be verified from a side profile and always return `cannot_assess`.
3. **Barbell Plate Occlusion**: Standard 45 lb bumper plates frequently cover the lifter's head/eyes and rear-delt bar contact point in a strict 90° side view, making eye gaze and low-bar placement unassessable (`cannot_assess`).
4. **Static Camera Assumption**: Horizontal bar-path drift (`bar_horizontal_range_foot_lengths`) assumes a stationary tripod/bench-propped camera; handheld panning introduces apparent horizontal bar motion.
5. **Single-Subject & Lighting Sensitivity**: Extreme backlighting, loose/baggy clothing obscuring hip/knee silhouettes, or multiple lifters passing behind the subject can degrade MediaPipe pose confidence.
6. **Deterministic Fallback Scope**: Without `GEMINI_API_KEY` or `OPENAI_API_KEY`, natural-language edits made *only* in `skills/squat_skill.md` (without updating `skills/squat_criteria.json` or enabling an LLM key) are not semantically interpreted by the local fallback.
