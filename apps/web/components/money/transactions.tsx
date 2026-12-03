"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { moneyCall, type Txn } from "@/lib/money";
import { localDate, money } from "@/lib/today";

type Result = { query: string | null; matches: number; net_amount: number; shown: number; transactions: Txn[] };

// Plaid amounts are positive for money going out, so they're flipped here: purchases show as −, refunds and pay as +.
export function TxnTable({ rows }: { rows: Txn[] }) {
  if (rows.length === 0) return <p className="text-ink-muted">No transactions.</p>;
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-ink-muted">
        <tr className="border-b border-rule">
          <th className="py-2 font-medium">Date</th>
          <th className="py-2 font-medium">Merchant</th>
          <th className="hidden py-2 font-medium sm:table-cell">Category</th>
          <th className="py-2 text-right font-medium">Amount</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((t, i) => (
          <tr key={`${t.date}-${i}`} className="border-b border-rule last:border-0">
            <td className="py-2 whitespace-nowrap text-ink-muted">
              {localDate(t.date).toLocaleDateString("en-US", { month: "short", day: "numeric" })}
            </td>
            <td className="py-2">
              {t.merchant}
              {t.pending && <span className="ml-2 text-ink-muted">pending</span>}
            </td>
            <td className="hidden py-2 text-ink-muted sm:table-cell">{t.category}</td>
            <td className={`py-2 text-right tabular-nums ${t.amount < 0 ? "text-up" : ""}`}>{money(-t.amount, { signed: true, cents: true })}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function TxnSearch({ recent }: { recent: Txn[] }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function search(e: React.FormEvent) {
    e.preventDefault();
    const term = q.trim();
    if (!term) return setRes(null);
    setBusy(true);
    setError(null);
    const r = await moneyCall<Result>(`money/transactions?q=${encodeURIComponent(term)}&limit=200`);
    setBusy(false);
    if (r.error) return setError(r.error);
    setRes(r.data ?? null);
  }

  return (
    <div className="grid gap-4">
      <form onSubmit={search} className="flex max-w-lg gap-2" role="search">
        <label htmlFor="txn-q" className="sr-only">Search transactions</label>
        <input id="txn-q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Merchant or category, e.g. Uber"
          className="h-10 flex-1 rounded-lg border border-rule-strong bg-paper-raised px-3 outline-none focus-visible:border-ink" />
        <Button type="submit" disabled={busy} className="h-10 px-4">{busy ? "Searching…" : "Search"}</Button>
        {res && <Button type="button" variant="outline" className="h-10 bg-paper-raised px-4" onClick={() => { setRes(null); setQ(""); }}>Clear</Button>}
      </form>
      {error && <p role="alert" className="text-fox">{error}</p>}
      {res && (
        <p className="text-ink-muted" role="status">
          {res.matches} match{res.matches === 1 ? "" : "es"} for &ldquo;{res.query}&rdquo;, {money(-res.net_amount, { signed: true, cents: true })} in total
          {res.shown < res.matches ? `; showing the latest ${res.shown}` : ""}.
        </p>
      )}
      <TxnTable rows={res ? res.transactions : recent} />
    </div>
  );
}
