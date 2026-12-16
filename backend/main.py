"""FastAPI backend for AI Squat Analysis application."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from cv_analyzer import MAX_DURATION_SEC, MAX_FILE_SIZE_MB, SUPPORTED_EXTENSIONS, analyze_squat_video
from skill_agent import check_ai_health, evaluate_with_skill, load_skill_artifacts


ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env", override=True)
load_dotenv(Path(__file__).resolve().parent / ".env", override=True)

JOBS_DIR = Path(__file__).resolve().parent / "jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="SquatTracker API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _write_status(job_dir: Path, payload: Dict[str, Any]) -> None:
    (job_dir / "status.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _read_status(job_dir: Path) -> Dict[str, Any]:
    status_path = job_dir / "status.json"
    if not status_path.exists():
        raise HTTPException(status_code=404, detail="Job not found.")
    return json.loads(status_path.read_text(encoding="utf-8"))


async def _process_job(job_id: str, video_path: Path, job_dir: Path) -> None:
    try:
        _write_status(
            job_dir,
            {
                "job_id": job_id,
                "status": "processing",
                "stage": "pose_and_bar_tracking",
                "progress_pct": 25,
                "message": "Running pose estimation, barbell tracking, and repetition segmentation...",
            },
        )
        # Run synchronous OpenCV/MediaPipe work in a worker thread
        import asyncio

        cv_result = await asyncio.to_thread(analyze_squat_video, video_path, job_dir)
        (job_dir / "cv_result.json").write_text(json.dumps(cv_result, indent=2), encoding="utf-8")

        _write_status(
            job_dir,
            {
                "job_id": job_id,
                "status": "processing",
                "stage": "skill_assessment",
                "progress_pct": 75,
                "message": "Evaluating movement evidence against document-derived squat skill...",
            },
        )
        skill_eval = await evaluate_with_skill(cv_result, job_dir)

        full_result = {
            "job_id": job_id,
            "video_url": f"/api/jobs/{job_id}/video",
            "cv_telemetry": cv_result,
            "assessment": skill_eval["assessment"],
            "engine": skill_eval["engine"],
        }
        (job_dir / "result.json").write_text(json.dumps(full_result, indent=2), encoding="utf-8")

        _write_status(
            job_dir,
            {
                "job_id": job_id,
                "status": "completed",
                "stage": "completed",
                "progress_pct": 100,
                "message": "Analysis complete.",
            },
        )
    except Exception as exc:
        _write_status(
            job_dir,
            {
                "job_id": job_id,
                "status": "failed",
                "stage": "failed",
                "progress_pct": 100,
                "message": str(exc),
                "error": str(exc),
            },
        )


@app.get("/api/health")
def health() -> Dict[str, Any]:
    artifacts = load_skill_artifacts()
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip())
    has_openai = bool(os.getenv("OPENAI_API_KEY", "").strip())
    preferred = os.getenv("LLM_PROVIDER", "auto").strip().lower()

    if preferred == "openai":
        provider = "openai" if has_openai else "deterministic_fallback"
        llm_configured = has_openai
    elif preferred == "gemini":
        provider = "gemini" if has_gemini else "deterministic_fallback"
        llm_configured = has_gemini
    else:
        provider = "gemini" if has_gemini else ("openai" if has_openai else "deterministic_fallback")
        llm_configured = has_gemini or has_openai

    return {
        "status": "ok",
        "skill_id": artifacts["criteria_spec"].get("skill_id"),
        "skill_version": artifacts["criteria_spec"].get("version"),
        "llm_configured": llm_configured,
        "provider": provider,
        "llm_provider_setting": preferred,
        "limits": {
            "supported_formats": sorted(SUPPORTED_EXTENSIONS),
            "max_duration_sec": MAX_DURATION_SEC,
            "max_file_size_mb": MAX_FILE_SIZE_MB,
        },
    }


@app.get("/api/ai-health")
async def ai_health(probe: bool = True, refresh: bool = False) -> Dict[str, Any]:
    """Check LLM API key validity, live quota probe, and per-video token estimate without blocking uploads."""
    return await check_ai_health(probe=probe, refresh=refresh)


@app.get("/api/skill")
def get_skill() -> Dict[str, Any]:
    return load_skill_artifacts()


@app.post("/api/jobs")
async def create_job(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
) -> Dict[str, Any]:
    ext = Path(file.filename or "upload.mp4").suffix.lower() or ".mp4"
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Allowed: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
        )

    job_id = uuid.uuid4().hex[:12]
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    video_path = job_dir / f"input{ext}"

    total_bytes = 0
    max_bytes = int(MAX_FILE_SIZE_MB * 1024 * 1024)
    with video_path.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                out.close()
                shutil.rmtree(job_dir, ignore_errors=True)
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds {MAX_FILE_SIZE_MB:.0f} MB limit.",
                )
            out.write(chunk)

    _write_status(
        job_dir,
        {
            "job_id": job_id,
            "status": "processing",
            "stage": "uploaded",
            "progress_pct": 10,
            "message": "Video uploaded. Queuing movement analysis...",
        },
    )
    background_tasks.add_task(_process_job, job_id, video_path, job_dir)
    return {"job_id": job_id, "status": "processing"}


class YouTubeJobRequest(BaseModel):
    url: str


def _is_valid_youtube_url(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url.strip())
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return (
        host == "youtu.be"
        or host == "youtube.com"
        or host.endswith(".youtube.com")
    )


async def _download_youtube_video(url: str, job_dir: Path) -> Path:
    """Download a browser-playable YouTube clip within duration/size limits."""
    yt_dlp_exe = Path(sys.executable).parent / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")
    cmd_base = [str(yt_dlp_exe)] if yt_dlp_exe.exists() else [sys.executable, "-m", "yt_dlp"]

    # 1. Inspect metadata first so oversized/overlong videos fail fast
    meta_proc = await asyncio.create_subprocess_exec(
        *cmd_base,
        "--js-runtimes",
        "node",
        "--no-playlist",
        "--dump-single-json",
        "--no-download",
        url,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        meta_out, meta_err = await asyncio.wait_for(meta_proc.communicate(), timeout=30.0)
    except asyncio.TimeoutError:
        meta_proc.kill()
        raise ValueError("Timed out while fetching YouTube video metadata.")

    if meta_proc.returncode != 0:
        err_msg = meta_err.decode("utf-8", errors="ignore").strip().splitlines()
        raise ValueError(err_msg[-1] if err_msg else "Could not fetch YouTube video metadata.")

    meta = json.loads(meta_out.decode("utf-8"))
    duration = meta.get("duration")
    if duration is not None and float(duration) > MAX_DURATION_SEC:
        raise ValueError(
            f"YouTube video duration ({float(duration):.1f}s) exceeds {MAX_DURATION_SEC:.0f}s limit."
        )

    # 2. Download progressive HTTPS H.264 MP4 / WebM for native browser <video> playback
    fmt_selector = (
        "b[ext=mp4]/"
        "bv*[protocol=https][ext=mp4][vcodec^=avc1]/"
        "bv*[protocol=https][ext=mp4]/"
        "bv*[protocol=https][ext=webm]/"
        "b"
    )
    dl_proc = await asyncio.create_subprocess_exec(
        *cmd_base,
        "--js-runtimes",
        "node",
        "--no-playlist",
        "--max-filesize",
        f"{int(MAX_FILE_SIZE_MB)}M",
        "-f",
        fmt_selector,
        "-o",
        str(job_dir / "input.%(ext)s"),
        url,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, dl_err = await asyncio.wait_for(dl_proc.communicate(), timeout=90.0)
    except asyncio.TimeoutError:
        dl_proc.kill()
        raise ValueError("Timed out while downloading YouTube video.")

    if dl_proc.returncode != 0:
        err_msg = dl_err.decode("utf-8", errors="ignore").strip().splitlines()
        raise ValueError(err_msg[-1] if err_msg else "Failed to download YouTube video.")

    for ext in SUPPORTED_EXTENSIONS:
        candidate = job_dir / f"input{ext}"
        if candidate.exists():
            return candidate
    raise ValueError("Downloaded YouTube stream was not in a supported video format.")


async def _process_youtube_job(job_id: str, url: str, job_dir: Path) -> None:
    try:
        _write_status(
            job_dir,
            {
                "job_id": job_id,
                "status": "processing",
                "stage": "downloading_youtube",
                "progress_pct": 12,
                "message": "Downloading YouTube video...",
            },
        )
        video_path = await _download_youtube_video(url, job_dir)
        await _process_job(job_id, video_path, job_dir)
    except Exception as exc:
        _write_status(
            job_dir,
            {
                "job_id": job_id,
                "status": "failed",
                "stage": "failed",
                "progress_pct": 100,
                "message": str(exc),
                "error": str(exc),
            },
        )


@app.post("/api/jobs/youtube")
async def create_youtube_job(
    payload: YouTubeJobRequest,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    url = payload.url.strip()
    if not _is_valid_youtube_url(url):
        raise HTTPException(
            status_code=400,
            detail="Please enter a valid youtube.com or youtu.be URL.",
        )

    job_id = uuid.uuid4().hex[:12]
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    _write_status(
        job_dir,
        {
            "job_id": job_id,
            "status": "processing",
            "stage": "queued",
            "progress_pct": 5,
            "message": "YouTube link accepted. Preparing download...",
        },
    )
    background_tasks.add_task(_process_youtube_job, job_id, url, job_dir)
    return {"job_id": job_id, "status": "processing"}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> Dict[str, Any]:
    job_dir = JOBS_DIR / job_id
    status = _read_status(job_dir)
    if status["status"] == "completed":
        result_path = job_dir / "result.json"
        if result_path.exists():
            status["result"] = json.loads(result_path.read_text(encoding="utf-8"))
    return status


@app.post("/api/jobs/{job_id}/reassess")
async def reassess_job(job_id: str) -> Dict[str, Any]:
    """Re-run the skill agent on existing CV telemetry (useful after updating the skill file)."""
    job_dir = JOBS_DIR / job_id
    cv_path = job_dir / "cv_result.json"
    if not cv_path.exists():
        raise HTTPException(status_code=404, detail="CV telemetry not found for this job.")

    cv_result = json.loads(cv_path.read_text(encoding="utf-8"))
    skill_eval = await evaluate_with_skill(cv_result, job_dir)
    full_result = {
        "job_id": job_id,
        "video_url": f"/api/jobs/{job_id}/video",
        "cv_telemetry": cv_result,
        "assessment": skill_eval["assessment"],
        "engine": skill_eval["engine"],
    }
    (job_dir / "result.json").write_text(json.dumps(full_result, indent=2), encoding="utf-8")
    return full_result


@app.get("/api/jobs/{job_id}/video")
def get_job_video(job_id: str) -> FileResponse:
    job_dir = JOBS_DIR / job_id
    if not job_dir.exists():
        raise HTTPException(status_code=404, detail="Job not found.")
    for ext in SUPPORTED_EXTENSIONS:
        candidate = job_dir / f"input{ext}"
        if candidate.exists():
            media = "video/mp4" if ext == ".mp4" else ("video/webm" if ext == ".webm" else "application/octet-stream")
            return FileResponse(candidate, media_type=media, filename=candidate.name)
    raise HTTPException(status_code=404, detail="Video file not found.")


@app.get("/api/jobs/{job_id}/keyframes/{filename}")
def get_keyframe(job_id: str, filename: str) -> FileResponse:
    safe_name = Path(filename).name
    kf_path = JOBS_DIR / job_id / "keyframes" / safe_name
    if not kf_path.exists():
        raise HTTPException(status_code=404, detail="Keyframe not found.")
    return FileResponse(kf_path, media_type="image/jpeg")
