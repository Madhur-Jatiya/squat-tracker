"""Skill-driven AI assessment agent for barbell squat analysis.

Dynamically loads `skills/squat_skill.md` and `skills/squat_criteria.json` on every
invocation so rule updates take effect immediately without changing application code.
Supports Gemini (multimodal), OpenAI (multimodal), and an explicit deterministic
skill fallback when no API key is configured.
"""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx


ROOT_DIR = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT_DIR / "skills"
SKILL_MD_PATH = SKILLS_DIR / "squat_skill.md"
SKILL_CRITERIA_PATH = SKILLS_DIR / "squat_criteria.json"


def load_skill_artifacts() -> Dict[str, Any]:
    """Read skill Markdown and JSON criteria fresh from disk."""
    skill_md = SKILL_MD_PATH.read_text(encoding="utf-8")
    criteria_json = json.loads(SKILL_CRITERIA_PATH.read_text(encoding="utf-8"))
    return {"skill_markdown": skill_md, "criteria_spec": criteria_json}


def _encode_image_b64(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _build_prompt(
    skill_md: str,
    criteria_spec: Dict[str, Any],
    cv_result: Dict[str, Any],
) -> str:
    compact_cv = {
        "video_metadata": cv_result["video_metadata"],
        "camera_and_framing": cv_result["camera_and_framing"],
        "repetitions": cv_result["repetitions"],
    }
    return (
        "You are an expert barbell squat coach acting strictly under the Skill Document below.\n"
        "Follow every rule in the skill document literally:\n"
        "- Do NOT invent thresholds not present in the skill document.\n"
        "- Cite Reference page numbers (Ref pp. 1-35) and Figures for every finding.\n"
        "- Distinguish observed measurements from landmark-based estimates.\n"
        "- If framing, camera angle, or occlusion prevents verification, return verdict='cannot_assess'.\n"
        "- Evaluate ALL criteria listed in the Criteria JSON for each detected repetition "
        "(and if 0 repetitions were detected, explain why in overall_summary and return repetitions=[]).\n\n"
        "=== SKILL DOCUMENT (skills/squat_skill.md) ===\n"
        f"{skill_md}\n\n"
        "=== CRITERIA SPECIFICATION (skills/squat_criteria.json) ===\n"
        f"{json.dumps(criteria_spec, indent=2)}\n\n"
        "=== MEASURED COMPUTER VISION EVIDENCE ===\n"
        f"{json.dumps(compact_cv, indent=2)}\n\n"
        "Return ONLY valid JSON matching this exact schema:\n"
        "{\n"
        '  "overall_summary": {\n'
        '    "headline": "string",\n'
        '    "rep_count": integer,\n'
        '    "summary_text": "string",\n'
        '    "top_priorities": ["string"],\n'
        '    "uncertainty_and_limitations": ["string"]\n'
        "  },\n"
        '  "side_view_limitations": [\n'
        '    {"criterion_id": "string", "criterion_name": "string", "source_citation": "string", "reason": "string"}\n'
        "  ],\n"
        '  "repetitions": [\n'
        "    {\n"
        '      "rep_number": integer,\n'
        '      "bottom_timestamp_sec": number,\n'
        '      "bottom_frame": integer,\n'
        '      "findings": [\n'
        "        {\n"
        '          "criterion_id": "string",\n'
        '          "criterion_name": "string",\n'
        '          "source_citation": "string",\n'
        '          "verdict": "meets_standard | does_not_meet_standard | cannot_assess",\n'
        '          "timestamp_sec": number,\n'
        '          "frame": integer,\n'
        '          "observed_measurement": "string",\n'
        '          "measurement_basis": "observed | estimated | unassessable",\n'
        '          "explanation": "string",\n'
        '          "actionable_feedback": "string",\n'
        '          "uncertainty_note": "string"\n'
        "        }\n"
        "      ]\n"
        "    }\n"
        "  ]\n"
        "}\n"
    )


async def _call_gemini(
    prompt: str, keyframes: List[Path], api_key: str, model: str
) -> Dict[str, Any]:
    parts: List[Dict[str, Any]] = [{"text": prompt}]
    for kf in keyframes[:8]:
        b64 = _encode_image_b64(kf)
        if b64:
            parts.append({"text": f"Keyframe image: {kf.name}"})
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64}})

    candidates = []
    for m in (
        model,
        "gemini-flash-lite-latest",
        "gemini-2.5-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-2.5-flash",
    ):
        if m and m not in candidates:
            candidates.append(m)

    headers = {"Content-Type": "application/json", "X-goog-api-key": api_key}
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    last_exc: Optional[Exception] = None
    data: Optional[Dict[str, Any]] = None
    used_model = model
    parsed: Optional[Dict[str, Any]] = None
    timeout_cfg = httpx.Timeout(120.0, connect=15.0)
    async with httpx.AsyncClient(timeout=timeout_cfg) as client:
        for cand_model in candidates:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:generateContent"
            try:
                resp = await client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(text)
                used_model = cand_model
                break
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                if exc.response.status_code in (404, 429, 500, 502, 503):
                    continue
                raise
            except (httpx.RequestError, json.JSONDecodeError, KeyError, IndexError) as exc:
                last_exc = exc
                continue

    if data is None or parsed is None:
        raise last_exc or RuntimeError("Gemini request failed for all candidate models.")

    usage = data.get("usageMetadata", {})
    return {
        "assessment": parsed,
        "engine": {
            "mode": "llm_skill_agent",
            "provider": "gemini",
            "model": used_model,
            "prompt_tokens": usage.get("promptTokenCount"),
            "output_tokens": usage.get("candidatesTokenCount"),
        },
    }


