# 15-Minute Senior PM Walkthrough Guide

Use this structure to lead the 15-minute review with strong **Product Management judgment** backed by **engineering depth**.

---

## Part 1: 5-Minute Product Pitch (To a Prospective Customer)

### 1. Customer & Problem Discovery (60 sec)
- **Target ICP**:
  - *Primary consumer*: Self-coached barbell lifters filming sets at the gym who want objective form checks against proven coaching standards without hiring a \$150/hr coach for every session.
  - *Commercial B2B expansion*: Online strength coaches and physical therapy clinics reviewing 50+ client squat videos/week who need automated pre-annotation and rep-bottom timestamps.
- **Core Pain Point**: Existing AI fitness apps give **false confidence**—inventing arbitrary scores ("Depth: 84/100") even when plates block the camera or the angle can't show knee valgus. Lifters stop trusting the tool after one obvious hallucination.

### 2. Value Proposition & Product Differentiation (90 sec)
- **Document-Grounded Coaching**: Every finding cites exact rules and page numbers from the reference standard (*Starting Strength* Squat chapter, Ref pp. 1–35)—not generic LLM fitness platitudes.
- **Epistemic Honesty ("Trust by Design")**: SquatTracker explicitly separates **Observed** landmarks (solid markers) from **Estimated** points (dashed markers) and returns **`Cannot Assess`** when a 45 lb plate covers the lifter's head or a 2D side view hides toe-out/knees-out.
- **Evidence-First UX**: Clickable timestamps and bottom keyframes let the lifter see *why* a cue was given in 5 seconds.

### 3. Business Model, Unit Economics & Scope Discipline (90 sec)
- **Unit Economics**: Local/CPU CV keeps compute near zero; multimodal skill reasoning costs **~\$0.001–\$0.005 per video**—enabling a healthy SaaS margin at \$12–\$19/mo (consumer) or \$49–\$99/mo (coach seats).
- **Deliberate MVP Non-Goals**: No multi-camera 3D reconstruction or live gym-mirror streaming in v1—we proved the core async upload → annotation → cited feedback loop first.

---

## Part 2: 10-Minute Live Demo & Technical Deep Dive

### 1. Walk the Live Flow (`http://127.0.0.1:3000`)
1. Show the **Upload Screen**: point out explicit format limits (`MP4/MOV/WebM`, `90s`, `100MB`), recording requirements (`90° side profile`, full body + shoes), and honest pre-disclosure of what side-view cannot verify.
2. Upload `samples/common_sample.mp4`: show live upload %, processing stages, and resulting dashboard.
3. Scrub the **Synchronized Canvas Player**:
   - Jump to `Rep 1 Bottom (2.13s)` and `Rep 2 Bottom (5.93s)` at `0.25x` speed.
   - Toggle overlays (`Skeleton`, `Bar Path`, `Midfoot Line`, `Depth Line`) and highlight **Solid = Observed** vs. **Dashed = Estimated**.
4. Review **Per-Rep Findings**:
   - Point out `Back Angle (44.0° / 46.1°)` citing `Ref pp. 9, 22`, `Bar Path` citing `Ref pp. 6–12`, and why `Eye Gaze` & `Stance/Knees Out` honestly say **`Cannot Assess`** (plate covers head; side view cannot see toe-out).
5. Show **Failure / Unsuitable Handling**: upload `samples/difficult_no_feet.mp4` (shows `Bar Path` -> `Cannot Assess`) or `samples/unsuitable_no_person.mp4` (clean error message).

### 2. Live Rule Change Demo (Expected Interview Test!)
If the interviewer asks to **change a rule in the source document**:
1. Click **"Inspect Skill & Rules"** in the header to show `skills/squat_skill.md` live.
2. Edit `skills/squat_criteria.json` / `skills/squat_skill.md` (or `backend/skill_agent.py` if testing deterministic fallback thresholds; note that with `GEMINI_API_KEY` or `OPENAI_API_KEY` set in `.env`, editing `skills/squat_skill.md` alone changes the LLM agent's verdicts immediately!).
3. Click **"Re-evaluate Video with Updated Skill"** (`POST /api/jobs/{id}/reassess`)—updated findings render in seconds without re-running CV.

### 3. Likely Interview Questions & Crisp PM Answers
- *"How would you reduce the borderline depth `cannot_assess` cases?"*
  - Two product paths: (1) Guided camera setup checklist / calibration overlay before recording, and (2) Fine-tuning a lightweight keypoint offset regressor from joint centers to external shorts-crease/patella-top on labeled squat frames.
- *"How did you catch an AI mistake?"*
  - Tell the **45 lb bumper plate ROI & head-occlusion bug** story: visual inspection of `debug_standing.jpg` caught a false circle lock and missed plate occlusion before shipping.
- *"What would you build next in v2?"*
  - Dual-angle support (side + front-45° to unlock stance width & knees-out), set-over-set fatigue trend tracking, and coach-editable skill presets.
