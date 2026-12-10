# AI Usage Account & Verification Evidence

## 1. How AI Was Used (Delegation vs. Inspection)

### What Was Delegated
- Parsing the 35-page reference chapter (`Document_for_skill.pdf`, Ref pp. 1–35) into structured JSON (`skills/squat_criteria.json`) and natural-language skill instructions (`skills/squat_skill.md`).
- Scaffolding the FastAPI job API (`backend/main.py`), MediaPipe + OpenCV pipeline (`backend/cv_analyzer.py`), multimodal skill agent (`backend/skill_agent.py`), and Next.js synchronized canvas player (`frontend/src/components/AnnotatedVideoPlayer.tsx`).
- Generating verification test scripts and cropped/unsuitable test recordings.

### What Was Directly Inspected & Verified
- **Reference citations**: Verified every rule against Reference pages 1–35 (combined PDF pp. 4–38), removing any invented numeric thresholds where the document is qualitative (e.g., *"about a 45-degree angle"*, Ref p. 22).
- **Visual landmark & plate placement**: Inspected raw extracted keyframes (`standing.jpg`, `rep_1_bottom.jpg`, `rep_2_bottom.jpg`) and rendered debug overlays (`debug_standing_v2.jpg`, `debug_rep1_v3.jpg`) directly.
- **API & UI build checks**: Ran `npm run build` (0 TypeScript/lint errors) and end-to-end FastAPI `TestClient` checks covering `/api/health`, `/api/skill`, `/api/jobs`, `/api/jobs/{id}/reassess`, and invalid file rejection (`400`).

---

## 2. Meaningful Failures Caught & Corrected

1. **Optical-Flow Tensor Shape Bug (`IndexError`)**:
   - *Failure*: First run on the common YouTube sample crashed with `IndexError: index 1 is out of bounds for axis 1 with size 1` inside `calcOpticalFlowPyrLK` delta calculation (`deltas = good_new - good_old` retained shape `(K, 1, 2)` after boolean masking).
   - *Fix*: Reshaped deltas explicitly (`(good_new - good_old).reshape(-1, 2)`).
2. **False Circle Lock & Missed Head Occlusion on Bumper Plates (Caught via Visual Inspection)**:
   - *Failure*: Inspecting `debug_standing.jpg` and `debug_rep1.jpg` revealed that the initial Hough-circle ROI (`sy - 0.45*torso` to `sy + 0.30*torso`, `max_r = 0.45*torso`) clipped the top half of a 45 lb bumper plate and locked onto a small false edge (`r = 0.047*W`) in front of the lifter's chest—causing `bar_midfoot_offset` to read `1.19` foot-lengths and `head_occluded_by_plate` to report `false` even though the plate completely covered the lifter's head! Furthermore, optical flow lost track on the matte-black plate during fast descent.
   - *Fix*:
     - Expanded the upper-back ROI (`sy - 0.95*torso` to `sy + 0.35*torso`, `max_r = 0.65*torso`), added concentric barbell-sleeve hub scoring + interior uniformity scoring, and replaced fragile LK-only tracking with normalized cross-correlation template matching (`cv2.TM_CCOEFF_NORMED`) + Hough refinement.
     - Fixed pixel-space aspect-ratio distance for `head_occluded_by_plate` (`math.hypot(dx * img_w, dy * img_h)`).
   - *Verified Result*: Re-running on `common_sample.mp4` locked the exact 45 lb bumper plate (`r = 0.1547*W`), tracked it cleanly at bottom (`bar_tracking_basis_at_bottom: "observed"`, `bar_horizontal_range_foot_lengths: 0.42` / `0.39`), measured `torso_angle_bottom_deg` at `44.0°` / `46.1°`, and correctly flagged `head_occluded_by_plate: true` -> `Eye Gaze = cannot_assess`.

---

## 3. Verification Evidence

### Case A — Common Sample Video (`https://youtube.com/shorts/TRvg083BrXY`)
- **Video**: `1080×1920`, `30.0 fps`, `7.83s` (`236` analyzed frames).
- **Framing & Tracking**: `view_quality: "side_profile"` (L/R spread `0.22`), `feet_visible_ratio: 1.0`, `bar_tracking_source: "observed_plate_tracker"` (`plate_radius_norm: 0.1547`).
- **Repetitions**: `2` detected (`Rep 1 bottom = 2.133s / frame 64`, `Rep 2 bottom = 5.933s / frame 178`).
- **Grounded Findings**:
  - *Back Angle*: `44.0°` (Rep 1) and `46.1°` (Rep 2) -> `meets_standard` (Ref pp. 9, 22, *"about 45 degrees"*).
  - *Bar Path*: `0.42` and `0.39` foot-lengths horizontal range -> `meets_standard` (Ref pp. 6–12).
  - *Hip Drive*: `torso_angle_change_early_ascent: +1.5°` (Rep 1) and `-6.2°` (Rep 2) -> `meets_standard` (Ref pp. 1, 22–23, 32).
  - *Squat Depth*: `-1.5°` (Rep 1) and `-1.2°` (Rep 2) -> `cannot_assess` due to borderline `±3°` pose joint-center vs. shorts-crease/patella-top anatomical offset (visual inspection of `rep_1_bottom.jpg` confirms crease of shorts reaches parallel/below).
  - *Eye Gaze*: `cannot_assess` (`head_occluded_by_plate: true`).
  - *Stance Width / Knees Out / Grip*: `cannot_assess` (inherent 2D side-view limit, Ref pp. 14, 19–22, 27–29).

### Case B — Difficult Video: Feet Cropped Out (`samples/difficult_no_feet.mp4`, bottom 16% cropped)
- **Framing & Tracking**: `feet_visible_ratio: 0.0`, `ref_midfoot_x: null`.
- **Verified Behavior**: Pipeline still segments 2 reps and tracks plate, but automatically marks `bar_path_midfoot_balance` and `knee_forward_travel` as **`cannot_assess`** (`"Feet or shoes cropped out of frame"`) instead of inventing a midfoot reference.

### Case C — Unsuitable Recordings (`difficult_cropped_feet_knees.mp4`, `unsuitable_no_person.mp4`, `.txt` upload)
- **Heavily cropped / Blank video**: Cleanly returns error: `"No person reliably detected in video. Ensure full body is well-lit and visible from the side."`
- **Unsupported file extension (`.txt`)**: HTTP `400` with explicit allowed formats list.