async def _call_openai(
    prompt: str, keyframes: List[Path], api_key: str, model: str
) -> Dict[str, Any]:
    content: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
    for kf in keyframes[:8]:
        b64 = _encode_image_b64(kf)
        if b64:
            content.append({"type": "text", "text": f"Keyframe image: {kf.name}"})
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "low"},
            })

    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": content}],
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(
            "https://api.openai.com/v1/chat/completions", json=payload, headers=headers
        )
        resp.raise_for_status()
        data = resp.json()

    text = data["choices"][0]["message"]["content"]
    parsed = json.loads(text)
    usage = data.get("usage", {})
    return {
        "assessment": parsed,
        "engine": {
            "mode": "llm_skill_agent",
            "provider": "openai",
            "model": model,
            "prompt_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
        },
    }


def _deterministic_skill_fallback(
    criteria_spec: Dict[str, Any], cv_result: Dict[str, Any], reason: str
) -> Dict[str, Any]:
    """Deterministic fallback grounded strictly in skills/squat_criteria.json when no LLM key is active."""
    framing = cv_result["camera_and_framing"]
    reps = cv_result["repetitions"]
    criteria_by_id = {c["id"]: c for c in criteria_spec["criteria"]}

    view_ok = framing["view_quality"] != "non_side_view"
    feet_ok = framing["feet_visible_ratio"] >= 0.45

    def _cite(cid: str) -> str:
        c = criteria_by_id.get(cid, {})
        pages = ", ".join(str(p) for p in c.get("source_pages", []))
        figs = ", ".join(c.get("source_figures", []))
        return f"Ref pp. {pages}" + (f" ({figs})" if figs else "")

    side_limitations = []
    for c in criteria_spec["criteria"]:
        if c["side_view_assessability"] == "not_assessable":
            side_limitations.append({
                "criterion_id": c["id"],
                "criterion_name": c["name"],
                "source_citation": _cite(c["id"]),
                "reason": c["measurement_guidance"],
            })

    rep_assessments: List[Dict[str, Any]] = []
    issue_counts: Dict[str, int] = {}

    for rep in reps:
        m = rep["metrics"]
        t_bot = rep["bottom_timestamp_sec"]
        f_bot = rep["bottom_frame"]
        findings: List[Dict[str, Any]] = []

        for c in criteria_spec["criteria"]:
            cid = c["id"]
            cname = c["name"]
            cite = _cite(cid)

            if c["side_view_assessability"] == "not_assessable":
                findings.append({
                    "criterion_id": cid,
                    "criterion_name": cname,
                    "source_citation": cite,
                    "verdict": "cannot_assess",
                    "timestamp_sec": t_bot,
                    "frame": f_bot,
                    "observed_measurement": "Not observable in 2D side profile",
                    "measurement_basis": "unassessable",
                    "explanation": c["measurement_guidance"],
                    "actionable_feedback": c["coaching_cues"][0] if c.get("coaching_cues") else "Record front/rear view.",
                    "uncertainty_note": "Side-view camera angle limit.",
                })
                continue

            if not view_ok and cid in {"squat_depth", "back_angle_and_rigidity", "knee_forward_travel"}:
                findings.append({
                    "criterion_id": cid,
                    "criterion_name": cname,
                    "source_citation": cite,
                    "verdict": "cannot_assess",
                    "timestamp_sec": t_bot,
                    "frame": f_bot,
                    "observed_measurement": f"L/R spread ratio {framing['median_lr_spread_ratio']}",
                    "measurement_basis": "unassessable",
                    "explanation": "Camera angle is too far from a side profile, distorting sagittal angles and depth plane.",
                    "actionable_feedback": "Re-record from a 90-degree side profile.",
                    "uncertainty_note": "Non-side-view projection distortion.",
                })
                continue

            if cid == "squat_depth":
                deg = m.get("thigh_below_parallel_deg")
                vis_ok = m.get("hip_visibility", 0) >= 0.45 and m.get("knee_visibility", 0) >= 0.45
                if deg is None or not vis_ok:
                    verdict, basis = "cannot_assess", "unassessable"
                    meas = "Hip or knee landmark occluded/low confidence"
                    expl = "Cannot verify whether the hip crease dropped below the top of the patella."
                    fb = "Ensure plates, safeties, or clothing do not block the hip and knee."
                    unc = "Pose landmark visibility below threshold."
                elif deg >= 2.0:
                    verdict, basis = "meets_standard", "observed"
                    meas = f"Thigh {deg:+.1f} deg below horizontal at bottom"
                    expl = "Hip landmark dropped below knee landmark at the bottom position."
                    fb = "Depth meets the below-parallel standard; maintain full range of motion."
                    unc = "Pose keypoints track joint centers rather than external shorts crease/top of patella."
                elif deg <= -3.0:
                    verdict, basis = "does_not_meet_standard", "observed"
                    meas = f"Thigh {deg:+.1f} deg (above horizontal)"
                    expl = "Hip remained above knee level at the bottom (partial/high squat)."
                    fb = c["coaching_cues"][1]
                    unc = "Pose joint-center approximation; visual check confirms thigh did not break parallel."
                    issue_counts[cname] = issue_counts.get(cname, 0) + 1
                else:
                    verdict, basis = "cannot_assess", "estimated"
                    meas = f"Borderline thigh angle {deg:+.1f} deg"
                    expl = "Depth is within +/-3 deg of horizontal where joint-center pose keypoints cannot reliably distinguish skin-crease depth."
                    fb = "Inspect the bottom keyframe directly to confirm hip crease is clearly below top of patella."
                    unc = "Anatomical landmark offset (joint center vs. shorts crease & top of patella)."

            elif cid == "bar_path_midfoot_balance":
                src = framing["bar_tracking_source"]
                drift = m.get("bar_horizontal_range_foot_lengths")
                off = m.get("bar_midfoot_offset_bottom_foot_lengths")
                if src == "unavailable" or not feet_ok or drift is None:
                    verdict, basis = "cannot_assess", "unassessable"
                    meas = f"Bar source: {src}; feet visible ratio: {framing['feet_visible_ratio']}"
                    expl = "Cannot evaluate vertical alignment over midfoot because bar or feet could not be tracked reliably."
                    fb = "Keep full shoes and barbell plates in frame."
                    unc = "Missing bar or foot reference."
                elif src == "estimated_from_landmarks":
                    verdict, basis = "cannot_assess", "estimated"
                    meas = f"Estimated bar path drift ~{drift} foot-lengths (not direct plate track)"
                    expl = "Plate circle was not directly locked; bar trajectory was estimated from shoulder/wrist keypoints, which is insufficient for strict bar-path grading."
                    fb = "Use clear side framing of the barbell plate for verified bar-path tracking."
                    unc = "Estimated bar position from upper-body landmarks rather than direct plate tracking."
                else:
                    basis = "observed"
                    meas = f"Horiz. bar range: {drift} foot-lengths; bottom midfoot offset: {off:+.2f}" if off is not None else f"Horiz. range: {drift} foot-lengths"
                    if drift <= 0.45 and (off is None or abs(off) <= 0.45):
                        verdict = "meets_standard"
                        expl = "Observed barbell plate path remained closely aligned vertically over the midfoot."
                        fb = "Maintain balanced midfoot pressure throughout descent and ascent."
                    else:
                        verdict = "does_not_meet_standard"
                        expl = "Observed barbell path showed noticeable horizontal drift away from the midfoot vertical line."
                        fb = c["coaching_cues"][1]
                        issue_counts[cname] = issue_counts.get(cname, 0) + 1
                    unc = "2D side projection; midfoot is estimated as midpoint of heel and toe keypoints."

            elif cid == "back_angle_and_rigidity":
                tb = m.get("torso_angle_bottom_deg")
                if tb is None:
                    verdict, basis = "cannot_assess", "unassessable"
                    meas = "Torso landmarks unavailable"
                    expl = "Shoulder or hip visibility insufficient to measure torso angle."
                    fb = "Ensure full torso is visible."
                    unc = "Landmark occlusion."
                else:
                    basis = "observed"
                    meas = f"Torso angle at bottom: {tb:.1f} deg from horizontal"
                    if 30.0 <= tb <= 62.0:
                        verdict = "meets_standard"
                        expl = "Torso inclined in an angled low-bar posture consistent with keeping the bar balanced over midfoot (~45 deg qualitative reference)."
                        fb = "Keep thoracic and lumbar spine locked tight as weight increases."
                    elif tb > 62.0:
                        verdict = "does_not_meet_standard"
                        expl = "Torso is overly vertical at the bottom, resembling a front/high-bar posture that reduces posterior-chain hamstring tension."
                        fb = c["coaching_cues"][0]
                        issue_counts[cname] = issue_counts.get(cname, 0) + 1
                    else:
                        verdict = "does_not_meet_standard"
                        expl = "Torso leaned overly horizontal at the bottom, risking forward collapse."
                        fb = c["coaching_cues"][1]
                        issue_counts[cname] = issue_counts.get(cname, 0) + 1
                    unc = "Document cites ~45 deg qualitatively rather than a strict numeric cutoff; individual femur/torso proportions affect exact angle."

            elif cid == "hip_drive_turnaround":
                td = m.get("torso_angle_change_early_ascent_deg")
                hr = m.get("early_ascent_hip_rise_norm")
                dwell = rep.get("bottom_dwell_ms", 0)
                if td is None or hr is None:
                    verdict, basis = "cannot_assess", "unassessable"
                    meas = "Turnaround telemetry unavailable"
                    expl = "Could not measure hip vs. torso movement immediately out of bottom."
                    fb = "Ensure unobstructed side view."
                    unc = "Insufficient turnaround data."
                else:
                    basis = "observed"
                    meas = f"Early ascent hip rise: {hr:+.2f}, torso angle delta: {td:+.1f} deg, bottom dwell: {dwell} ms"
                    if td > 10.0:
                        verdict = "does_not_meet_standard"
                        expl = "Chest/torso opened upright rapidly immediately out of the bottom, indicating chest-first lift rather than hip drive."
                        fb = c["coaching_cues"][0]
                        issue_counts[cname] = issue_counts.get(cname, 0) + 1
                    elif td < -8.0:
                        verdict = "does_not_meet_standard"
                        expl = "Hips rose while torso pitched further forward ('good-morning' / flopping forward out of bottom)."
                        fb = "Drive hips up while keeping back angle locked tight (Ref p. 32)."
                        issue_counts[cname] = issue_counts.get(cname, 0) + 1
                    else:
                        verdict = "meets_standard"
                        expl = "Hips initiated upward drive while maintaining a stable back angle out of the turnaround."
                        fb = "Continue driving hips straight up without pausing at the bottom."
                    unc = "Measured over ~300ms post-bottom frame window."

            elif cid == "knee_forward_travel":
                kf = m.get("knee_forward_of_toe_foot_lengths")
                if kf is None:
                    verdict, basis = "cannot_assess", "unassessable"
                    meas = "Knee or toe landmark not observed"
                    expl = "Feet or knees were cropped or occluded."
                    fb = "Keep shoes and knees in frame."
                    unc = "Missing foot/knee landmark."
                else:
                    basis = "observed"
                    meas = f"Knee relative to toe at bottom: {kf:+.2f} foot-lengths"
                    if -0.25 <= kf <= 0.45:
                        verdict = "meets_standard"
                        expl = "Knees sit just slightly forward of/near the toes at the bottom, consistent with Figure 2-13."
                        fb = "Lateral knees-out tracking still requires a front/45-degree view."
                    else:
                        verdict = "does_not_meet_standard"
                        expl = "Knees traveled substantially past toes (or stayed far behind), suggesting stance/back-angle imbalance."
                        fb = c["coaching_cues"][0]
                    unc = "Sagittal projection only; lateral 'knees out' cannot be seen in side view."

            elif cid == "eye_gaze_head_position":
                occ = m.get("head_occluded_by_plate", False)
                pitch = m.get("head_pitch_deg")
                if occ or pitch is None:
                    verdict, basis = "cannot_assess", "unassessable"
                    meas = "Head occluded by barbell plate" if occ else "Head landmarks low confidence"
                    expl = "Cannot verify chin/gaze angle because the barbell plate or low confidence obscures the head profile."
                    fb = "Confirm visually that eyes stay fixed on the floor 4-5 ft ahead."
                    unc = "Plate occlusion in 2D side view."
                elif pitch > 12.0:
                    verdict, basis = "does_not_meet_standard", "observed"
                    meas = f"Head pitched upward ({pitch:+.1f} deg)"
                    expl = "Head/gaze appears tilted upward rather than chin-down looking at the floor 4-5 ft ahead."
                    fb = c["coaching_cues"][0]
                    unc = "Derived from ear-to-nose vector; eye pupil direction not directly tracked."
                    issue_counts[cname] = issue_counts.get(cname, 0) + 1
                else:
                    verdict, basis = "meets_standard", "observed"
                    meas = f"Head pitch: {pitch:+.1f} deg (neutral/downward)"
                    expl = "Head and neck angle appear neutral/chin-down rather than hyperextended upward."
                    fb = "Keep eyes anchored on a floor spot 4-5 ft ahead."
                    unc = "Derived from ear-to-nose vector; pupil gaze inferred."

            elif cid == "bar_placement_low_bar":
                verdict, basis = "cannot_assess", "unassessable"
                meas = "Shoulder/scapular spine occluded in side view"
                expl = "In a strict side profile, loaded weight plates and the lifter's arm obscure exact bar placement relative to the spine of the scapula."
                fb = "Film from a rear-45-degree angle to verify bar sits just below the scapular spine."
                unc = "Side-view plate/arm occlusion."

            elif cid == "unrack_walkout_rerack":
                w_ok = framing["walkout_detected"]
                r_ok = framing["rerack_detected"]
                if not w_ok and not r_ok:
                    verdict, basis = "cannot_assess", "unassessable"
                    meas = "Unrack/walkout and rerack not captured"
                    expl = "Video begins with lifter already in stance or ends before reracking."
                    fb = "Include the full unrack, 1-step walkout, and forward rerack to assess setup."
                    unc = "Clip boundaries exclude rack interaction."
                else:
                    verdict, basis = "cannot_assess", "estimated"
                    meas = f"Walkout detected: {w_ok}, Rerack detected: {r_ok}"
                    expl = "Horizontal movement detected, but deterministic fallback cannot reliably verify mid-sternum hook height and forward-into-uprights contact without multimodal visual inspection."
                    fb = c["coaching_cues"][0]
                    unc = "Requires LLM multimodal inspection or explicit rack keypoint tracking."

            else:
                verdict, basis = "cannot_assess", "unassessable"
                meas = "Criterion not mapped in deterministic fallback"
                expl = "New or custom skill rule detected; configure GEMINI_API_KEY or OPENAI_API_KEY for full LLM skill evaluation."
                fb = c["coaching_cues"][0] if c.get("coaching_cues") else "Inspect skill criteria."
                unc = reason

            findings.append({
                "criterion_id": cid,
                "criterion_name": cname,
                "source_citation": cite,
                "verdict": verdict,
                "timestamp_sec": t_bot,
                "frame": f_bot,
                "observed_measurement": meas,
                "measurement_basis": basis,
                "explanation": expl,
                "actionable_feedback": fb,
                "uncertainty_note": unc,
            })

        rep_assessments.append({
            "rep_number": rep["rep_number"],
            "bottom_timestamp_sec": t_bot,
            "bottom_frame": f_bot,
            "findings": findings,
        })

    top_priorities = [
        f"Address {name} (flagged in {cnt}/{len(reps)} reps)."
        for name, cnt in sorted(issue_counts.items(), key=lambda x: x[1], reverse=True)[:2]
    ]
    if not reps:
        headline = "No complete squat repetitions detected"
        summary_text = (
            "The CV pipeline processed the video but did not detect a complete standing-to-bottom-to-standing "
            "squat cycle. Ensure full body is visible and the lifter performs at least one complete repetition."
        )
    elif top_priorities:
        headline = f"Analyzed {len(reps)} repetition(s) — {len(top_priorities)} key form priority identified"
        summary_text = (
            f"Detected {len(reps)} repetition(s) in {framing['view_quality'].replace('_', ' ')} view "
            f"(bar tracking: {framing['bar_tracking_source'].replace('_', ' ')}). "
            "See per-rep findings below with exact Reference Page citations and explicit side-view limits."
        )
    else:
        headline = f"Analyzed {len(reps)} repetition(s) — assessable side-view criteria look solid"
        summary_text = (
            f"Detected {len(reps)} repetition(s). Assessable side-view criteria met the reference standards; "
            "several criteria remain marked 'cannot_assess' due to inherent 2D side-view or occlusion limits."
        )

    return {
        "assessment": {
            "overall_summary": {
                "headline": headline,
                "rep_count": len(reps),
                "summary_text": summary_text,
                "top_priorities": top_priorities or ["Record a front-45-degree angle to verify stance width and knees-out tracking."],
                "uncertainty_and_limitations": [
                    f"Assessment mode: {reason}",
                    f"Camera view classification: {framing['view_quality']} (L/R spread ratio {framing['median_lr_spread_ratio']}).",
                    f"Barbell tracking source: {framing['bar_tracking_source']}.",
                ],
            },
            "side_view_limitations": side_limitations,
            "repetitions": rep_assessments,
        },
        "engine": {
            "mode": "deterministic_skill_fallback",
            "provider": "local_rule_engine",
            "model": "none",
            "note": reason,
        },
    }


