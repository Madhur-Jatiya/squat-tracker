# Build Note — SquatTracker (AI Squat Standards Coach)

## 1. Architecture & Technology Choices

SquatTracker separates **deterministic computer vision**, **document-derived domain rules**, and **consumer presentation** into three clean layers:

1. **Decoupled Agent Skill (`skills/squat_skill.md`, `skills/squat_criteria.json`)**
   - Parsed from `Document_for_skill.pdf` (*The Squat*, Reference pages 1–35 / combined PDF pages 4–38).
   - Loaded fresh from disk on every assessment or re-evaluation (`POST /api/jobs/{id}/reassess`), allowing domain rules or thresholds to be modified live without rewriting or redeploying application code.
   - Explicitly classifies each criterion as `assessable`, `partially_assessable`, `conditionally_assessable`, or `not_assessable` from a 2D side-view camera.

2. **Computer Vision Telemetry Engine (`backend/cv_analyzer.py`)**
   - **Pose Estimation**: `mediapipe==0.10.21` (`mp.solutions.pose.Pose`, `model_complexity=1`) extracts 2D/3D landmarks + per-landmark `visibility` scores at up to ~24 fps.
   - **Barbell Plate Tracker**: Multi-scale OpenCV Hough circle detection + concentric sleeve-hub scoring around the upper-back ROI, followed by normalized cross-correlation template matching (`cv2.TM_CCOEFF_NORMED`) and local Hough refinement. When a plate is not reliably locked, it transparently falls back to landmark-based estimation (`estimated_from_landmarks`) or `unavailable` rather than inventing precision.
   - **Repetition Segmentation**: Smoothed vertical hip trajectory detects bottom turnarounds, descent/ascent boundaries, bottom dwell time, and extracts clean unannotated JPEG keyframes (`standing.jpg`, `rep_N_bottom.jpg`, `rep_N_ascent.jpg`).

3. **Skill-Driven Assessment Agent (`backend/skill_agent.py`)**
   - Supports **Gemini (`gemini-2.5-flash`)** and **OpenAI (`gpt-4o-mini`)** multimodal evaluation over structured CV telemetry + extracted keyframes.
   - Includes a **Deterministic Skill Fallback** reading `skills/squat_criteria.json` directly when no LLM API key is configured, and explicitly discloses the active engine mode in both the API payload and UI.

4. **Consumer Frontend (`frontend/`)**
   - Next.js 14 + TypeScript + Tailwind CSS.
   - HTML5 `<video>` + synchronized `<canvas>` overlay (`AnnotatedVideoPlayer.tsx`) for frame-accurate playback (`0.25x` / `0.5x` / `1x`, frame-stepping, clickable rep-bottom shortcuts, solid **Observed** vs. dashed **Estimated** encoding).
   - Interactive **Skill Inspector** modal (`SkillInspectorModal.tsx`) to inspect the live skill and trigger instant re-evaluation after rule edits.

---

## 2. Actual Time & Cost Breakdown

- **Actual Build & Verification Time**: ~50 minutes (interactive AI-assisted engineering + real-video debugging and verification within the 4–6 hour assignment box).
- **Build Cost**: Local execution using open-source Python (`FastAPI`, `MediaPipe`, `OpenCV`) and `Next.js` (\$0 infrastructure cost).
- **Per-Video Inference Cost**:
  - **CV Pipeline**: \$0.00/video (runs on CPU locally in ~3–8 seconds for a 10–15s clip).
  - **LLM Skill Agent (when API key configured)**: ~3,500–5,000 input tokens (skill + compact rep telemetry + 2–6 low-detail keyframes) and ~1,200–1,800 output tokens ≈ **\$0.001–\$0.005 per video** on `gemini-2.5-flash` or `gpt-4o-mini`.
  - **Deterministic Skill Fallback**: \$0.00/video.

---

## 3. Key Product & Architectural Trade-Offs

| Decision | Chosen Approach | Alternative Rejected | PM Rationale |
|---|---|---|---|
| **Video Annotation Delivery** | Synchronized HTML5 `<video>` + `<canvas>` overlay | Server-side FFmpeg/OpenCV re-encoded MP4 | Zero re-encode latency, lower compute cost, and users can toggle layers, frame-step, and distinguish observed vs. estimated points interactively. |
| **Measurement + Reasoning Split** | Deterministic CV telemetry + Skill-driven LLM | End-to-end VLM video prompt alone | Pure VLMs hallucinate angles and rep counts. Deterministic CV ensures repeatable timestamps/measurements while the Skill Agent enforces Reference pp. 1–35 citations. |
| **Borderline & Side-View Ambiguity** | Explicit `cannot_assess` + anatomical-offset notes | Forced Pass/Fail score on every criterion | Builds user and coach trust; prevents false negatives/positives when plates occlude the head or side angle hides toe-out/valgus. |
| **Local Launch vs. Hosted** | Reproducible local launch (`start_app.ps1`) | Cloud GPU/container deployment | Fits the 4–6h time box cleanly without hosting costs or cold-start limits; ready to containerize (Docker) for production. |

---

## 4. Known Limitations

1. **Anatomical Landmark Offset (Ref p. 2, Fig 2-1)**: Standard pose keypoints estimate hip joint center and knee joint center rather than the external *apex in the crease of the shorts* and *top of the patella*. Borderline reps (`±3°` around horizontal) are flagged as `cannot_assess` with an explicit note rather than over-claiming precision.
2. **2D Side-View Limits**: Stance width, ~30° toe-out, lateral "knees out" tracking, and grip width symmetry cannot be verified from a side profile.
3. **Plate Occlusion**: Large 45 lb bumper plates frequently obscure the head/eyes and shoulder/scapular spine in a strict 90° side view, making eye gaze and low-bar placement `cannot_assess`.
4. **Camera Movement**: Horizontal bar-path drift assumes a mostly stationary camera; handheld panning introduces apparent horizontal bar shift.
5. **Deterministic Fallback Scope**: Without `GEMINI_API_KEY` or `OPENAI_API_KEY`, custom natural-language rules added only to `skills/squat_skill.md` (without updating `squat_criteria.json` or enabling an LLM key) will not be interpreted semantically by the fallback.
