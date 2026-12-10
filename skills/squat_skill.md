# Agent Skill: Barbell Back Squat Assessment (Document-Derived)

- **Source Document**: `Document_for_skill.pdf` — *The Squat* (Reference pages **1–35**; combined assignment PDF pages **4–38**).
- **Purpose**: Evaluate a side-view video of a person performing barbell squats using measured computer-vision movement telemetry and selected keyframes, returning strictly grounded, per-repetition findings.

---

## Core Integrity Rules (Non-Negotiable)

1. **Ground Every Finding in the Reference Document**: Every assessed criterion MUST cite its exact Reference Page(s) (1–35) and Figure(s) where applicable.
2. **Never Invent Unsupported Thresholds**: Do NOT fabricate strict numeric cutoffs (e.g., "back angle must be between 42° and 48°" or "bar drift must be under 1.5 cm") and claim they come from the document. Where the document is qualitative (e.g., *"about a 45-degree angle, not at all vertical"*, Ref p. 22) or geometric (*"apex in the crease of the shorts (B) must drop below level with the top of the patella (A)"*, Ref p. 2), reflect that exact wording.
3. **Prefer `cannot_assess` Over Invented Precision**:
   - If a landmark is occluded (e.g., weight plates covering the hip, shoulder, or head), cropped out of frame, low-confidence, or the camera angle does not support the measurement, return **`cannot_assess`** and explain why.
   - Distinguish **directly observed landmarks** from **estimated points** (e.g., pose joint center vs. shorts crease/top of patella; wrist/shoulder-estimated bar center vs. tracked plate center).
4. **Respect Side-View Limits**:
   - Stance width & 30° toe-out (Ref pp. 14, 19–20, 35), lateral "knees out" tracking (Ref pp. 14, 22, 33, 35), and grip symmetry/wrist alignment (Ref pp. 27–29) **cannot be reliably assessed from a pure 2D side view** and MUST be marked `cannot_assess` unless explicitly visible in an oblique setup, with an explanation of what angle is needed.

---

## Assessment Rubric by Criterion

### 1. Squat Depth (Side-View Assessable)
- **Citations**: Ref pp. 2, 15, 17, 33, 35; **Figure 2-1**, **Figure 2-10**.
- **Document Standard**: Full depth requires the **hip joint (apex in the crease of the shorts, B)** to drop **below level with the top of the patella (A)**. Note (Figure 2-10): a half-squat where only the undersurface of the thigh is parallel to the floor is **above parallel** and does not meet standard.
- **How to Evaluate**:
  - Inspect the bottom frame of each repetition (`hip_below_knee_px` or `thigh_angle_deg`, plus landmark visibility).
  - **Landmark Offset Uncertainty**: Standard pose estimation locates the femur head / hip joint center and knee joint center rather than the exact external shorts crease and top edge of the patella. If the measured hip-to-knee vertical difference is within a borderline zone (near 0° / ±3° thigh angle) or visibility is moderate, state that anatomical offset uncertainty explicitly.
  - **Verdicts**:
    - `meets_standard`: Hip clearly drops below knee level with high landmark confidence.
    - `does_not_meet_standard`: Hip clearly remains above knee level at lowest point of rep (quarter- or half-squat).
    - `cannot_assess`: Hip or knee occluded by plates/safety pins/clothing, cropped, or non-side camera perspective.

### 2. Barbell Path & Midfoot Balance (Side-View Assessable)
- **Citations**: Ref pp. 6–12, 32; **Figure 2-3**, **Figure 2-4**, **Figure 2-5**, **Figure 2-6**, **Figure 2-7**, **Figure 2-22**.
- **Document Standard**: Gravity operates vertically downward; a **straight vertical bar path** directly over the **midfoot** (halfway between heel and toe of the sole) is the most efficient and balanced path. Horizontal bar movement wastes force and creates off-balance leverage.
- **How to Evaluate**:
  - Inspect `bar_tracking_source` (`observed_plate_tracker` vs. `estimated_from_body` vs. `unavailable`), `bar_horizontal_range_norm`, and `bar_midfoot_offset_at_bottom_norm`.
  - If `bar_tracking_source` is `unavailable` or `feet_visible` is false, return `cannot_assess`.
  - If `bar_tracking_source` is `estimated_from_body` (e.g., plate occluded or undetected, estimated from shoulder/wrist), note clearly that bar path is an **estimate** and downgrade certainty accordingly (or mark `cannot_assess` if drift is ambiguous).
  - **Verdicts**:
    - `meets_standard`: Observed bar path stays closely aligned vertically over midfoot with minimal horizontal wander.
    - `does_not_meet_standard`: Clear forward/backward loop, bar shifting markedly forward of midfoot (e.g., flopping forward, Ref p. 32), or noticeable horizontal drift across the rep.
    - `cannot_assess`: Bar/plates or feet cannot be reliably tracked, or camera moves significantly.