async def evaluate_with_skill(cv_result: Dict[str, Any], job_dir: Path) -> Dict[str, Any]:
    """Run the skill-driven assessment agent over CV evidence and keyframes."""
    artifacts = load_skill_artifacts()
    skill_md = artifacts["skill_markdown"]
    criteria_spec = artifacts["criteria_spec"]

    keyframes: List[Path] = []
    kf_dir = job_dir / "keyframes"
    if kf_dir.exists():
        for rep in cv_result.get("repetitions", []):
            for key in ("bottom_keyframe", "ascent_keyframe"):
                p = kf_dir / rep[key]
                if p.exists():
                    keyframes.append(p)

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    preferred = os.getenv("LLM_PROVIDER", "auto").strip().lower()

    prompt = _build_prompt(skill_md, criteria_spec, cv_result)
    errors: List[str] = []

    if preferred in ("auto", "gemini") and gemini_key:
        model = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
        try:
            return await _call_gemini(prompt, keyframes, gemini_key, model)
        except Exception as exc:
            detail = str(exc).strip() or repr(exc)
            errors.append(f"Gemini call failed ({type(exc).__name__}: {detail})")

    if preferred in ("auto", "openai") and openai_key:
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        try:
            return await _call_openai(prompt, keyframes, openai_key, model)
        except Exception as exc:
            detail = str(exc).strip() or repr(exc)
            errors.append(f"OpenAI call failed ({type(exc).__name__}: {detail})")

    fallback_reason = (
        "; ".join(errors) + "; used deterministic skill fallback."
        if errors
        else "No GEMINI_API_KEY or OPENAI_API_KEY configured; evaluated with deterministic skill fallback reading skills/squat_criteria.json."
    )
    return _deterministic_skill_fallback(criteria_spec, cv_result, fallback_reason)


