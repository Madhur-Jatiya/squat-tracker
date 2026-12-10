"use client";

import React, { useEffect, useState } from "react";
import { BookOpen, RefreshCw, X } from "lucide-react";

interface Props {
  open: boolean;
  onClose: () => void;
  apiBase: string;
  jobId?: string;
  onReassessed?: (newResult: unknown) => void;
}

export default function SkillInspectorModal({
  open,
  onClose,
  apiBase,
  jobId,
  onReassessed,
}: Props) {
  const [skillMd, setSkillMd] = useState<string>("");
  const [criteriaCount, setCriteriaCount] = useState<number>(0);
  const [skillMeta, setSkillMeta] = useState<{ id?: string; version?: string; source?: string }>({});
  const [loading, setLoading] = useState(false);
  const [reassessing, setReassessing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError(null);
    fetch(`${apiBase}/api/skill`)
      .then((r) => r.json())
      .then((data) => {
        setSkillMd(data.skill_markdown || "");
        setCriteriaCount(data.criteria_spec?.criteria?.length || 0);
        setSkillMeta({
          id: data.criteria_spec?.skill_id,
          version: data.criteria_spec?.version,
          source: data.criteria_spec?.source_document,
        });
      })
      .catch((e) => setError(String(e)))
      .finally(() => setLoading(false));
  }, [open, apiBase]);

  const handleReassess = async () => {
    if (!jobId) return;
    setReassessing(true);
    setError(null);
    try {
      const res = await fetch(`${apiBase}/api/jobs/${jobId}/reassess`, {
        method: "POST",
      });
      if (!res.ok) throw new Error(await res.text());
      const updated = await res.json();
      onReassessed?.(updated);
      onClose();
    } catch (e) {
      setError(String(e));
    } finally {
      setReassessing(false);
    }
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm dark:bg-black/75">
      <div className="flex max-h-[88vh] w-full max-w-4xl flex-col rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4 dark:border-slate-800">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-indigo-50 p-2 text-indigo-600 dark:bg-indigo-500/20 dark:text-indigo-300">
              <BookOpen className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-slate-900 dark:text-white">
                Document-Derived Agent Skill ({skillMeta.id || "loading..."})
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                v{skillMeta.version || "1.0"} · {criteriaCount} criteria · Loaded live from{" "}
                <code className="text-sky-700 dark:text-sky-300">skills/squat_skill.md</code> &{" "}
                <code className="text-sky-700 dark:text-sky-300">skills/squat_criteria.json</code>
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-6">
          {loading ? (
            <p className="text-sm text-slate-500 dark:text-slate-400">Loading active skill...</p>
          ) : error ? (
            <p className="text-sm text-rose-600 dark:text-rose-400">{error}</p>
          ) : (
            <pre className="whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-4 font-mono text-xs leading-relaxed text-slate-800 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200">
              {skillMd}
            </pre>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 px-6 py-4 dark:border-slate-800">
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Edit <code className="text-slate-700 dark:text-slate-200">skills/squat_skill.md</code> or{" "}
            <code className="text-slate-700 dark:text-slate-200">skills/squat_criteria.json</code> on disk, then re-evaluate without rewriting app code.
          </p>
          <div className="flex items-center gap-2">
            {jobId && (
              <button
                onClick={handleReassess}
                disabled={reassessing}
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-60 dark:bg-indigo-500 dark:hover:bg-indigo-400"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${reassessing ? "animate-spin" : ""}`} />
                {reassessing ? "Re-evaluating..." : "Re-evaluate Video with Updated Skill"}
              </button>
            )}
            <button
              onClick={onClose}
              className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