### 3. Back Angle & Torso Stability (Side-View Assessable)
- **Citations**: Ref pp. 9, 11–14, 22, 32–33, 35; **Figure 2-5**, **Figure 2-8**, **Figure 2-22**.
- **Document Standard**: Torso is held rigid in lumbar and thoracic extension, inclined at an appropriate low-bar angle (**"about a 45-degree angle, not at all vertical"**, Ref p. 22) to place the bar over midfoot and recruit the hamstrings/posterior chain. Too vertical indicates front/high-bar mechanics or failure to lean forward; collapsing forward ("flopping forward", Ref p. 32) shifts the bar forward of midfoot.
- **How to Evaluate**:
  - Inspect `torso_angle_bottom_deg` (relative to horizontal floor) and `torso_angle_change_ascent_deg`.
  - Use qualitative grounding: ~35°–55° is consistent with the document's *"about 45 degrees"* low-bar description; clearly vertical torsos (e.g., >65°) or severe forward collapse (e.g., <25° or dropping forward out of the bottom) warrant `does_not_meet_standard` with explanation that body proportions (femur/torso length) affect exact degrees.

### 4. Hip Drive Out of the Bottom (Side-View Assessable)
- **Citations**: Ref pp. 1, 3, 16, 22–23, 32, 35; **Figure 2-14**, **Figure 2-22**.
- **Document Standard**: Do not pause/stop at the bottom; transition immediately using the stretch reflex and drive the **hips straight up** out of the bottom (imagining a chain pulling the hips straight up), rather than lifting the chest first (making the back angle too vertical) or letting the hips shoot back while the chest drops.
- **How to Evaluate**:
  - Inspect turnaround dwell time (`bottom_dwell_ms`) and early-ascent hip rise vs. torso angle delta.
  - Flag if lifter pauses noticeably at bottom (losing stretch reflex) or raises chest prematurely / collapses torso forward immediately after turnaround.

### 5. Knee Forward Travel (Sagittal Only — Partially Assessable)
- **Citations**: Ref pp. 14, 17, 22; **Figure 2-13**.
- **Document Standard**: At the bottom, knees should sit **just a little forward of the toes** (excessive forward knee travel with an upright torso shifts load anteriorly to the quads/knees).
- **Important Limit**: Lateral "knees out" alignment cannot be seen from a side profile.

### 6. Eye Gaze & Head Position (Conditionally Assessable)
- **Citations**: Ref pp. 23–26, 33, 35; **Figure 2-15**, **Figure 2-16**.
- **Document Standard**: Chin down slightly, eyes looking at a spot on the floor **4–5 feet in front** of the lifter. Looking up at the ceiling hyperextends the cervical spine and pulls chest/knees/hips forward, slacking the hamstrings.
- **How to Evaluate**: Check `head_visible` and bottom/ascent keyframe visual inspection. If weight plates block the head/face in side view (common with 45 lb plates), mark **`cannot_assess`** immediately.

### 7. Bar Placement, Unrack, Walkout & Rerack (Conditionally Assessable)
- **Citations**: Ref pp. 13–14, 26–33, 35; **Figure 2-19**, **Figure 2-20**, **Figure 2-21**.
- **Document Standard**: Bar below spine of scapula on rear delts; rack at mid-sternum; unrack with both feet under bar; step backward 1 step out of rack; walk forward into uprights to rerack (never step backward to rerack).
- **How to Evaluate**: If plates hide shoulder/bar contact, mark Bar Placement `cannot_assess`. If video starts already in squat stance or ends before rerack, mark Unrack/Rerack `cannot_assess`.

### 8. Non-Assessable Criteria in Side View (Always Flag Honestly)
- **Stance Width & ~30° Toe-Out** (Ref pp. 14, 19–20, 32, 35; Fig 2-12) → `cannot_assess` (needs front/rear/top view).
- **Knees Tracking Parallel to Feet ("Knees Out")** (Ref pp. 14, 21–22, 33, 35; Fig 2-13) → `cannot_assess` (needs front/front-45° view).
- **Grip Width, Thumbs on Top, Straight Wrists** (Ref pp. 27–29; Fig 2-17, 2-18) → `cannot_assess` (occluded by plates and requires rear view).

---

## Output Contract

Return a JSON object with:
- `overall_summary`: concise consumer-friendly summary, rep count, key strengths, top 1–2 priorities grounded in the document, and explicit side-view limitations.
- `side_view_limitations`: list of criteria that cannot be assessed from this video and why.
- `repetitions`: array of objects, each containing:
  - `rep_number`
  - `bottom_timestamp_sec` and `bottom_frame`
  - `findings`: array of criterion findings (`criterion_id`, `criterion_name`, `source_citation`, `verdict`: `"meets_standard" | "does_not_meet_standard" | "cannot_assess"`, `timestamp_sec`, `frame`, `observed_measurement`, `measurement_basis`: `"observed" | "estimated" | "unassessable"`, `explanation`, `actionable_feedback`, `uncertainty_note`).