_AI_HEALTH_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_AI_HEALTH_TTL_SEC = 30.0


def _safe_http_error_detail(resp: httpx.Response) -> str:
    """Extract a concise API error message without exposing request headers or keys."""
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            code = err.get("code") or err.get("status") or resp.status_code
            msg = err.get("message") or resp.reason_phrase
            return f"{code}: {str(msg)[:180]}"
    except Exception:
        pass
    return f"HTTP {resp.status_code}: {resp.reason_phrase}"


async def _probe_gemini_health(
    api_key: str, model: str, skill_text: str, probe: bool
) -> Dict[str, Any]:
    if not api_key:
        return {
            "configured": False,
            "model": model,
            "status": "unconfigured",
            "can_process_video": False,
            "probe_tokens": None,
            "rate_limit_remaining": None,
            "rate_limit_note": "GEMINI_API_KEY is not set.",
            "error": None,
        }

    headers = {"Content-Type": "application/json", "X-goog-api-key": api_key}
    candidates = []
    for m in (
        model,
        "gemini-flash-lite-latest",
        "gemini-2.5-flash-lite",
        "gemini-3.5-flash-lite",
    ):
        if m and m not in candidates:
            candidates.append(m)

    async with httpx.AsyncClient(timeout=15.0) as client:
        if not probe:
            try:
                resp = await client.get(
                    "https://generativelanguage.googleapis.com/v1beta/models",
                    headers={"X-goog-api-key": api_key},
                )
                if resp.status_code == 200:
                    return {
                        "configured": True,
                        "model": model,
                        "status": "key_valid_unprobed",
                        "can_process_video": True,
                        "probe_tokens": None,
                        "rate_limit_remaining": None,
                        "rate_limit_note": "Auth verified via /models (0 tokens). Pass probe=true to verify live generation quota.",
                        "error": None,
                    }
                status = "invalid_key" if resp.status_code in (400, 401, 403) else "error"
                return {
                    "configured": True,
                    "model": model,
                    "status": status,
                    "can_process_video": False,
                    "probe_tokens": None,
                    "rate_limit_remaining": None,
                    "rate_limit_note": None,
                    "error": _safe_http_error_detail(resp),
                }
            except Exception as exc:
                return {
                    "configured": True,
                    "model": model,
                    "status": "unreachable",
                    "can_process_video": False,
                    "probe_tokens": None,
                    "rate_limit_remaining": None,
                    "rate_limit_note": None,
                    "error": str(exc),
                }

        last_status = "error"
        last_err: Optional[str] = None
        payload = {
            "contents": [{"parts": [{"text": "Reply OK"}]}],
            "generationConfig": {"maxOutputTokens": 1, "temperature": 0.0},
        }
        for cand_model in candidates:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:generateContent"
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    usage = data.get("usageMetadata", {})
                    skill_tokens = None
                    try:
                        ct_resp = await client.post(
                            f"https://generativelanguage.googleapis.com/v1beta/models/{cand_model}:countTokens",
                            json={"contents": [{"parts": [{"text": skill_text}]}]},
                            headers=headers,
                        )
                        if ct_resp.status_code == 200:
                            skill_tokens = ct_resp.json().get("totalTokens")
                    except Exception:
                        pass
                    return {
                        "configured": True,
                        "model": cand_model,
                        "status": "ready",
                        "can_process_video": True,
                        "probe_tokens": {
                            "prompt_tokens": usage.get("promptTokenCount"),
                            "output_tokens": usage.get("candidatesTokenCount"),
                        },
                        "skill_prompt_tokens": skill_tokens,
                        "rate_limit_remaining": None,
                        "rate_limit_note": "Gemini API does not expose remaining balance headers; live 1-token probe succeeded.",
                        "error": None,
                    }
                last_err = _safe_http_error_detail(resp)
                if resp.status_code in (400, 401, 403):
                    last_status = "invalid_key"
                    break
                if resp.status_code in (429, 503):
                    last_status = "quota_exhausted"
                    continue
                if resp.status_code == 404:
                    last_status = "model_not_found"
                    continue
                last_status = "error"
            except Exception as exc:
                last_status = "unreachable"
                last_err = str(exc)

        return {
            "configured": True,
            "model": model,
            "status": last_status,
            "can_process_video": False,
            "probe_tokens": None,
            "rate_limit_remaining": None,
            "rate_limit_note": "Live probe failed; deterministic fallback will handle uploads.",
            "error": last_err,
        }


