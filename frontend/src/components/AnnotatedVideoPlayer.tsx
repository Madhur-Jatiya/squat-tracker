"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Eye,
  Pause,
  Play,
  RotateCcw,
} from "lucide-react";
import { AnalysisResult, FrameRecord } from "@/types/squat";

interface Props {
  result: AnalysisResult;
  apiBase: string;
  seekRequest: { time: number; nonce: number } | null;
}

export default function AnnotatedVideoPlayer({
  result,
  apiBase,
  seekRequest,
}: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [currentTime, setCurrentTime] = useState(0);
  const [showSkeleton, setShowSkeleton] = useState(true);
  const [showBarPath, setShowBarPath] = useState(true);
  const [showMidfootLine, setShowMidfootLine] = useState(true);
  const [showDepthGuide, setShowDepthGuide] = useState(true);

  const frames = result.cv_telemetry.frames;
  const reps = result.cv_telemetry.repetitions;
  const framing = result.cv_telemetry.camera_and_framing;

  const nearestFrame = useCallback(
    (t: number): FrameRecord | null => {
      if (!frames.length) return null;
      let lo = 0;
      let hi = frames.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (frames[mid].t < t) lo = mid + 1;
        else hi = mid;
      }
      if (
        lo > 0 &&
        Math.abs(frames[lo - 1].t - t) < Math.abs(frames[lo].t - t)
      ) {
        return frames[lo - 1];
      }
      return frames[lo];
    },
    [frames]
  );

  const activeFrame = useMemo(
    () => nearestFrame(currentTime),
    [nearestFrame, currentTime]
  );

  const activeRep = useMemo(() => {
    if (!activeFrame) return null;
    return (
      reps.find(
        (r) =>
          activeFrame.frame >= r.start_frame && activeFrame.frame <= r.end_frame
      ) || null
    );
  }, [activeFrame, reps]);

  const drawOverlay = useCallback(
    (t: number) => {
      const canvas = canvasRef.current;
      const video = videoRef.current;
      if (!canvas || !video) return;

      const rect = video.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) return;
      if (
        canvas.width !== Math.round(rect.width) ||
        canvas.height !== Math.round(rect.height)
      ) {
        canvas.width = Math.round(rect.width);
        canvas.height = Math.round(rect.height);
      }

      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      // Compute rendered video box inside element (object-contain)
      const vw = video.videoWidth || result.cv_telemetry.video_metadata.width;
      const vh = video.videoHeight || result.cv_telemetry.video_metadata.height;
      const scale = Math.min(canvas.width / vw, canvas.height / vh);
      const renderW = vw * scale;
      const renderH = vh * scale;
      const offX = (canvas.width - renderW) / 2;
      const offY = (canvas.height - renderH) / 2;

      const px = (nx: number) => offX + nx * renderW;
      const py = (ny: number) => offY + ny * renderH;

      const fr = nearestFrame(t);
      if (!fr) return;

      // 1. Midfoot vertical plumb line
      if (showMidfootLine && framing.ref_midfoot_x !== null) {
        const mx = px(framing.ref_midfoot_x);
        ctx.save();
        ctx.setLineDash([6, 6]);
        ctx.strokeStyle = "rgba(250, 204, 21, 0.7)";
        ctx.lineWidth = 1.75;
        ctx.beginPath();
        ctx.moveTo(mx, offY + renderH * 0.08);
        ctx.lineTo(mx, offY + renderH * 0.96);
        ctx.stroke();

        ctx.setLineDash([]);
        ctx.fillStyle = "rgba(250, 204, 21, 0.95)";
        ctx.font = "600 11px Inter, sans-serif";
        ctx.fillText("MIDFOOT LINE (EST.)", mx + 6, offY + renderH * 0.94);
        ctx.restore();
      }

      // 2. Bar path trace (for current rep or up to current time)
      if (showBarPath) {
        const currentRep = reps.find(
          (r) => fr.frame >= r.start_frame && fr.frame <= r.end_frame
        );
        const pathFrames = currentRep
          ? frames.filter(
              (f) =>
                f.frame >= currentRep.start_frame && f.frame <= fr.frame
            )
          : frames.filter((f) => f.t <= t && f.t >= Math.max(0, t - 4));

        for (let i = 1; i < pathFrames.length; i++) {
          const prev = pathFrames[i - 1].bar;
          const curr = pathFrames[i].bar;
          if (!prev || !curr || prev.x === null || curr.x === null || prev.y === null || curr.y === null) {
            continue;
          }
          const isAscent =
            currentRep && pathFrames[i].frame > currentRep.bottom_frame;
          ctx.save();
          if (curr.basis === "estimated") {
            ctx.setLineDash([4, 4]);
          }
          ctx.strokeStyle = isAscent
            ? "rgba(52, 211, 153, 0.95)"
            : "rgba(56, 189, 248, 0.95)";
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.moveTo(px(prev.x), py(prev.y));
          ctx.lineTo(px(curr.x), py(curr.y));
          ctx.stroke();
          ctx.restore();
        }

        if (fr.bar && fr.bar.x !== null && fr.bar.y !== null) {
          const bx = px(fr.bar.x);
          const by = py(fr.bar.y);
          ctx.save();
          if (fr.bar.basis === "estimated") {
            ctx.setLineDash([4, 3]);
            ctx.strokeStyle = "#f59e0b";
          } else {
            ctx.strokeStyle = "#38bdf8";
          }
          ctx.lineWidth = 2.5;
          const rPx = fr.bar.radius ? fr.bar.radius * renderW : 14;
          ctx.beginPath();
          ctx.arc(bx, by, rPx, 0, Math.PI * 2);
          ctx.stroke();

          ctx.fillStyle = fr.bar.basis === "estimated" ? "#f59e0b" : "#38bdf8";
          ctx.beginPath();
          ctx.arc(bx, by, 4, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }
      }

      // 3. Skeleton & landmarks (solid = observed, dashed/hollow = estimated/low-conf)
      if (showSkeleton && fr.detected) {
        const lms = fr.landmarks;
        const segments: Array<[string, string, string]> = [
          ["shoulder", "hip", "#a78bfa"],
          ["hip", "knee", "#f472b6"],
          ["knee", "ankle", "#60a5fa"],
          ["ankle", "heel", "#94a3b8"],
          ["heel", "toe", "#94a3b8"],
          ["shoulder", "elbow", "#cbd5e1"],
          ["elbow", "wrist", "#cbd5e1"],
        ];

        for (const [aName, bName, color] of segments) {
          const a = lms[aName];
          const b = lms[bName];
          if (!a || !b || a.vis < 0.25 || b.vis < 0.25) continue;
          ctx.save();
          if (a.basis !== "observed" || b.basis !== "observed") {
            ctx.setLineDash([5, 4]);
          }
          ctx.strokeStyle = color;
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.moveTo(px(a.x), py(a.y));
          ctx.lineTo(px(b.x), py(b.y));
          ctx.stroke();
          ctx.restore();
        }

        // Depth horizontal reference at knee level
        if (showDepthGuide && lms.knee && lms.hip && lms.knee.vis >= 0.35) {
          const ky = py(lms.knee.y);
          const kx = px(lms.knee.x);
          const hx = px(lms.hip.x);
          const hy = py(lms.hip.y);
          const below = hy > ky;
          ctx.save();
          ctx.setLineDash([5, 5]);
          ctx.strokeStyle = below ? "#22c55e" : "#f97316";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(Math.min(kx, hx) - 35, ky);
          ctx.lineTo(Math.max(kx, hx) + 35, ky);
          ctx.stroke();
          ctx.restore();
        }

        // Keypoint dots
        for (const key of [
          "shoulder",
          "hip",
          "knee",
          "ankle",
          "heel",
          "toe",
          "midfoot",
          "ear",
        ]) {
          const pt = lms[key];
          if (!pt || pt.vis < 0.25) continue;
          const cx = px(pt.x);
          const cy = py(pt.y);
          ctx.save();
          if (pt.basis === "observed") {
            ctx.fillStyle = key === "hip" || key === "knee" ? "#f43f5e" : "#38bdf8";
            ctx.strokeStyle = "#0f172a";
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.arc(cx, cy, 5, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();
          } else {
            ctx.setLineDash([3, 2]);
            ctx.strokeStyle = "#f59e0b";
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.arc(cx, cy, 5.5, 0, Math.PI * 2);
            ctx.stroke();
          }
          ctx.restore();
        }
      }
    },
    [
      frames,
      framing.ref_midfoot_x,
      nearestFrame,
      reps,
      result.cv_telemetry.video_metadata.height,
      result.cv_telemetry.video_metadata.width,
      showBarPath,
      showDepthGuide,
      showMidfootLine,
      showSkeleton,
    ]
  );

  // Sync canvas loop while playing or when layers/seek change
  useEffect(() => {
    let rafId = 0;
    const tick = () => {
      const v = videoRef.current;
      if (v) {
        setCurrentTime(v.currentTime);
        drawOverlay(v.currentTime);
      }
      if (isPlaying) {
        rafId = requestAnimationFrame(tick);
      }
    };
    if (isPlaying) {
      rafId = requestAnimationFrame(tick);
    } else {
      drawOverlay(currentTime);
    }
    return () => cancelAnimationFrame(rafId);
  }, [isPlaying, drawOverlay, currentTime]);

  useEffect(() => {
    if (!seekRequest || !videoRef.current) return;
    videoRef.current.pause();
    setIsPlaying(false);
    videoRef.current.currentTime = seekRequest.time;
    setCurrentTime(seekRequest.time);
    drawOverlay(seekRequest.time);
  }, [seekRequest, drawOverlay]);

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      v.playbackRate = playbackRate;
      v.play();
      setIsPlaying(true);
    } else {
      v.pause();
      setIsPlaying(false);
    }
  };

  const stepFrame = (dir: -1 | 1) => {
    const v = videoRef.current;
    if (!v) return;
    v.pause();
    setIsPlaying(false);
    const fps = result.cv_telemetry.video_metadata.source_fps || 30;
    const nextT = Math.max(0, Math.min(v.duration || 999, v.currentTime + dir / fps));
    v.currentTime = nextT;
    setCurrentTime(nextT);
    drawOverlay(nextT);
  };

  const jumpToTime = (sec: number) => {
    const v = videoRef.current;
    if (!v) return;
    v.pause();
    setIsPlaying(false);
    v.currentTime = sec;
    setCurrentTime(sec);
    drawOverlay(sec);
  };

  const setSpeed = (rate: number) => {
    setPlaybackRate(rate);
    if (videoRef.current) videoRef.current.playbackRate = rate;
  };

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 dark:shadow-xl">
      <div className="relative overflow-hidden rounded-xl bg-black">
        <video
          ref={videoRef}
          src={`${apiBase}${result.video_url}`}
          className="max-h-[520px] w-full object-contain"
          playsInline
          onEnded={() => setIsPlaying(false)}
          onLoadedMetadata={() => {
            if (videoRef.current) drawOverlay(videoRef.current.currentTime);
          }}
          onTimeUpdate={() => {
            if (videoRef.current && !isPlaying) {
              setCurrentTime(videoRef.current.currentTime);
              drawOverlay(videoRef.current.currentTime);
            }
          }}
        />
        <canvas
          ref={canvasRef}
          className="pointer-events-none absolute inset-0 h-full w-full"
        />

        {/* Live telemetry HUD */}
        {activeFrame && (
          <div className="pointer-events-none absolute left-3 top-3 flex flex-wrap gap-2 text-xs">
            <span className="rounded-md bg-slate-950/85 px-2.5 py-1 font-mono text-slate-200 backdrop-blur">
              t={activeFrame.t.toFixed(2)}s · f={activeFrame.frame}
            </span>
            {activeRep && (
              <span className="rounded-md bg-indigo-600/90 px-2.5 py-1 font-semibold text-white">
                Rep {activeRep.rep_number}
              </span>
            )}
            {activeFrame.angles.torso_horizontal_deg !== undefined && (
              <span className="rounded-md bg-slate-950/85 px-2.5 py-1 text-violet-300 backdrop-blur">
                Back angle: {activeFrame.angles.torso_horizontal_deg}°
              </span>
            )}
            {activeFrame.angles.thigh_below_parallel_deg !== undefined && (
              <span
                className={`rounded-md bg-slate-950/85 px-2.5 py-1 backdrop-blur ${
                  activeFrame.angles.thigh_below_parallel_deg > 0
                    ? "text-emerald-400"
                    : "text-amber-300"
                }`}
              >
                Thigh vs horiz:{" "}
                {activeFrame.angles.thigh_below_parallel_deg > 0 ? "+" : ""}
                {activeFrame.angles.thigh_below_parallel_deg}°
              </span>
            )}
          </div>
        )}
      </div>

      {/* Scrub bar */}
      <div className="mt-3">
        <input
          type="range"
          min={0}
          max={result.cv_telemetry.video_metadata.duration_sec || 10}
          step={0.02}
          value={currentTime}
          onChange={(e) => jumpToTime(parseFloat(e.target.value))}
          className="w-full accent-sky-500 dark:accent-sky-400"
        />
      </div>

      {/* Transport + speed + rep bottom shortcuts */}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            onClick={togglePlay}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
          >
            {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
            {isPlaying ? "Pause" : "Play"}
          </button>
          <button
            onClick={() => stepFrame(-1)}
            title="Previous frame"
            className="rounded-lg border border-slate-200 bg-slate-100 p-1.5 text-slate-700 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <button
            onClick={() => stepFrame(1)}
            title="Next frame"
            className="rounded-lg border border-slate-200 bg-slate-100 p-1.5 text-slate-700 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
          <button
            onClick={() => jumpToTime(0)}
            title="Restart"
            className="rounded-lg border border-slate-200 bg-slate-100 p-1.5 text-slate-700 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            <RotateCcw className="h-4 w-4" />
          </button>

          <div className="ml-1 flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs dark:border-slate-700 dark:bg-slate-800">
            {[0.25, 0.5, 1].map((rate) => (
              <button
                key={rate}
                onClick={() => setSpeed(rate)}
                className={`rounded-md px-2 py-1 font-medium ${
                  playbackRate === rate
                    ? "bg-sky-600 text-white dark:bg-sky-500 dark:text-slate-950"
                    : "text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white"
                }`}
              >
                {rate}x
              </button>
            ))}
          </div>
        </div>

        {/* Rep bottom jump buttons */}
        <div className="flex flex-wrap items-center gap-1.5">
          {reps.map((r) => (
            <button
              key={r.rep_number}
              onClick={() => jumpToTime(r.bottom_timestamp_sec)}
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-200 dark:hover:bg-indigo-500/30"
            >
              Rep {r.rep_number} Bottom ({r.bottom_timestamp_sec.toFixed(2)}s)
            </button>
          ))}
        </div>
      </div>

      {/* Overlay toggles & observed vs estimated legend */}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-3 text-xs dark:border-slate-800">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1 text-slate-500 dark:text-slate-400">
            <Eye className="h-3.5 w-3.5" /> Overlays:
          </span>
          {[
            { label: "Skeleton", val: showSkeleton, set: setShowSkeleton },
            { label: "Bar Path", val: showBarPath, set: setShowBarPath },
            { label: "Midfoot Line", val: showMidfootLine, set: setShowMidfootLine },
            { label: "Depth Line", val: showDepthGuide, set: setShowDepthGuide },
          ].map((t) => (
            <label key={t.label} className="inline-flex cursor-pointer items-center gap-1.5 text-slate-700 dark:text-slate-300">
              <input
                type="checkbox"
                checked={t.val}
                onChange={(e) => t.set(e.target.checked)}
                className="accent-sky-500 dark:accent-sky-400"
              />
              {t.label}
            </label>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-4 text-slate-600 dark:text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-sky-500 dark:bg-sky-400" />
            Solid = Observed
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-full border-2 border-dashed border-amber-500 dark:border-amber-400" />
            Dashed = Estimated / Uncertain
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4 bg-emerald-500 dark:bg-emerald-400" />
            Ascent Path
          </span>
        </div>
      </div>
    </div>
  );
}
