"""End-to-end verification script for SquatTracker CV + Skill Assessment pipeline."""

import asyncio
import json
from pathlib import Path

from cv_analyzer import analyze_squat_video
from skill_agent import evaluate_with_skill


async def run_video_test(video_path: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n=== Testing: {video_path.name} ===")
    cv_res = analyze_squat_video(video_path, out_dir)
    print("Video Metadata:", json.dumps(cv_res["video_metadata"]))
    print("Camera & Framing:", json.dumps(cv_res["camera_and_framing"], indent=2))
    print(f"Detected repetitions: {len(cv_res['repetitions'])}")
    for rep in cv_res["repetitions"]:
        print(
            f"  Rep {rep['rep_number']}: bottom={rep['bottom_timestamp_sec']}s (frame {rep['bottom_frame']}), "
            f"dwell={rep['bottom_dwell_ms']}ms, metrics={json.dumps(rep['metrics'])}"
        )

    eval_res = await evaluate_with_skill(cv_res, out_dir)
    print("Engine:", json.dumps(eval_res["engine"]))
    print("Overall Summary:", json.dumps(eval_res["assessment"]["overall_summary"], indent=2))

    # Save full test report
    (out_dir / "test_report.json").write_text(
        json.dumps({"cv": cv_res, "assessment": eval_res["assessment"], "engine": eval_res["engine"]}, indent=2),
        encoding="utf-8",
    )


async def main() -> None:
    samples_dir = Path(__file__).resolve().parent.parent / "samples"
    out_base = Path(__file__).resolve().parent / "jobs" / "verification_runs"

    for mp4 in sorted(samples_dir.glob("*.mp4")):
        try:
            await run_video_test(mp4, out_base / mp4.stem)
        except Exception as exc:
            print(f"Video {mp4.name} failed cleanly with error: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