async def _probe_openai_health(api_key: str, model: str, probe: bool) -> Dict[str, Any]:
    if not api_key:
        return {
            "configured": False,
            "model": model,
            "status": "unconfigured",
            "can_process_video": False,
            "probe_tokens": None,
            "rate_limit_remaining": None,
            "rate_limit_note": "OPENAI_API_KEY is not set.",
            "error": None,
        }

    headers = {"Authorization": f"Bearer {api_key}"}
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            if not probe:
                resp = await client.get("https://api.openai.com/v1/models", headers=headers)
                if resp.status_code == 200:
                    return {
                        "configured": True,
                        "model": model,
                        "status": "key_valid_unprobed",
                        "can_process_video": True,
                        "probe_tokens": None,
                        "rate_limit_remaining": None,
                        "rate_limit_note": "Auth verified via /models (0 tokens). Pass probe=true to verify quota & rate-limit headers.",
                        "error": None,
                    }
                status = "invalid_key" if resp.status_code == 401 else "error"
                return {
                    "configured": True,
                    "model": model,
                    "status": status,
                    "can_process_video": False,
                    "probe_tokens": None,
                    "rate_limit_remaining": None,
                    "rate_limit_note": None,
                    "error": _safe_http_error_detail(resp),
                }

            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                json={
                    "model": model,
                    "max_tokens": 1,
                    "temperature": 0.0,
                    "messages": [{"role": "user", "content": "Reply OK"}],
                },
                headers=headers,
            )
            rl = {
                "requests_remaining": resp.headers.get("x-ratelimit-remaining-requests"),
                "requests_limit": resp.headers.get("x-ratelimit-limit-requests"),
                "tokens_remaining": resp.headers.get("x-ratelimit-remaining-tokens"),
                "tokens_limit": resp.headers.get("x-ratelimit-limit-tokens"),
            }
            if resp.status_code == 200:
                data = resp.json()
                usage = data.get("usage", {})
                return {
                    "configured": True,
                    "model": model,
                    "status": "ready",
                    "can_process_video": True,
                    "probe_tokens": {
                        "prompt_tokens": usage.get("prompt_tokens"),
                        "output_tokens": usage.get("completion_tokens"),
                    },
                    "rate_limit_remaining": rl,
                    "rate_limit_note": "Live 1-token probe succeeded.",
                    "error": None,
                }
            detail = _safe_http_error_detail(resp)
            if resp.status_code == 401:
                status = "invalid_key"
            elif resp.status_code == 429:
                status = "quota_exhausted" if "insufficient_quota" in detail.lower() else "rate_limited"
            elif resp.status_code == 404:
                status = "model_not_found"
            else:
                status = "error"
            return {
                "configured": True,
                "model": model,
                "status": status,
                "can_process_video": False,
                "probe_tokens": None,
                "rate_limit_remaining": rl if any(rl.values()) else None,
                "rate_limit_note": "Live probe failed; deterministic fallback will handle uploads.",
                "error": detail,
            }
        except Exception as exc:
            return {
                "configured": True,
                "model": model,
                "status": "unreachable",
                "can_process_video": False,
                "probe_tokens": None,
                "rate_limit_remaining": None,
                "rate_limit_note": None,
                "error": str(exc),
            }


