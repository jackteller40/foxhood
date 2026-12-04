"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { inputClass } from "@/components/field";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/stream";

export type BrokerageState = {
  available: boolean;
  connected: boolean;
  last_synced_at: string | null;
  connections: { id: string; brokerage: string | null; disabled: boolean }[];
  accounts: { id: string; name: string; institution: string | null; positions: number }[];
  needs_date: { ticker: string; shares: number }[];
  skipped: { ticker: string; reason: string }[];
  synced_lots: number;
};

async function call(path: string, method: "GET" | "POST" | "DELETE", body?: unknown): Promise<{ data?: BrokerageState; url?: string; error?: string }> {
  try {
    const res = await fetch(`/api/foxhood/${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!res.ok) return { error: await errorMessage(res) };
    if (res.status === 204) return {};
    const json = await res.json();
    return "url" in json ? { url: json.url } : { data: json as BrokerageState };
  } catch {
    return { error: "Couldn't reach Foxhood. Check your connection and try again." };
  }
}

function when(iso: string | null): string {
  if (!iso) return "not yet";
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

// Read-only brokerage connections through SnapTrade: connect, sync, date what history can't, disconnect.
export function Brokerage({ initial, justConnected }: { initial: BrokerageState; justConnected: boolean }) {
  const router = useRouter();
  const [s, setS] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [dates, setDates] = useState<Record<string, string>>({});
  const [confirmAll, setConfirmAll] = useState(false);
  const synced = useRef(false);

  async function forgetAll() {
    await run("forget", "brokerage", "DELETE", undefined, "Removed every brokerage connection and the holdings it synced.");
    const r = await call("brokerage", "GET");
    if (r.data) setS(r.data);
    router.refresh();
  }

  async function run(label: string, path: string, method: "POST" | "DELETE", body?: unknown, done?: string) {
    setBusy(label);
    setMsg(null);
    const r = await call(path, method, body);
    setBusy(null);
    if (r.error) return setMsg({ ok: false, text: r.error });
    if (r.url) {
      window.location.assign(r.url);
      return;
    }
    if (r.data) setS(r.data);
    if (done) setMsg({ ok: true, text: done });
  }

  // Back from SnapTrade's connection screen: pull the new accounts in straight away.
  useEffect(() => {
    if (justConnected && s.connected && !synced.current) {
      synced.current = true;
      void run("sync", "brokerage/sync", "POST", undefined, "Connected. Your holdings are synced.");
      window.history.replaceState(null, "", "/settings#s-brokerage");
    }
  }, [justConnected, s.connected]);

  if (!s.available) {
    return <p className="max-w-2xl text-ink-muted">Brokerage connections aren&apos;t switched on yet. You can still add holdings by hand or import a CSV on Portfolio.</p>;
  }

  const connectButton = (
    <Button type="button" disabled={busy !== null} onClick={() => void run("connect", "brokerage/connect", "POST")} className="h-10 px-4">
      {busy === "connect" ? "Opening SnapTrade…" : s.connections.length ? "Connect another brokerage" : "Connect a brokerage"}
    </Button>
  );

  return (
    <div className="grid max-w-2xl gap-5">
      <p className="text-ink-muted">
        Foxhood reads your positions through SnapTrade with <span className="font-medium text-ink">read-only</span> access: it can see what you
        hold, never trade or move money. You sign in to your brokerage on SnapTrade&apos;s screen, so Foxhood never sees your password.
        Synced holdings replace themselves on every sync; holdings you added yourself are left alone.
      </p>

      {!s.connected || s.connections.length === 0 ? (
        <div>{connectButton}</div>
      ) : (
        <>
          <ul className="divide-y divide-rule border-y border-rule">
            {s.connections.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <span>
                  <span className="font-medium">{c.brokerage ?? "Brokerage"}</span>
                  {c.disabled && <span className="text-fox"> needs reconnecting</span>}
                  <span className="block text-sm text-ink-muted">
                    {s.accounts.map((a) => `${a.name}${a.positions ? `, ${a.positions} position${a.positions === 1 ? "" : "s"}` : ""}`).join("; ") || "No accounts yet"}
                  </span>
                </span>
                <span className="flex gap-3 text-sm">
                  {c.disabled && (
                    <button type="button" disabled={busy !== null} className="cursor-pointer font-semibold text-fox hover:text-fox-dark"
                      onClick={() => void run("connect", `brokerage/connect?reconnect=${encodeURIComponent(c.id)}`, "POST")}>Reconnect</button>
                  )}
                  <button type="button" disabled={busy !== null} className="cursor-pointer text-ink-muted hover:text-fox"
                    onClick={() => void run("remove", `brokerage/connections/${encodeURIComponent(c.id)}`, "DELETE", undefined,
                      `Disconnected ${c.brokerage ?? "the brokerage"}. Its holdings were removed.`)}>Disconnect</button>
                </span>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-3">
            <Button type="button" variant="outline" disabled={busy !== null} className="h-10 bg-paper-raised px-4"
              onClick={() => void run("sync", "brokerage/sync", "POST", undefined, "Synced.")}>
              {busy === "sync" ? "Syncing…" : "Sync now"}
            </Button>
            {connectButton}
            <span className="text-sm text-ink-muted">Last synced {when(s.last_synced_at)}. Syncs again every night.</span>
          </div>
        </>
      )}

      {s.needs_date.length > 0 && (
        <div>
          <h3 className="font-medium">When did you buy these?</h3>
          <p className="text-ink-muted">Your brokerage&apos;s history doesn&apos;t go back far enough to date these shares. Foxhood needs a date to compare them with SPY; your best guess is fine.</p>
          <ul className="mt-2 grid gap-2">
            {s.needs_date.map((n) => (
              <li key={n.ticker}>
                <form className="flex flex-wrap items-center gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (dates[n.ticker]) void run(`date-${n.ticker}`, "brokerage/dates", "POST",
                      { ticker: n.ticker, purchase_date: dates[n.ticker] }, `Dated ${n.ticker} and re-synced.`);
                  }}>
                  <label htmlFor={`bd-${n.ticker}`} className="w-40 shrink-0">
                    <span className="font-medium">{n.ticker}</span> <span className="text-ink-muted">{n.shares} sh</span>
                  </label>
                  <input id={`bd-${n.ticker}`} type="date" max={new Date().toISOString().slice(0, 10)} value={dates[n.ticker] ?? ""}
                    onChange={(e) => setDates((d) => ({ ...d, [n.ticker]: e.target.value }))} className={`${inputClass} w-44`} />
                  <Button type="submit" variant="outline" disabled={busy !== null || !dates[n.ticker]} className="h-10 bg-paper-raised px-4">
                    {busy === `date-${n.ticker}` ? "Saving…" : "Save"}
                  </Button>
                </form>
              </li>
            ))}
          </ul>
        </div>
      )}

      {s.skipped.length > 0 && (
        <details>
          <summary className="cursor-pointer text-ink-muted">{s.skipped.length} position{s.skipped.length === 1 ? "" : "s"} not synced</summary>
          <ul className="mt-2 text-sm text-ink-muted">
            {s.skipped.map((k) => <li key={`${k.ticker}-${k.reason}`}><span className="font-medium text-ink">{k.ticker}</span>: {k.reason}</li>)}
          </ul>
        </details>
      )}

      {msg && <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "text-up" : "text-fox"}>{msg.text}</p>}

      {s.connected && (
        <div className="text-sm">
          {confirmAll ? (
            <span className="flex flex-wrap items-center gap-3">
              <span className="text-ink-muted">Remove every connection, delete your SnapTrade user and all synced holdings?</span>
              <button type="button" disabled={busy !== null} className="cursor-pointer font-semibold text-fox hover:text-fox-dark"
                onClick={() => { setConfirmAll(false); void forgetAll(); }}>
                Remove everything
              </button>
              <button type="button" onClick={() => setConfirmAll(false)} className="cursor-pointer text-ink-muted hover:text-ink">Cancel</button>
            </span>
          ) : (
            <button type="button" onClick={() => setConfirmAll(true)} className="cursor-pointer text-ink-muted hover:text-fox">
              Stop using brokerage connections
            </button>
          )}
        </div>
      )}
    </div>
  );
}
