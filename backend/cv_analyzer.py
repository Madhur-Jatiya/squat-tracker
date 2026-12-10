"""Computer vision pipeline for side-view barbell squat analysis.

Extracts MediaPipe Pose landmarks, tracks the barbell plate/bar-end (distinguishing
observed tracking from landmark-based estimates), segments repetitions, computes
biomechanical metrics grounded in the reference document, and saves clean keyframes.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

os.environ.setdefault(
    "MPLCONFIGDIR", str(Path(__file__).resolve().parent / ".mplconfig")
)

import cv2
import mediapipe as mp
import numpy as np


SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
MAX_DURATION_SEC = 90.0
MAX_FILE_SIZE_MB = 100.0
TARGET_ANALYSIS_FPS = 24.0


@dataclass
class Point2D:
    x: float  # normalized [0, 1]
    y: float  # normalized [0, 1]
    visibility: float
    basis: str  # "observed" | "estimated" | "unassessable"


def _dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _torso_angle_horizontal_deg(
    shoulder: Tuple[float, float], hip: Tuple[float, float]
) -> float:
    """Angle of torso segment relative to horizontal floor (0=horizontal, 90=vertical)."""
    dx = abs(shoulder[0] - hip[0])
    dy = hip[1] - shoulder[1]  # positive when shoulder is above hip (image Y down)
    return math.degrees(math.atan2(dy, max(dx, 1e-6)))


def _thigh_angle_below_horizontal_deg(
    hip: Tuple[float, float], knee: Tuple[float, float]
) -> float:
    """Angle of femur relative to horizontal; >0 means hip is below knee (below parallel)."""
    dx = abs(knee[0] - hip[0])
    dy = hip[1] - knee[1]  # positive when hip Y > knee Y (hip lower than knee)
    return math.degrees(math.atan2(dy, max(dx, 1e-6)))


def _knee_angle_deg(
    hip: Tuple[float, float], knee: Tuple[float, float], ankle: Tuple[float, float]
) -> float:
    """Internal knee angle formed by femur and tibia in degrees."""
    v1 = (hip[0] - knee[0], hip[1] - knee[1])
    v2 = (ankle[0] - knee[0], ankle[1] - knee[1])
    n1 = math.hypot(*v1)
    n2 = math.hypot(*v2)
    if n1 < 1e-6 or n2 < 1e-6:
        return 180.0
    cos_a = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return math.degrees(math.acos(cos_a))


def _moving_average(values: List[float], window: int) -> List[float]:
    if window <= 1 or len(values) < 3:
        return list(values)
    arr = np.array(values, dtype=np.float64)
    kernel = np.ones(window, dtype=np.float64) / window
    padded = np.pad(arr, (window // 2, window - 1 - window // 2), mode="edge")
    return np.convolve(padded, kernel, mode="valid").tolist()


def _detect_plate_candidates(
    gray: np.ndarray,
    shoulder_px: Tuple[float, float],
    torso_px: float,
    img_w: int,
    img_h: int,
) -> List[Tuple[float, float, float, float]]:
    """Detect circular barbell plate candidates near the visible shoulder/upper back.

    Uses expanded vertical ROI (plates extend above the shoulder), multi-scale Hough
    circles, interior darkness/uniformity, and concentric barbell-sleeve hub support.
    Returns list of (cx, cy, radius, score).
    """
    if torso_px < 20:
        return []
    sx, sy = shoulder_px
    x1 = max(0, int(sx - 0.65 * torso_px))
    x2 = min(img_w, int(sx + 0.65 * torso_px))
    y1 = max(0, int(sy - 0.95 * torso_px))
    y2 = min(img_h, int(sy + 0.35 * torso_px))
    if x2 - x1 < 32 or y2 - y1 < 32:
        return []

    roi = gray[y1:y2, x1:x2]
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    roi_eq = clahe.apply(roi)
    blurred = cv2.GaussianBlur(roi_eq, (9, 9), 2.0)

    # Outer plate radius typically spans 0.22..0.62 * torso_px (e.g. 45 lb bumper plate)
    min_r = max(16, int(0.20 * torso_px))
    max_r = max(min_r + 12, int(0.65 * torso_px))

    outer_circles = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(20, int(0.25 * torso_px)),
        param1=70,
        param2=26,
        minRadius=min_r,
        maxRadius=max_r,
    )
    if outer_circles is None:
        return []

    # Also detect small barbell sleeve / end-cap circles for concentricity bonus
    hub_min_r = max(5, int(0.04 * torso_px))
    hub_max_r = max(hub_min_r + 6, int(0.14 * torso_px))
    hub_circles = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(10, int(0.10 * torso_px)),
        param1=70,
        param2=22,
        minRadius=hub_min_r,
        maxRadius=hub_max_r,
    )
    hubs = [(float(h[0]), float(h[1]), float(h[2])) for h in hub_circles[0]] if hub_circles is not None else []

    edges = cv2.Canny(blurred, 45, 130)
    results: List[Tuple[float, float, float, float]] = []
    angles = np.linspace(0, 2 * np.pi, 36, endpoint=False)

    for c in outer_circles[0]:
        lx, ly, r = float(c[0]), float(c[1]), float(c[2])
        cx, cy = x1 + lx, y1 + ly

        # Rim edge support
        pxs = np.clip((lx + r * np.cos(angles)).astype(int), 0, roi.shape[1] - 1)
        pys = np.clip((ly + r * np.sin(angles)).astype(int), 0, roi.shape[0] - 1)
        edge_support = float(np.mean(edges[pys, pxs] > 0))
        if edge_support < 0.16:
            continue

        # Concentric barbell sleeve hub bonus (very strong cue for real barbell plates)
        concentric_bonus = 0.0
        for hx, hy, _ in hubs:
            if math.hypot(hx - lx, hy - ly) < 0.18 * r:
                concentric_bonus = 1.2
                break

        # Interior uniformity / plate-disc check (avoid hollow background rings/clocks)
        inner_r = max(4, int(r * 0.65))
        iy1, iy2 = max(0, int(ly - inner_r)), min(roi.shape[0], int(ly + inner_r))
        ix1, ix2 = max(0, int(lx - inner_r)), min(roi.shape[1], int(lx + inner_r))
        patch = roi[iy1:iy2, ix1:ix2]
        uniformity_bonus = 0.0
        if patch.size > 0:
            std_val = float(np.std(patch))
            if std_val < 55.0:
                uniformity_bonus = 0.4

        # Prefer circles horizontally close to shoulder (bar sits over upper back/midfoot)
        horiz_dist = abs(cx - sx) / max(torso_px, 1.0)
        vert_dist = abs(cy - (sy - 0.30 * torso_px)) / max(torso_px, 1.0)
        score = edge_support * 2.0 + concentric_bonus + uniformity_bonus - horiz_dist * 1.1 - vert_dist * 0.4
        results.append((cx, cy, r, score))

    results.sort(key=lambda item: item[3], reverse=True)
    return results


def _select_initial_plate(
    frames_gray: List[np.ndarray],
    shoulder_pts_px: List[Optional[Tuple[float, float]]],
    torso_px_list: List[float],
    img_w: int,
    img_h: int,
) -> Optional[Tuple[int, float, float, float]]:
    """Find consensus plate (frame_idx, cx, cy, radius) across early frames."""
    sample_indices = list(range(0, min(len(frames_gray), 45), max(1, min(len(frames_gray), 45) // 12)))
    votes: List[Tuple[int, float, float, float, float]] = []

    for idx in sample_indices:
        sh = shoulder_pts_px[idx]
        t_px = torso_px_list[idx]
        if sh is None or t_px < 25:
            continue
        cands = _detect_plate_candidates(frames_gray[idx], sh, t_px, img_w, img_h)
        if cands:
            cx, cy, r, score = cands[0]
            votes.append((idx, cx, cy, r, score))

    if len(votes) < 3:
        return None

    # Find cluster with consistent radius & offset relative to shoulder
    best_cluster: List[Tuple[int, float, float, float, float]] = []
    for v in votes:
        _, cx, cy, r, _ = v
        sh = shoulder_pts_px[v[0]]
        if sh is None:
            continue
        dx, dy = cx - sh[0], cy - sh[1]
        cluster = []
        for other in votes:
            osh = shoulder_pts_px[other[0]]
            if osh is None:
                continue
            odx, ody = other[1] - osh[0], other[2] - osh[1]
            if (
                abs(odx - dx) < 0.12 * torso_px_list[v[0]]
                and abs(ody - dy) < 0.12 * torso_px_list[v[0]]
                and abs(other[3] - r) < 0.25 * r
            ):
                cluster.append(other)
        if len(cluster) > len(best_cluster):
            best_cluster = cluster

    if len(best_cluster) < 3:
        return None

    best_cluster.sort(key=lambda item: item[4], reverse=True)
    idx, cx, cy, r, _ = best_cluster[0]
    return (idx, cx, cy, r)


def _track_barbell_across_frames(
    frames_gray: List[np.ndarray],
    shoulder_pts_px: List[Optional[Tuple[float, float]]],
    wrist_pts_px: List[Optional[Tuple[float, float]]],
    torso_px_list: List[float],
    img_w: int,
    img_h: int,
) -> Tuple[List[Dict[str, Any]], str, Optional[float]]:
    """Track barbell center across all analyzed frames.

    Returns (per_frame_bar_list, overall_source, avg_plate_radius_norm).
    """
    n = len(frames_gray)
    seed = _select_initial_plate(frames_gray, shoulder_pts_px, torso_px_list, img_w, img_h)

    bar_frames: List[Dict[str, Any]] = [
        {"x": None, "y": None, "radius": None, "basis": "unassessable", "confidence": 0.0}
        for _ in range(n)
    ]

    if seed is None:
        # Fallback cleanly to landmark-based bar estimate (marked explicitly as estimated)
        for i in range(n):
            sh = shoulder_pts_px[i]
            wr = wrist_pts_px[i]
            if sh is not None and wr is not None:
                bx = 0.72 * sh[0] + 0.28 * wr[0]
                by = 0.72 * sh[1] + 0.28 * wr[1]
                bar_frames[i] = {
                    "x": bx / img_w,
                    "y": by / img_h,
                    "radius": None,
                    "basis": "estimated",
                    "confidence": 0.45,
                }
            elif sh is not None:
                bar_frames[i] = {
                    "x": sh[0] / img_w,
                    "y": sh[1] / img_h,
                    "radius": None,
                    "basis": "estimated",
                    "confidence": 0.35,
                }
        has_est = any(f["basis"] == "estimated" for f in bar_frames)
        return bar_frames, ("estimated_from_landmarks" if has_est else "unavailable"), None

    seed_idx, seed_cx, seed_cy, plate_r = seed
    # Extract plate patch template from seed frame for rigid template tracking
    pad = int(round(plate_r * 1.15))
    tx1 = max(0, int(round(seed_cx)) - pad)
    tx2 = min(img_w, int(round(seed_cx)) + pad)
    ty1 = max(0, int(round(seed_cy)) - pad)
    ty2 = min(img_h, int(round(seed_cy)) + pad)
    template = frames_gray[seed_idx][ty1:ty2, tx1:tx2]
    t_center_dx = seed_cx - tx1
    t_center_dy = seed_cy - ty1

    for idx in range(n):
        cur_gray = frames_gray[idx]
        sh = shoulder_pts_px[idx]
        t_px = torso_px_list[idx] if torso_px_list[idx] > 20 else torso_px_list[seed_idx]

        cx, cy, conf = None, None, 0.0

        # 1. Search shoulder-centered ROI via normalized template matching
        if template.shape[0] >= 16 and template.shape[1] >= 16:
            if sh is not None:
                rx1 = max(0, int(sh[0] - 0.9 * t_px - pad))
                rx2 = min(img_w, int(sh[0] + 0.9 * t_px + pad))
                ry1 = max(0, int(sh[1] - 1.15 * t_px - pad))
                ry2 = min(img_h, int(sh[1] + 0.55 * t_px + pad))
            else:
                rx1, rx2, ry1, ry2 = 0, img_w, 0, img_h

            if (rx2 - rx1) > template.shape[1] + 4 and (ry2 - ry1) > template.shape[0] + 4:
                search_roi = cur_gray[ry1:ry2, rx1:rx2]
                res = cv2.matchTemplate(search_roi, template, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, max_loc = cv2.minMaxLoc(res)
                if max_val >= 0.48:
                    cx = rx1 + max_loc[0] + t_center_dx
                    cy = ry1 + max_loc[1] + t_center_dy
                    conf = float(min(0.96, max_val))

        # 2. Refine with matching-radius Hough circle near template match (or re-acquire)
        if sh is not None:
            cands = _detect_plate_candidates(cur_gray, sh, t_px, img_w, img_h)
            for cand in cands:
                if abs(cand[2] - plate_r) >= 0.25 * plate_r:
                    continue
                if cx is not None and _dist((cand[0], cand[1]), (cx, cy)) < 0.35 * plate_r:
                    cx = 0.6 * cx + 0.4 * cand[0]
                    cy = 0.6 * cy + 0.4 * cand[1]
                    conf = max(conf, 0.88)
                    break
                if cx is None:
                    cx, cy, conf = cand[0], cand[1], 0.78
                    break

        if cx is not None and 0 <= cx <= img_w and 0 <= cy <= img_h:
            bar_frames[idx] = {
                "x": round(cx / img_w, 4),
                "y": round(cy / img_h, 4),
                "radius": round(plate_r / img_w, 4),
                "basis": "observed",
                "confidence": round(conf, 2),
            }
        elif sh is not None:
            wr = wrist_pts_px[idx]
            bx = (0.72 * sh[0] + 0.28 * wr[0]) if wr is not None else sh[0]
            by = (0.72 * sh[1] + 0.28 * wr[1]) if wr is not None else sh[1]
            bar_frames[idx] = {
                "x": round(bx / img_w, 4),
                "y": round(by / img_h, 4),
                "radius": None,
                "basis": "estimated",
                "confidence": 0.4,
            }

    observed_count = sum(1 for f in bar_frames if f["basis"] == "observed")
    if observed_count >= max(5, int(0.35 * n)):
        source = "observed_plate_tracker"
    elif any(f["basis"] == "estimated" for f in bar_frames):
        source = "estimated_from_landmarks"
    else:
        source = "unavailable"

    return bar_frames, source, round(plate_r / img_w, 4)


def _circle_mask(h: int, w: int, cx: float, cy: float, r: float) -> np.ndarray:
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.circle(mask, (int(cx), int(cy)), max(4, int(r)), 255, -1)
    return mask


def analyze_squat_video(video_path: Path, job_dir: Path) -> Dict[str, Any]:
    """Run full CV pose + barbell + rep segmentation pipeline on a squat video."""
    if not video_path.exists():
        raise ValueError("Video file not found.")
    if video_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported video format '{video_path.suffix}'. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
    size_mb = video_path.stat().st_size / (1024 * 1024)
    if size_mb > MAX_FILE_SIZE_MB:
        raise ValueError(f"Video file ({size_mb:.1f} MB) exceeds {MAX_FILE_SIZE_MB:.0f} MB limit.")

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError("Could not decode video file. Please upload a standard H.264 MP4 or WebM.")

    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    img_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    img_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    if img_w == 0 or img_h == 0:
        cap.release()
        raise ValueError("Invalid video dimensions.")

    duration_sec = (total_frames / src_fps) if total_frames > 0 else 0.0
    if duration_sec > MAX_DURATION_SEC:
        cap.release()
        raise ValueError(
            f"Video duration ({duration_sec:.1f}s) exceeds {MAX_DURATION_SEC:.0f}s limit."
        )

    step = max(1, int(round(src_fps / TARGET_ANALYSIS_FPS)))
    mp_pose = mp.solutions.pose
    pose = mp_pose.Pose(
        static_image_mode=False,
        model_complexity=1,
        smooth_landmarks=True,
        min_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    frames_bgr: List[np.ndarray] = []
    frames_gray: List[np.ndarray] = []
    raw_landmarks: List[Optional[Any]] = []
    frame_indices: List[int] = []
    timestamps: List[float] = []

    raw_idx = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if raw_idx % step == 0:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = pose.process(rgb)
            frames_bgr.append(frame)
            frames_gray.append(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
            raw_landmarks.append(res.pose_landmarks)
            frame_indices.append(raw_idx)
            timestamps.append(round(raw_idx / src_fps, 3))
        raw_idx += 1

    cap.release()
    pose.close()

    if len(frames_bgr) < 8:
        raise ValueError("Video is too short (< 8 sampled frames) to analyze.")

    actual_duration = timestamps[-1] if timestamps else duration_sec
    if actual_duration > MAX_DURATION_SEC:
        raise ValueError(
            f"Video duration ({actual_duration:.1f}s) exceeds {MAX_DURATION_SEC:.0f}s limit."
        )

    detected_count = sum(1 for lm in raw_landmarks if lm is not None)
    if detected_count < max(5, int(0.25 * len(frames_bgr))):
        raise ValueError(
            "No person reliably detected in video. Ensure full body is well-lit and visible from the side."
        )

    # Determine which side faces the camera
    PL = mp_pose.PoseLandmark
    left_vis, right_vis = 0.0, 0.0
    left_ids = [PL.LEFT_SHOULDER, PL.LEFT_HIP, PL.LEFT_KNEE, PL.LEFT_ANKLE, PL.LEFT_HEEL, PL.LEFT_FOOT_INDEX]
    right_ids = [PL.RIGHT_SHOULDER, PL.RIGHT_HIP, PL.RIGHT_KNEE, PL.RIGHT_ANKLE, PL.RIGHT_HEEL, PL.RIGHT_FOOT_INDEX]

    for lm_list in raw_landmarks:
        if lm_list is None:
            continue
        lms = lm_list.landmark
        left_vis += sum(lms[i].visibility for i in left_ids)
        right_vis += sum(lms[i].visibility for i in right_ids)

    primary_side = "left" if left_vis >= right_vis else "right"

    def _side_idx(name: str) -> int:
        return getattr(PL, f"{primary_side.upper()}_{name}").value

    idx_shoulder = _side_idx("SHOULDER")
    idx_elbow = _side_idx("ELBOW")
    idx_wrist = _side_idx("WRIST")
    idx_hip = _side_idx("HIP")
    idx_knee = _side_idx("KNEE")
    idx_ankle = _side_idx("ANKLE")
    idx_heel = _side_idx("HEEL")
    idx_toe = _side_idx("FOOT_INDEX")
    idx_ear = _side_idx("EAR")
    idx_nose = PL.NOSE.value

    # Extract per-frame keypoints & check camera angle / framing
    shoulder_pts_px: List[Optional[Tuple[float, float]]] = []
    wrist_pts_px: List[Optional[Tuple[float, float]]] = []
    torso_px_list: List[float] = []
    side_ratios: List[float] = []
    facing_votes: List[float] = []
    foot_mid_xs: List[float] = []
    foot_lens: List[float] = []
    hip_ys: List[float] = []
    leg_lens: List[float] = []

    frame_records: List[Dict[str, Any]] = []

    for i, lm_list in enumerate(raw_landmarks):
        if lm_list is None:
            shoulder_pts_px.append(None)
            wrist_pts_px.append(None)
            torso_px_list.append(0.0)
            hip_ys.append(hip_ys[-1] if hip_ys else 0.5)
            frame_records.append({
                "frame": frame_indices[i],
                "t": timestamps[i],
                "detected": False,
                "landmarks": {},
                "bar": None,
                "angles": {},
            })
            continue

        lms = lm_list.landmark

        def _pt(index: int) -> Dict[str, Any]:
            p = lms[index]
            in_frame = 0.01 <= p.x <= 0.99 and 0.01 <= p.y <= 0.99
            vis = float(p.visibility)
            basis = "observed" if (vis >= 0.45 and in_frame) else "unassessable"
            return {
                "x": round(float(p.x), 4),
                "y": round(float(p.y), 4),
                "vis": round(vis, 2),
                "in_frame": in_frame,
                "basis": basis,
            }

        pts = {
            "shoulder": _pt(idx_shoulder),
            "elbow": _pt(idx_elbow),
            "wrist": _pt(idx_wrist),
            "hip": _pt(idx_hip),
            "knee": _pt(idx_knee),
            "ankle": _pt(idx_ankle),
            "heel": _pt(idx_heel),
            "toe": _pt(idx_toe),
            "ear": _pt(idx_ear),
            "nose": _pt(idx_nose),
        }

        sh, hp, kn, ak = pts["shoulder"], pts["hip"], pts["knee"], pts["ankle"]
        hl, tt = pts["heel"], pts["toe"]

        torso_norm = _dist((sh["x"], sh["y"]), (hp["x"], hp["y"]))
        torso_px = _dist((sh["x"] * img_w, sh["y"] * img_h), (hp["x"] * img_w, hp["y"] * img_h))
        torso_px_list.append(torso_px)
        shoulder_pts_px.append((sh["x"] * img_w, sh["y"] * img_h) if sh["vis"] >= 0.35 else None)
        wrist_pts_px.append((pts["wrist"]["x"] * img_w, pts["wrist"]["y"] * img_h) if pts["wrist"]["vis"] >= 0.35 else None)

        # Side-profile check via L/R shoulder & hip X spread
        l_sh, r_sh = lms[PL.LEFT_SHOULDER.value], lms[PL.RIGHT_SHOULDER.value]
        l_hp, r_hp = lms[PL.LEFT_HIP.value], lms[PL.RIGHT_HIP.value]
        if torso_norm > 0.05:
            sh_spread = abs(l_sh.x - r_sh.x) / torso_norm
            hp_spread = abs(l_hp.x - r_hp.x) / torso_norm
            side_ratios.append(0.5 * (sh_spread + hp_spread))

        if hl["basis"] == "observed" and tt["basis"] == "observed":
            facing_votes.append(tt["x"] - hl["x"])
            mid_x = 0.5 * (hl["x"] + tt["x"])
            f_len = abs(tt["x"] - hl["x"])
            if f_len > 0.02:
                foot_mid_xs.append(mid_x)
                foot_lens.append(f_len)
            pts["midfoot"] = {
                "x": round(mid_x, 4),
                "y": round(0.5 * (hl["y"] + tt["y"]), 4),
                "vis": round(min(hl["vis"], tt["vis"]), 2),
                "in_frame": True,
                "basis": "estimated",  # Midpoint derived from heel & foot-index keypoints
            }
        else:
            pts["midfoot"] = None

        leg_l = _dist((hp["x"], hp["y"]), (kn["x"], kn["y"])) + _dist((kn["x"], kn["y"]), (ak["x"], ak["y"]))
        if leg_l > 0.05:
            leg_lens.append(leg_l)
        hip_ys.append(hp["y"])

        torso_deg = _torso_angle_horizontal_deg((sh["x"], sh["y"]), (hp["x"], hp["y"]))
        thigh_deg = _thigh_angle_below_horizontal_deg((hp["x"], hp["y"]), (kn["x"], kn["y"]))
        knee_deg = _knee_angle_deg((hp["x"], hp["y"]), (kn["x"], kn["y"]), (ak["x"], ak["y"]))

        frame_records.append({
            "frame": frame_indices[i],
            "t": timestamps[i],
            "detected": True,
            "landmarks": pts,
            "bar": None,
            "angles": {
                "torso_horizontal_deg": round(torso_deg, 1),
                "thigh_below_parallel_deg": round(thigh_deg, 1),
                "knee_deg": round(knee_deg, 1),
            },
        })

    # Barbell tracking
    bar_frames, bar_source, plate_radius_norm = _track_barbell_across_frames(
        frames_gray, shoulder_pts_px, wrist_pts_px, torso_px_list, img_w, img_h
    )
    for i, b in enumerate(bar_frames):
        frame_records[i]["bar"] = b

    # Compute overall framing & side-view diagnostics
    median_side_ratio = float(np.median(side_ratios)) if side_ratios else 1.0
    if median_side_ratio <= 0.45:
        view_quality = "side_profile"
    elif median_side_ratio <= 0.68:
        view_quality = "oblique_side"
    else:
        view_quality = "non_side_view"

    facing_dir = "right" if (np.median(facing_votes) if facing_votes else 1.0) >= 0 else "left"
    ref_midfoot_x = float(np.median(foot_mid_xs)) if foot_mid_xs else None
    ref_foot_len = float(np.median(foot_lens)) if foot_lens else None
    ref_leg_len = float(np.median(leg_lens)) if leg_lens else 0.35
    feet_visible_ratio = len(foot_mid_xs) / max(1, detected_count)

    # Repetition segmentation from smoothed hip Y
    smooth_win = max(3, int(round(0.2 * TARGET_ANALYSIS_FPS)) | 1)
    hip_y_smooth = _moving_average(hip_ys, smooth_win)
    standing_hip_y = float(np.percentile(hip_y_smooth, 15))
    min_depth_excursion = max(0.06, 0.20 * ref_leg_len)
    min_rep_gap_frames = max(10, int(round(0.9 * len(frames_bgr) / max(actual_duration, 1.0))))

    # Find local maxima in hip_y_smooth (deepest squat points)
    candidate_peaks: List[int] = []
    for idx in range(2, len(hip_y_smooth) - 2):
        val = hip_y_smooth[idx]
        if (
            val >= standing_hip_y + min_depth_excursion
            and val >= hip_y_smooth[idx - 1]
            and val >= hip_y_smooth[idx - 2]
            and val >= hip_y_smooth[idx + 1]
            and val >= hip_y_smooth[idx + 2]
        ):
            if not candidate_peaks or (idx - candidate_peaks[-1]) >= min_rep_gap_frames:
                candidate_peaks.append(idx)
            elif val > hip_y_smooth[candidate_peaks[-1]]:
                candidate_peaks[-1] = idx

    # Segment each rep's start, bottom, early-ascent, and end
    keyframes_dir = job_dir / "keyframes"
    keyframes_dir.mkdir(parents=True, exist_ok=True)
    standing_idx = int(np.argmin(hip_y_smooth))
    cv2.imwrite(str(keyframes_dir / "standing.jpg"), frames_bgr[standing_idx])

    repetitions: List[Dict[str, Any]] = []
    return_thresh = standing_hip_y + 0.06 * ref_leg_len

    for rep_num, b_idx in enumerate(candidate_peaks, start=1):
        # Refine exact bottom frame within +/- 3 frames of smoothed peak
        lo = max(0, b_idx - 3)
        hi = min(len(hip_ys) - 1, b_idx + 3)
        exact_bottom = max(range(lo, hi + 1), key=lambda k: hip_ys[k])

        start_idx = exact_bottom
        while start_idx > 0 and hip_y_smooth[start_idx] > return_thresh:
            start_idx -= 1

        end_idx = exact_bottom
        while end_idx < len(hip_y_smooth) - 1 and hip_y_smooth[end_idx] > return_thresh:
            end_idx += 1

        # Dwell time near bottom (within 3% of leg length of peak)
        dwell_frames = sum(
            1 for k in range(start_idx, end_idx + 1)
            if hip_ys[k] >= hip_ys[exact_bottom] - 0.03 * ref_leg_len
        )
        fps_eff = len(frames_bgr) / max(actual_duration, 0.1)
        dwell_ms = round((dwell_frames / max(fps_eff, 1.0)) * 1000.0)

        # Early ascent frame (~300ms after bottom)
        ascent_offset = max(2, int(round(0.30 * fps_eff)))
        early_ascent_idx = min(end_idx, exact_bottom + ascent_offset)

        # Save bottom & early ascent keyframes (clean unannotated images)
        bottom_kf_name = f"rep_{rep_num}_bottom.jpg"
        ascent_kf_name = f"rep_{rep_num}_ascent.jpg"
        cv2.imwrite(str(keyframes_dir / bottom_kf_name), frames_bgr[exact_bottom])
        cv2.imwrite(str(keyframes_dir / ascent_kf_name), frames_bgr[early_ascent_idx])

        bf = frame_records[exact_bottom]
        af = frame_records[early_ascent_idx]
        lms_b = bf["landmarks"]

        hip_pt = lms_b.get("hip")
        knee_pt = lms_b.get("knee")
        toe_pt = lms_b.get("toe")
        ear_pt = lms_b.get("ear")
        nose_pt = lms_b.get("nose")
        bar_b = bf["bar"]

        # Depth metrics
        hip_knee_ok = (
            hip_pt and knee_pt and hip_pt["basis"] == "observed" and knee_pt["basis"] == "observed"
        )
        thigh_deg = bf["angles"].get("thigh_below_parallel_deg") if hip_knee_ok else None
        hip_below_knee_norm = (
            round((hip_pt["y"] - knee_pt["y"]) / max(ref_leg_len * 0.5, 0.05), 3)
            if hip_knee_ok
            else None
        )

        # Torso & hip drive metrics
        torso_bottom = bf["angles"].get("torso_horizontal_deg")
        torso_ascent = af["angles"].get("torso_horizontal_deg")
        hip_rise = (
            round((hip_pt["y"] - af["landmarks"]["hip"]["y"]) / max(ref_leg_len, 0.1), 3)
            if (hip_pt and af["landmarks"].get("hip"))
            else None
        )
        torso_delta_ascent = (
            round(torso_ascent - torso_bottom, 1)
            if (torso_ascent is not None and torso_bottom is not None)
            else None
        )

        # Bar path metrics across rep (prefer observed plate frames if present)
        rep_bars_all = [
            frame_records[k]["bar"]
            for k in range(start_idx, end_idx + 1)
            if frame_records[k]["bar"] and frame_records[k]["bar"]["x"] is not None
        ]
        rep_bars_obs = [b for b in rep_bars_all if b["basis"] == "observed"]
        rep_bars = rep_bars_obs if len(rep_bars_obs) >= 5 else rep_bars_all
        norm_denom = ref_foot_len if ref_foot_len else max(ref_leg_len * 0.28, 0.05)
        bar_horiz_drift_norm = None
        bar_midfoot_offset_norm = None
        if rep_bars:
            bxs = [b["x"] for b in rep_bars]
            bar_horiz_drift_norm = round((max(bxs) - min(bxs)) / norm_denom, 2)
            if bar_b and bar_b["x"] is not None and ref_midfoot_x is not None:
                signed = (bar_b["x"] - ref_midfoot_x) if facing_dir == "right" else (ref_midfoot_x - bar_b["x"])
                bar_midfoot_offset_norm = round(signed / norm_denom, 2)

        # Knee forward of toe at bottom
        knee_forward_norm = None
        if knee_pt and toe_pt and knee_pt["basis"] == "observed" and toe_pt["basis"] == "observed":
            signed_k = (knee_pt["x"] - toe_pt["x"]) if facing_dir == "right" else (toe_pt["x"] - knee_pt["x"])
            knee_forward_norm = round(signed_k / norm_denom, 2)

        # Head/plate occlusion check at bottom (pixel-space distance so aspect ratio is exact)
        head_occluded_by_plate = False
        if bar_b and bar_b["basis"] == "observed" and bar_b["radius"] and ear_pt:
            dist_head_px = math.hypot(
                (bar_b["x"] - ear_pt["x"]) * img_w,
                (bar_b["y"] - ear_pt["y"]) * img_h,
            )
            if dist_head_px < (bar_b["radius"] * img_w) * 1.15:
                head_occluded_by_plate = True

        head_pitch_deg = None
        if (
            not head_occluded_by_plate
            and ear_pt and nose_pt
            and ear_pt["vis"] >= 0.45 and nose_pt["vis"] >= 0.45
        ):
            dx = abs(nose_pt["x"] - ear_pt["x"])
            dy = ear_pt["y"] - nose_pt["y"]  # positive = nose higher than ear (looking up)
            head_pitch_deg = round(math.degrees(math.atan2(dy, max(dx, 1e-4))), 1)

        repetitions.append({
            "rep_number": rep_num,
            "start_frame": frame_indices[start_idx],
            "start_timestamp_sec": timestamps[start_idx],
            "bottom_frame": frame_indices[exact_bottom],
            "bottom_timestamp_sec": timestamps[exact_bottom],
            "early_ascent_frame": frame_indices[early_ascent_idx],
            "end_frame": frame_indices[end_idx],
            "end_timestamp_sec": timestamps[end_idx],
            "bottom_dwell_ms": dwell_ms,
            "bottom_keyframe": bottom_kf_name,
            "ascent_keyframe": ascent_kf_name,
            "metrics": {
                "thigh_below_parallel_deg": thigh_deg,
                "hip_below_knee_norm": hip_below_knee_norm,
                "hip_visibility": hip_pt["vis"] if hip_pt else 0.0,
                "knee_visibility": knee_pt["vis"] if knee_pt else 0.0,
                "torso_angle_bottom_deg": torso_bottom,
                "torso_angle_early_ascent_deg": torso_ascent,
                "torso_angle_change_early_ascent_deg": torso_delta_ascent,
                "early_ascent_hip_rise_norm": hip_rise,
                "knee_angle_bottom_deg": bf["angles"].get("knee_deg"),
                "knee_forward_of_toe_foot_lengths": knee_forward_norm,
                "bar_tracking_basis_at_bottom": bar_b["basis"] if bar_b else "unassessable",
                "bar_horizontal_range_foot_lengths": bar_horiz_drift_norm,
                "bar_midfoot_offset_bottom_foot_lengths": bar_midfoot_offset_norm,
                "head_occluded_by_plate": head_occluded_by_plate,
                "head_pitch_deg": head_pitch_deg,
            },
        })

    # Check if walkout/unrack or rerack appears in clip
    first_hip_x = next((f["landmarks"]["hip"]["x"] for f in frame_records[:5] if f["detected"]), None)
    rep1_start_hip_x = (
        next((f["landmarks"]["hip"]["x"] for f in frame_records if f["frame"] == repetitions[0]["start_frame"] and f["detected"]), None)
        if repetitions else None
    )
    last_hip_x = next((f["landmarks"]["hip"]["x"] for f in reversed(frame_records[-5:]) if f["detected"]), None)
    repN_end_hip_x = (
        next((f["landmarks"]["hip"]["x"] for f in frame_records if f["frame"] == repetitions[-1]["end_frame"] and f["detected"]), None)
        if repetitions else None
    )

    walkout_displacement = (
        round(abs(rep1_start_hip_x - first_hip_x), 3)
        if (first_hip_x is not None and rep1_start_hip_x is not None)
        else 0.0
    )
    rerack_displacement = (
        round(abs(last_hip_x - repN_end_hip_x), 3)
        if (last_hip_x is not None and repN_end_hip_x is not None)
        else 0.0
    )

    return {
        "video_metadata": {
            "width": img_w,
            "height": img_h,
            "source_fps": round(src_fps, 2),
            "analyzed_frames": len(frames_bgr),
            "duration_sec": round(actual_duration, 2),
        },
        "camera_and_framing": {
            "primary_side_facing_camera": primary_side,
            "facing_direction": facing_dir,
            "view_quality": view_quality,
            "median_lr_spread_ratio": round(median_side_ratio, 2),
            "feet_visible_ratio": round(feet_visible_ratio, 2),
            "ref_midfoot_x": round(ref_midfoot_x, 4) if ref_midfoot_x is not None else None,
            "bar_tracking_source": bar_source,
            "plate_radius_norm": plate_radius_norm,
            "walkout_detected": walkout_displacement > 0.08,
            "rerack_detected": rerack_displacement > 0.08,
        },
        "repetitions": repetitions,
        "frames": frame_records,
    }
