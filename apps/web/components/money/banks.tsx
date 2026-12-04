"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { moneyCall, type MoneyStatus } from "@/lib/money";
import { forgetLink, openLink, rememberLink, type LinkMode } from "@/lib/plaid";

function when(iso: string | null): string {
  if (!iso) return "not yet";
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

// Finish what Plaid Link started: save a new connection, or re-sync one whose sign-in was repaired.
export async function finishLink(mode: LinkMode, publicToken: string): Promise<{ data?: MoneyStatus; error?: string }> {
  forgetLink();
  return mode.kind === "new"
    ? moneyCall<MoneyStatus>("money/items", "POST", { public_token: publicToken })
    : moneyCall<MoneyStatus>(`money/items/${mode.itemId}/repaired`, "POST");
}

// Owner-only: bank and card accounts through Plaid (free Trial plan: 10 connections, ever).
export function Banks({ initial }: { initial: MoneyStatus }) {
  const [s, setS] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const full = s.connections_used >= s.connections_allowed;

  async function link(mode: LinkMode) {
    setBusy(mode.kind === "new" ? "connect" : `fix-${mode.itemId}`);
    setMsg(null);
    const t = await moneyCall<{ link_token: string }>("money/link-token", "POST", mode.kind === "repair" ? { item_id: mode.itemId } : {});
    if (!t.data) {
      setBusy(null);
      return setMsg({ ok: false, text: t.error ?? "Couldn't start Plaid." });
    }
    rememberLink(t.data.link_token, mode);           // OAuth banks come back through /plaid-oauth
    try {
      const publicToken = await openLink(t.data.link_token);
      if (!publicToken) {
        forgetLink();
        return setBusy(null);
      }
      setBusy("sync");
      const r = await finishLink(mode, publicToken);
      if (r.data) setS(r.data);
      setMsg(r.error ? { ok: false, text: r.error } : { ok: true, text: mode.kind === "new" ? "Connected and synced." : "Sign-in fixed and synced." });
    } catch (e) {
      forgetLink();
      setMsg({ ok: false, text: e instanceof Error ? e.message : "The bank connection didn't finish." });
    }
    setBusy(null);
  }

  async function act(label: string, path: string, method: "POST" | "DELETE", done: string) {
    setBusy(label);
    setMsg(null);
    const r = await moneyCall<MoneyStatus>(path, method);
    setBusy(null);
    if (r.data) setS(r.data);
    setMsg(r.error ? { ok: false, text: r.error } : { ok: true, text: done });
  }

  if (!s.can_connect) {
    return (
      <div className="grid max-w-2xl gap-4">
        <p className="text-ink-muted">
          {s.demo
            ? "This demo account shows made-up accounts and transactions so you can try the Money page and ask the chat about spending. Connecting real banks is turned off here."
            : "Connecting banks isn't available on this account."}
        </p>
        {s.items.length > 0 && (
          <ul className="divide-y divide-rule border-y border-rule">
            {s.items.map((i) => (
              <li key={i.id} className="py-3">
                <span className="font-medium">{i.institution}</span>
                <span className="block text-sm text-ink-muted">
                  {i.accounts.map((a) => `${a.name}${a.mask ? ` ••${a.mask}` : ""}`).join("; ")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  }

  if (!s.available) {
    return <p className="max-w-2xl text-ink-muted">Bank connections aren&apos;t switched on yet: add your Plaid keys to the API&apos;s settings.</p>;
  }

  return (
    <div className="grid max-w-2xl gap-5">
      <p className="text-ink-muted">
        Only on your account. Foxhood reads balances, card rates and transactions through Plaid; it can&apos;t move money.
        You&apos;ve used <span className="font-medium text-ink">{s.connections_used} of {s.connections_allowed}</span> free connections.
        Removing one doesn&apos;t give it back, so fix a broken sign-in with &ldquo;Fix sign-in&rdquo; rather than reconnecting.
      </p>

      {s.items.length > 0 && (
        <ul className="divide-y divide-rule border-y border-rule">
          {s.items.map((i) => (
            <li key={i.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
              <span>
                <span className="font-medium">{i.institution}</span>
                {i.status === "login_required" && <span className="text-fox"> needs you to sign in again</span>}
                {i.status === "error" && <span className="text-fox"> couldn&apos;t sync ({i.error_code ?? "error"})</span>}
                <span className="block text-sm text-ink-muted">
                  {i.accounts.map((a) => `${a.name}${a.mask ? ` ••${a.mask}` : ""}`).join("; ") || "No accounts yet"}
                </span>
                <span className="block text-sm text-ink-muted">Last synced {when(i.last_synced_at)}</span>
              </span>
              <span className="flex gap-3 text-sm">
                {i.status !== "ok" && (
                  <button type="button" disabled={busy !== null} onClick={() => void link({ kind: "repair", itemId: i.id })}
                    className="cursor-pointer font-semibold text-fox hover:text-fox-dark">
                    {busy === `fix-${i.id}` ? "Opening…" : "Fix sign-in"}
                  </button>
                )}
                {confirm === i.id ? (
                  <>
                    <button type="button" disabled={busy !== null} className="cursor-pointer font-semibold text-fox hover:text-fox-dark"
                      onClick={() => { setConfirm(null); void act(`rm-${i.id}`, `money/items/${i.id}`, "DELETE", `Disconnected ${i.institution} and deleted its data.`); }}>
                      Disconnect and delete its data
                    </button>
                    <button type="button" onClick={() => setConfirm(null)} className="cursor-pointer text-ink-muted hover:text-ink">Cancel</button>
                  </>
                ) : (
                  <button type="button" onClick={() => setConfirm(i.id)} className="cursor-pointer text-ink-muted hover:text-fox">Disconnect</button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" disabled={busy !== null || full} onClick={() => void link({ kind: "new" })} className="h-10 px-4">
          {busy === "connect" ? "Opening Plaid…" : busy === "sync" ? "Syncing…" : "Connect a bank or card"}
        </Button>
        {s.items.length > 0 && (
          <Button type="button" variant="outline" disabled={busy !== null} className="h-10 bg-paper-raised px-4"
            onClick={() => void act("syncall", "money/sync", "POST", "Synced.")}>
            {busy === "syncall" ? "Syncing…" : "Sync now"}
          </Button>
        )}
        {full && <span className="text-sm text-ink-muted">All free connections are used.</span>}
      </div>
      {msg && <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "text-up" : "text-fox"}>{msg.text}</p>}
    </div>
  );
}
