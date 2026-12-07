"use client";

import { useState } from "react";
import { errorMessage } from "@/lib/stream";

type Step = {
  id: string;
  parent: string | null;
  kind: string;
  label: string;
  name: string;
  status: string;
  ms: number | null;
  input: unknown;
  output: unknown;
  error: unknown;
  summary?: string;
  tokens?: number | null;
};
type Trace = {
  run_id: string;
  status: string;
  resumes_run_id: string | null;
  seconds: number | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  counts: Record<string, number>;
  steps: Step[];
};

const NOUNS: Record<string, [string, string]> = {
  llm: ["model call", "model calls"],
  tool: ["tool call", "tool calls"],
  mcp: ["MCP call", "MCP calls"],
  subagent: ["subagent", "subagents"],
  skill: ["skill", "skills"],
  memory: ["memory lookup", "memory steps"],
  permission: ["permission decision", "permission decisions"],
  check: ["answer check", "answer checks"],
  router: ["tool routing step", "tool routing steps"],
  error: ["error", "errors"],
};
const ORDER = ["router", "llm", "tool", "mcp", "subagent", "skill", "memory", "permission", "check", "error"];

function plain(v: unknown): string {
  if (v == null) return "";
  if (typeof v === "string") return v;
  try {
    return JSON.stringify(v, null, 2);
  } catch {
    return String(v);
  }
}

const clip = (s: string, n = 1800) => (s.length > n ? `${s.slice(0, n)}\n…` : s);

function StatusNote({ s }: { s: Step }) {
  if (s.status === "ok" || s.status === "narrowed" || s.status === "all_tools") return null;
  const tone = ["denied", "error", "rejected", "still_wrong"].includes(s.status) ? "text-fox" : "text-ink-muted";
  const words: Record<string, string> = {
    pending: "waited for your approval",
    approved: "you approved",
    rejected: "you said no",
    denied: "blocked by policy",
    corrected: "caught a backwards claim and rewrote it",
    still_wrong: "rewrite still contradicted the simulator",
    error: "failed",
  };
  return <span className={tone}> ({words[s.status] ?? s.status})</span>;
}

// "How I got this answer": the stored trace of one run, so you can see every step the agent took.
export function TracePanel({ runId }: { runId: string }) {
  const [open, setOpen] = useState(false);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function load(retry = true) {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/foxhood/runs/${encodeURIComponent(runId)}/trace`);
      if (res.status === 404 && retry) {
        // The trace is saved just after the answer finishes; give it a moment.
        await new Promise((r) => setTimeout(r, 1500));
        return load(false);
      }
      if (!res.ok) return setError(await errorMessage(res));
      setTrace((await res.json()) as Trace);
    } catch {
      setError("Couldn't load the trace. Check your connection and try again.");
    } finally {
      setLoading(false);
    }
  }

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next && !trace && !loading) void load();
  }

  const ids = new Set(trace?.steps.map((s) => s.id));
  const summary = trace
    ? ORDER.filter((k) => trace.counts[k])
        .map((k) => `${trace.counts[k]} ${NOUNS[k]?.[trace.counts[k] === 1 ? 0 : 1] ?? k}`)
        .join(", ")
    : "";

  return (
    <div className="mt-3 text-[13px]">
      <button type="button" onClick={toggle} aria-expanded={open}
        className="cursor-pointer font-medium text-ink-muted underline-offset-4 hover:text-fox hover:underline">
        {open ? "Hide how I got this answer" : "How I got this answer"}
      </button>
      {open && (
        <div className="mt-3 rounded-lg border border-rule bg-paper-raised p-4">
          {loading && <p className="text-ink-muted" role="status">Loading the trace…</p>}
          {error && <p className="text-fox" role="alert">{error}</p>}
          {trace && (
            <>
              <p className="text-ink">
                {summary || "No steps recorded"}.
              </p>
              <p className="mt-1 text-ink-muted">
                {trace.seconds != null && `${trace.seconds} seconds, `}
                {(trace.tokens_in + trace.tokens_out).toLocaleString()} tokens, ${trace.cost_usd.toFixed(4)}
                {trace.resumes_run_id && ". Continues the run that asked for your approval"}.
              </p>
              <ol className="mt-4 space-y-2">
                {trace.steps.map((s, i) => {
                  const nested = s.parent != null && ids.has(s.parent);   // e.g. the news subagent's own calls
                  const detailIn = plain(s.input);
                  const detailOut = plain(s.error ?? s.output);
                  return (
                    <li key={s.id} className={`grid grid-cols-[2rem_1fr] gap-x-2 ${nested ? "ml-6" : ""}`}>
                      <span className="pt-px text-right tabular-nums text-ink-muted">{i + 1}.</span>
                      <div className="min-w-0">
                        <p>
                          <span className="font-medium text-ink">{s.label}</span>
                          {s.kind !== "llm" && <span className="font-mono text-[12px]"> {s.name}</span>}
                          {s.summary && <span>: {s.summary}</span>}
                          <StatusNote s={s} />
                          <span className="text-ink-muted">
                            {s.ms != null && s.ms > 0 && ` ${s.ms >= 1000 ? `${(s.ms / 1000).toFixed(1)}s` : `${Math.round(s.ms)}ms`}`}
                            {s.tokens ? `, ${s.tokens.toLocaleString()} tokens` : ""}
                          </span>
                        </p>
                        {(detailIn || detailOut) && (
                          <details className="mt-1">
                            <summary className="cursor-pointer text-ink-muted hover:text-ink">Details</summary>
                            {detailIn && (
                              <>
                                <p className="mt-2 text-ink-muted">Input</p>
                                <pre className="mt-1 max-h-60 overflow-auto rounded-md bg-muted p-2 text-[12px] whitespace-pre-wrap">{clip(detailIn)}</pre>
                              </>
                            )}
                            {detailOut && (
                              <>
                                <p className="mt-2 text-ink-muted">{s.error ? "Error" : "Output"}</p>
                                <pre className="mt-1 max-h-60 overflow-auto rounded-md bg-muted p-2 text-[12px] whitespace-pre-wrap">{clip(detailOut)}</pre>
                              </>
                            )}
                          </details>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ol>
              <p className="mt-4 text-ink-muted">Saved encrypted, with emails, keys and account numbers removed. Only you can see it.</p>
            </>
          )}
        </div>
      )}
    </div>
  );
}
