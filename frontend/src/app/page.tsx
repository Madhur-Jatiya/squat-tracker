"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Camera,
  CheckCircle2,
  Clock,
  FileVideo,
  HelpCircle,
  Info,
  Link2,
  Moon,
  ShieldAlert,
  Sparkles,
  Sun,
  UploadCloud,
  XCircle,
} from "lucide-react";
import AnnotatedVideoPlayer from "@/components/AnnotatedVideoPlayer";
import SkillInspectorModal from "@/components/SkillInspectorModal";
import { AnalysisResult, Finding } from "@/types/squat";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
const COMMON_SAMPLE_URL = "https://youtube.com/shorts/TRvg083BrXY?si=qXAnreEaVGVgQ_LQ";

function verdictBadge(verdict: Finding["verdict"]) {
  if (verdict === "meets_standard") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300">
        <CheckCircle2 className="h-3.5 w-3.5" /> Meets Standard
      </span>
    );
  }
  if (verdict === "does_not_meet_standard") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300">
        <XCircle className="h-3.5 w-3.5" /> Does Not Meet Standard
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-700 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-300">
      <HelpCircle className="h-3.5 w-3.5" /> Cannot Assess
    </span>
  );
}

function basisBadge(basis: Finding["measurement_basis"]) {
  if (basis === "observed") {
    return (
      <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[11px] font-medium text-sky-700 dark:bg-sky-500/15 dark:text-sky-300">
        Observed
      </span>
    );
  }
  if (basis === "estimated") {
    return (
      <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-700 dark:bg-amber-500/15 dark:text-amber-300">
        Estimated
      </span>
    );
  }
  return (
    <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-700/70 dark:text-slate-300">
      Unassessable
    </span>
  );
}