async def check_ai_health(probe: bool = True, refresh: bool = False) -> Dict[str, Any]:
    """Verify configured LLM keys/quota without blocking uploads; disclose fallback readiness."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
    openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    preferred = os.getenv("LLM_PROVIDER", "auto").strip().lower()

    cache_key = (
        probe,
        preferred,
        bool(gemini_key),
        gemini_model,
        bool(openai_key),
        openai_model,
    )
    now = time.time()
    if not refresh and cache_key in _AI_HEALTH_CACHE:
        ts, cached_payload = _AI_HEALTH_CACHE[cache_key]
        if now - ts < _AI_HEALTH_TTL_SEC:
            return {**cached_payload, "cached": True}

    artifacts = load_skill_artifacts()
    skill_text = (
        artifacts["skill_markdown"]
        + "\n"
        + json.dumps(artifacts["criteria_spec"], indent=2)
    )
    approx_skill_tokens = max(1, len(skill_text) // 4)

    gemini_info = await _probe_gemini_health(gemini_key, gemini_model, skill_text, probe)
    openai_info = await _probe_openai_health(openai_key, openai_model, probe)

    if preferred == "gemini":
        active_route = "gemini" if gemini_info["can_process_video"] else "deterministic_skill_fallback"
    elif preferred == "openai":
        active_route = "openai" if openai_info["can_process_video"] else "deterministic_skill_fallback"
    else:
        if gemini_info["can_process_video"]:
            active_route = "gemini"
        elif openai_info["can_process_video"]:
            active_route = "openai"
        else:
            active_route = "deterministic_skill_fallback"

    exact_skill_tokens = gemini_info.get("skill_prompt_tokens") or approx_skill_tokens
    payload = {
        "status": "ai_ready" if active_route != "deterministic_skill_fallback" else "fallback_active",
        "llm_provider_setting": preferred,
        "active_route": active_route,
        "upload_blocked": False,
        "fallback_ready": True,
        "fallback_note": (
            "Uploads are never blocked: if AI keys are invalid or have 0 remaining tokens/quota, "
            "analysis automatically runs using deterministic_skill_fallback."
        ),
        "estimated_tokens_per_video": {
            "skill_rubric_tokens": exact_skill_tokens,
            "typical_2_rep_clip_total": exact_skill_tokens + 10000,
            "typical_5_rep_1min_clip_total": exact_skill_tokens + 17000,
            "max_keyframes_sent": 8,
        },
        "providers": {
            "gemini": gemini_info,
            "openai": openai_info,
        },
        "cached": False,
        "checked_at_epoch": round(now, 2),
    }
    _AI_HEALTH_CACHE[cache_key] = (now, payload)
    return payload