export default function HomePage() {
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [health, setHealth] = useState<{
    skill_id?: string;
    skill_version?: string;
    provider?: string;
    llm_configured?: boolean;
  } | null>(null);

  const [theme, setTheme] = useState<"light" | "dark">("dark");
  const [inputMode, setInputMode] = useState<"file" | "youtube">("file");
  const [youtubeUrl, setYoutubeUrl] = useState<string>("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploadPct, setUploadPct] = useState<number>(0);
  const [phase, setPhase] = useState<"idle" | "uploading" | "processing" | "completed" | "failed">("idle");
  const [statusMessage, setStatusMessage] = useState<string>("");
  const [processPct, setProcessPct] = useState<number>(0);
  const [errorText, setErrorText] = useState<string | null>(null);

  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [activeRepIdx, setActiveRepIdx] = useState<number>(0);
  const [verdictFilter, setVerdictFilter] = useState<string>("all");
  const [seekRequest, setSeekRequest] = useState<{ time: number; nonce: number } | null>(null);
  const [skillOpen, setSkillOpen] = useState(false);

  useEffect(() => {
    const saved = window.localStorage.getItem("squattracker-theme");
    const initial = saved === "light" || saved === "dark" ? saved : "dark";
    setTheme(initial);
    document.documentElement.classList.toggle("dark", initial === "dark");
  }, []);

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    window.localStorage.setItem("squattracker-theme", next);
    document.documentElement.classList.toggle("dark", next === "dark");
  };

  useEffect(() => {
    fetch(`${API_BASE}/api/health`)
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const startUploadAndAnalyze = (file: File) => {
    setSelectedFile(file);
    setErrorText(null);
    setResult(null);
    setUploadPct(0);
    setProcessPct(0);
    setPhase("uploading");
    setStatusMessage("Uploading video...");

    const formData = new FormData();
    formData.append("file", file);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/jobs`);

    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) {
        const pct = Math.round((ev.loaded / ev.total) * 100);
        setUploadPct(pct);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        const { job_id } = JSON.parse(xhr.responseText);
        setPhase("processing");
        setProcessPct(15);
        setStatusMessage("Queued for movement analysis...");
        pollJob(job_id);
      } else {
        let msg = "Upload failed.";
        try {
          const parsed = JSON.parse(xhr.responseText);
          msg = parsed.detail || msg;
        } catch {
          msg = xhr.responseText || msg;
        }
        setPhase("failed");
        setErrorText(msg);
      }
    };

    xhr.onerror = () => {
      setPhase("failed");
      setErrorText(
        `Could not reach analysis backend at ${API_BASE}. Make sure the FastAPI server is running.`
      );
    };

    xhr.send(formData);
  };

  const startYoutubeAndAnalyze = async (urlToUse?: string) => {
    const targetUrl = (urlToUse ?? youtubeUrl).trim();
    if (!targetUrl) {
      setPhase("failed");
      setErrorText("Please paste a YouTube or YouTube Shorts link.");
      return;
    }
    setErrorText(null);
    setResult(null);
    setSelectedFile(null);
    setUploadPct(0);
    setProcessPct(8);
    setPhase("processing");
    setStatusMessage("Submitting YouTube link...");

    try {
      const res = await fetch(`${API_BASE}/api/jobs/youtube`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: targetUrl }),
      });
      const data = await res.json();
      if (!res.ok) {
        setPhase("failed");
        setErrorText(data.detail || "Could not accept YouTube URL.");
        return;
      }
      setStatusMessage("Downloading YouTube video...");
      pollJob(data.job_id);
    } catch {
      setPhase("failed");
      setErrorText(
        `Could not reach analysis backend at ${API_BASE}. Make sure the FastAPI server is running.`
      );
    }
  };

  const pollJob = (jobId: string) => {
    const timer = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/jobs/${jobId}`);
        const data = await res.json();
        setProcessPct(data.progress_pct || 30);
        setStatusMessage(data.message || "Processing...");

        if (data.status === "completed" && data.result) {
          clearInterval(timer);
          setResult(data.result);
          setActiveRepIdx(0);
          setVerdictFilter("all");
          setPhase("completed");
        } else if (data.status === "failed") {
          clearInterval(timer);
          setPhase("failed");
          setErrorText(data.error || data.message || "Video analysis failed.");
        }
      } catch (e) {
        clearInterval(timer);
        setPhase("failed");
        setErrorText(`Lost connection while polling job: ${String(e)}`);
      }
    }, 900);
  };

  const activeRepAssessment = useMemo(() => {
    if (!result?.assessment?.repetitions?.length) return null;
    return result.assessment.repetitions[activeRepIdx] || result.assessment.repetitions[0];
  }, [result, activeRepIdx]);

  const filteredFindings = useMemo(() => {
    if (!activeRepAssessment) return [];
    if (verdictFilter === "all") return activeRepAssessment.findings;
    return activeRepAssessment.findings.filter((f) => f.verdict === verdictFilter);
  }, [activeRepAssessment, verdictFilter]);

  const jumpToTimestamp = (sec: number) => {
    setSeekRequest({ time: sec, nonce: Date.now() });
  };

  const resetAll = () => {
    setSelectedFile(null);
    setResult(null);
    setPhase("idle");
    setErrorText(null);
    setUploadPct(0);
    setProcessPct(0);
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 transition-colors dark:bg-[#0b0f17] dark:text-slate-100">
      {/* Header */}
      <header className="border-b border-slate-200 bg-white/85 backdrop-blur dark:border-slate-800/80 dark:bg-slate-950/70">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-5 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-sky-500 to-indigo-600 font-bold text-white shadow-md shadow-sky-500/20 dark:from-sky-400 dark:text-slate-950">
              ST
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight text-slate-900 dark:text-white">
                SquatTracker · AI Squat Coach
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Side-view movement tracking &amp; evidence-grounded barbell squat feedback (Ref pp. 1–35)
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {health && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-100 px-3 py-1 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
                <Sparkles className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                Agent:{" "}
                <strong className="text-slate-900 dark:text-white">
                  {health.llm_configured ? `${health.provider}` : "Deterministic Skill Fallback"}
                </strong>
              </span>
            )}
            <button
              type="button"
              onClick={toggleTheme}
              title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {theme === "dark" ? (
                <>
                  <Sun className="h-3.5 w-3.5 text-amber-400" /> Light
                </>
              ) : (
                <>
                  <Moon className="h-3.5 w-3.5 text-indigo-600" /> Dark
                </>
              )}
            </button>
            <button
              onClick={() => setSkillOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-200 dark:hover:bg-indigo-500/25"
            >
              <BookOpen className="h-3.5 w-3.5" />
              Inspect Skill &amp; Rules
            </button>
            {result && (
              <button
                onClick={resetAll}
                className="rounded-lg border border-slate-200 bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-200 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              >
                Analyze Another Video
              </button>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-5 py-6">
        {/* Upload + Requirements Flow */}
        {!result && (
          <div className="mx-auto max-w-3xl space-y-6">
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900/70 dark:shadow-xl">
              <div className="mb-4 flex flex-wrap items-start justify-between gap-4">
                <div>
                  <h2 className="text-xl font-semibold text-slate-900 dark:text-white">
                    Analyze a Side-View Barbell Squat Video
                  </h2>
                  <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                    Upload a local video or paste a YouTube link. Every frame is analyzed for depth, bar path, back angle, and hip drive against the embedded squat skill.
                  </p>
                </div>
              </div>

              {/* Input Source Tabs */}
              <div className="mb-4 inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-semibold dark:border-slate-800 dark:bg-slate-950">
                <button
                  type="button"
                  disabled={phase === "uploading" || phase === "processing"}
                  onClick={() => {
                    setInputMode("file");
                    setErrorText(null);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 transition ${
                    inputMode === "file"
                      ? "bg-sky-600 text-white shadow-sm dark:bg-sky-500 dark:text-slate-950"
                      : "text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white"
                  }`}
                >
                  <UploadCloud className="h-3.5 w-3.5" /> Upload Video File
                </button>
                <button
                  type="button"
                  disabled={phase === "uploading" || phase === "processing"}
                  onClick={() => {
                    setInputMode("youtube");
                    setErrorText(null);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 transition ${
                    inputMode === "youtube"
                      ? "bg-sky-600 text-white shadow-sm dark:bg-sky-500 dark:text-slate-950"
                      : "text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white"
                  }`}
                >
                  <Link2 className="h-3.5 w-3.5" /> Paste YouTube Link
                </button>
              </div>

              {inputMode === "file" ? (
                <div
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault();
                    const f = e.dataTransfer.files?.[0];
                    if (f) startUploadAndAnalyze(f);
                  }}
                  onClick={() => phase !== "uploading" && phase !== "processing" && fileInputRef.current?.click()}
                  className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 px-6 py-12 text-center transition hover:border-sky-500 hover:bg-sky-50/40 dark:border-slate-700 dark:bg-slate-950/60 dark:hover:border-sky-500/70 dark:hover:bg-slate-900/80"
                >
                  <UploadCloud className="mb-3 h-10 w-10 text-sky-600 dark:text-sky-400" />
                  <p className="text-sm font-medium text-slate-900 dark:text-white">
                    {selectedFile ? selectedFile.name : "Click to choose a squat video or drag and drop"}
                  </p>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    Supported: MP4, MOV, WebM, MKV, AVI · Max 90 seconds · Max 100 MB
                  </p>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".mp4,.mov,.webm,.mkv,.avi,video/*"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) startUploadAndAnalyze(f);
                    }}
                  />
                </div>
              ) : (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-950/60">
                  <label className="block text-xs font-medium text-slate-700 dark:text-slate-300">
                    YouTube or YouTube Shorts URL
                  </label>
                  <div className="mt-2 flex flex-col gap-2.5 sm:flex-row">
                    <input
                      type="url"
                      value={youtubeUrl}
                      onChange={(e) => setYoutubeUrl(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && phase !== "processing") {
                          startYoutubeAndAnalyze();
                        }
                      }}
                      placeholder="https://youtube.com/shorts/..."
                      disabled={phase === "uploading" || phase === "processing"}
                      className="flex-1 rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 focus:border-sky-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-white dark:placeholder-slate-500 dark:focus:border-sky-400"
                    />
                    <button
                      type="button"
                      disabled={phase === "uploading" || phase === "processing"}
                      onClick={() => startYoutubeAndAnalyze()}
                      className="rounded-lg bg-sky-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-60 dark:bg-sky-500 dark:text-slate-950 dark:hover:bg-sky-400"
                    >
                      Analyze Link
                    </button>
                  </div>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
                    <span>Supports youtube.com &amp; youtu.be · Max 90 seconds · Max 100 MB</span>
                    <button
                      type="button"
                      disabled={phase === "uploading" || phase === "processing"}
                      onClick={() => {
                        setYoutubeUrl(COMMON_SAMPLE_URL);
                        startYoutubeAndAnalyze(COMMON_SAMPLE_URL);
                      }}
                      className="font-medium text-sky-600 hover:text-sky-500 hover:underline dark:text-sky-400 dark:hover:text-sky-300"
                    >
                      Try Assignment Common Sample →
                    </button>
                  </div>
                </div>
              )}

              {/* Upload / Processing Progress */}
              {(phase === "uploading" || phase === "processing") && (
                <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/80">
                  <div className="flex items-center justify-between text-xs font-medium text-slate-700 dark:text-slate-300">
                    <span>{statusMessage}</span>
                    <span>{phase === "uploading" ? `${uploadPct}%` : `${processPct}%`}</span>
                  </div>
                  <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-sky-500 to-indigo-500 transition-all duration-300 dark:from-sky-400"
                      style={{ width: `${phase === "uploading" ? uploadPct : processPct}%` }}
                    />
                  </div>
                  <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">
                    Step: {phase === "uploading" ? "1/3 Uploading video" : processPct < 20 ? "1/3 Downloading YouTube video" : processPct < 70 ? "2/3 Pose, barbell & rep tracking" : "3/3 Evaluating against document skill"}
                  </p>
                </div>
              )}

              {/* Failure banner */}
              {phase === "failed" && errorText && (
                <div className="mt-5 flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/10 dark:text-rose-200">
                  <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600 dark:text-rose-400" />
                  <div>
                    <p className="font-semibold">Unable to process video</p>
                    <p className="mt-0.5 text-xs text-rose-700 dark:text-rose-200/90">{errorText}</p>
                  </div>
                </div>
              )}
            </div>

            {/* Recording Guidelines */}
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/60 dark:shadow-none">
                <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white">
                  <Camera className="h-4 w-4 text-sky-600 dark:text-sky-400" /> 90° Side Profile
                </div>
                <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                  Place camera directly to your side at roughly hip height. Front/angled videos cannot verify squat depth or back angle reliably.
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/60 dark:shadow-none">
                <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white">
                  <FileVideo className="h-4 w-4 text-emerald-600 dark:text-emerald-400" /> Full Body &amp; Shoes
                </div>
                <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                  Keep shoes, knees, hips, barbell plates, and head inside the frame across all repetitions. Supports multi-rep sets.
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/60 dark:shadow-none">
                <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white">
                  <ShieldAlert className="h-4 w-4 text-amber-600 dark:text-amber-400" /> Honest Limits
                </div>
                <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                  Stance width, 30° toe-out, and knees-out alignment cannot be seen in 2D side view and will be marked &ldquo;Cannot Assess&rdquo; instead of guessed.
                </p>
              </div>
            </div>
          </div>
        )}

        {/* Results Dashboard */}
        {result && (
          <div className="grid gap-6 lg:grid-cols-12">
            {/* Left: Video + Overlays + Framing Integrity */}
            <div className="space-y-4 lg:col-span-7">
              <AnnotatedVideoPlayer
                result={result}
                apiBase={API_BASE}
                seekRequest={seekRequest}
              />

              {/* Framing & Tracking Integrity */}
              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/70 dark:shadow-none">
                <h3 className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  <Info className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" /> Measurement Integrity &amp; Telemetry
                </h3>
                <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                  <div className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-950/70">
                    <div className="text-slate-500 dark:text-slate-400">Camera Angle</div>
                    <div className="mt-0.5 font-semibold text-slate-900 dark:text-white">
                      {result.cv_telemetry.camera_and_framing.view_quality.replace(/_/g, " ")}
                    </div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-950/70">
                    <div className="text-slate-500 dark:text-slate-400">Barbell Tracking</div>
                    <div className="mt-0.5 font-semibold text-slate-900 dark:text-white">
                      {result.cv_telemetry.camera_and_framing.bar_tracking_source === "observed_plate_tracker"
                        ? "Observed Plate"
                        : result.cv_telemetry.camera_and_framing.bar_tracking_source === "estimated_from_landmarks"
                        ? "Estimated (Landmarks)"
                        : "Unavailable"}
                    </div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-950/70">
                    <div className="text-slate-500 dark:text-slate-400">Feet Visible</div>
                    <div className="mt-0.5 font-semibold text-slate-900 dark:text-white">
                      {Math.round(result.cv_telemetry.camera_and_framing.feet_visible_ratio * 100)}%
                    </div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-950/70">
                    <div className="text-slate-500 dark:text-slate-400">Skill Engine</div>
                    <div className="mt-0.5 font-semibold text-slate-900 dark:text-white">
                      {result.engine.mode === "llm_skill_agent"
                        ? `${result.engine.provider} (${result.engine.model})`
                        : "Deterministic Fallback"}
                    </div>
                  </div>
                </div>

                {/* Keyframe strip */}
                {result.cv_telemetry.repetitions.length > 0 && (
                  <div className="mt-4">
                    <div className="mb-2 text-xs font-medium text-slate-500 dark:text-slate-400">
                      Captured Bottom Keyframes (click to jump)
                    </div>
                    <div className="flex gap-3 overflow-x-auto pb-1">
                      {result.cv_telemetry.repetitions.map((rep, idx) => (
                        <button
                          key={rep.rep_number}
                          onClick={() => {
                            setActiveRepIdx(idx);
                            jumpToTimestamp(rep.bottom_timestamp_sec);
                          }}
                          className={`group shrink-0 overflow-hidden rounded-xl border text-left transition ${
                            activeRepIdx === idx
                              ? "border-sky-500 ring-1 ring-sky-500 dark:border-sky-400 dark:ring-sky-400"
                              : "border-slate-200 hover:border-slate-400 dark:border-slate-800 dark:hover:border-slate-600"
                          }`}
                        >
                          <img
                            src={`${API_BASE}/api/jobs/${result.job_id}/keyframes/${rep.bottom_keyframe}`}
                            alt={`Rep ${rep.rep_number} bottom`}
                            className="h-24 w-36 object-cover"
                          />
                          <div className="bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-800 dark:bg-slate-950 dark:text-slate-200">
                            Rep {rep.rep_number} · {rep.bottom_timestamp_sec.toFixed(2)}s
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Right: Overall Summary + Per-Rep Findings */}
            <div className="space-y-4 lg:col-span-5">
              {/* Overall Summary */}
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 dark:shadow-xl">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className="text-xs font-semibold uppercase tracking-wider text-sky-600 dark:text-sky-400">
                      Overall Assessment
                    </span>
                    <h2 className="mt-1 text-lg font-bold text-slate-900 dark:text-white">
                      {result.assessment.overall_summary.headline}
                    </h2>
                  </div>
                  <span className="rounded-xl bg-slate-100 px-3 py-1 text-xs font-bold text-slate-800 dark:bg-slate-800 dark:text-white">
                    {result.assessment.overall_summary.rep_count} Reps
                  </span>
                </div>

                <p className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                  {result.assessment.overall_summary.summary_text}
                </p>

                {result.assessment.overall_summary.top_priorities?.length > 0 && (
                  <div className="mt-4 rounded-xl border border-indigo-200 bg-indigo-50 p-3 dark:border-indigo-500/25 dark:bg-indigo-500/10">
                    <div className="text-xs font-semibold text-indigo-700 dark:text-indigo-300">
                      Actionable Priorities
                    </div>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-slate-700 dark:text-slate-200">
                      {result.assessment.overall_summary.top_priorities.map((p, i) => (
                        <li key={i}>{p}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {result.assessment.overall_summary.uncertainty_and_limitations?.length > 0 && (
                  <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 dark:border-amber-500/25 dark:bg-amber-500/10">
                    <div className="text-xs font-semibold text-amber-800 dark:text-amber-300">
                      System Uncertainty &amp; Mode Disclosure
                    </div>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-amber-900/80 dark:text-amber-100/90">
                      {result.assessment.overall_summary.uncertainty_and_limitations.map((u, i) => (
                        <li key={i}>{u}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              {/* Rep selector & verdict filter */}
              {result.assessment.repetitions.length > 0 && (
                <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/80 dark:shadow-none">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap gap-1.5">
                      {result.assessment.repetitions.map((r, idx) => (
                        <button
                          key={r.rep_number}
                          onClick={() => {
                            setActiveRepIdx(idx);
                            jumpToTimestamp(r.bottom_timestamp_sec);
                          }}
                          className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                            activeRepIdx === idx
                              ? "bg-sky-600 text-white dark:bg-sky-500 dark:text-slate-950"
                              : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                          }`}
                        >
                          Rep {r.rep_number}
                        </button>
                      ))}
                    </div>

                    <select
                      value={verdictFilter}
                      onChange={(e) => setVerdictFilter(e.target.value)}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                    >
                      <option value="all">All Criteria ({activeRepAssessment?.findings.length || 0})</option>
                      <option value="does_not_meet_standard">Needs Work</option>
                      <option value="meets_standard">Meets Standard</option>
                      <option value="cannot_assess">Cannot Assess</option>
                    </select>
                  </div>

                  {/* Findings list */}
                  <div className="mt-4 max-h-[580px] space-y-3 overflow-y-auto pr-1">
                    {filteredFindings.map((f) => (
                      <div
                        key={f.criterion_id}
                        className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 dark:border-slate-800 dark:bg-slate-950/75"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div>
                            <h4 className="text-sm font-semibold text-slate-900 dark:text-white">
                              {f.criterion_name}
                            </h4>
                            <div className="mt-1 flex flex-wrap items-center gap-1.5">
                              <span className="rounded bg-slate-200/80 px-1.5 py-0.5 text-[11px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                                {f.source_citation}
                              </span>
                              {basisBadge(f.measurement_basis)}
                              <button
                                onClick={() => jumpToTimestamp(f.timestamp_sec)}
                                className="inline-flex items-center gap-1 rounded bg-indigo-100 px-1.5 py-0.5 text-[11px] font-mono text-indigo-700 hover:bg-indigo-200 dark:bg-indigo-500/15 dark:text-indigo-300 dark:hover:bg-indigo-500/30"
                              >
                                <Clock className="h-3 w-3" /> {f.timestamp_sec.toFixed(2)}s (f{f.frame})
                              </button>
                            </div>
                          </div>
                          {verdictBadge(f.verdict)}
                        </div>

                        <div className="mt-2.5 rounded-lg bg-slate-100 px-2.5 py-1.5 font-mono text-[11px] text-sky-700 dark:bg-slate-900 dark:text-sky-300">
                          {f.observed_measurement}
                        </div>

                        <p className="mt-2 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                          {f.explanation}
                        </p>

                        <p className="mt-2 text-xs leading-relaxed text-emerald-700 dark:text-emerald-300/95">
                          <strong>Next step:</strong> {f.actionable_feedback}
                        </p>

                        {f.uncertainty_note && (
                          <p className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                            <em>Uncertainty:</em> {f.uncertainty_note}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Inherent side-view limitations */}
              {result.assessment.side_view_limitations?.length > 0 && (
                <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/60 dark:shadow-none">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Why Some Criteria Are Marked &ldquo;Cannot Assess&rdquo;
                  </h3>
                  <div className="mt-2 space-y-2">
                    {result.assessment.side_view_limitations.map((lim) => (
                      <div key={lim.criterion_id} className="text-xs text-slate-600 dark:text-slate-300">
                        <span className="font-semibold text-slate-900 dark:text-white">{lim.criterion_name}</span>{" "}
                        <span className="text-slate-400 dark:text-slate-500">({lim.source_citation})</span>:{" "}
                        {lim.reason}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </main>

      <SkillInspectorModal
        open={skillOpen}
        onClose={() => setSkillOpen(false)}
        apiBase={API_BASE}
        jobId={result?.job_id}
        onReassessed={(updated) => {
          setResult(updated as AnalysisResult);
        }}
      />
    </div>
  );
}
