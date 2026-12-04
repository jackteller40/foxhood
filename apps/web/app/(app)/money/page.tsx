import Link from "next/link";
import { notFound } from "next/navigation";
import { SpendingChart } from "@/components/money/spending-chart";
import { TxnSearch } from "@/components/money/transactions";
import { apiFetch } from "@/lib/api";
import type { BalanceRow, MoneyOverview, Spending } from "@/lib/money";
import { localDate, money } from "@/lib/today";

export const metadata = { title: "Money" };

function Section({ id, title, children, note }: { id: string; title: string; children: React.ReactNode; note?: string }) {
  return (
    <section aria-labelledby={id} className="border-t border-rule pt-8 pb-10">
      <h2 id={id} className="text-lg font-semibold">{title}</h2>
      {note && <p className="mt-1 text-sm text-ink-muted">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

const acct = (r: BalanceRow) => `${r.institution} ${r.name}${r.mask ? ` ••${r.mask}` : ""}`;

// This month next to last month, category by category.
function MonthCompare({ now, prev }: { now: Spending; prev: Spending }) {
  const names = [...new Set([...now.groups, ...prev.groups].map((g) => g.group))];
  const val = (s: Spending, g: string) => s.groups.find((x) => x.group === g)?.total ?? 0;
  names.sort((a, b) => val(now, b) - val(now, a) || val(prev, b) - val(prev, a));
  const max = Math.max(1, ...names.flatMap((g) => [val(now, g), val(prev, g)]));
  if (names.length === 0) return <p className="text-ink-muted">No spending in either month yet.</p>;
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-ink-muted">
        <tr className="border-b border-rule">
          <th className="py-2 font-medium">Category</th>
          <th className="py-2 text-right font-medium">This month so far</th>
          <th className="py-2 text-right font-medium">Last month</th>
          <th className="hidden w-1/3 py-2 md:table-cell"><span className="sr-only">Bars</span></th>
        </tr>
      </thead>
      <tbody>
        {names.map((g) => (
          <tr key={g} className="border-b border-rule last:border-0">
            <td className="py-2">{g}</td>
            <td className="py-2 text-right tabular-nums">{money(val(now, g))}</td>
            <td className="py-2 text-right tabular-nums text-ink-muted">{money(val(prev, g))}</td>
            <td className="hidden py-2 pl-6 md:table-cell" aria-hidden="true">
              <div className="h-2 rounded-full bg-ink" style={{ width: `${(val(now, g) / max) * 100}%` }} />
              <div className="mt-1 h-1 rounded-full bg-rule-strong" style={{ width: `${(val(prev, g) / max) * 100}%` }} />
            </td>
          </tr>
        ))}
        <tr className="font-semibold">
          <td className="py-2">Total</td>
          <td className="py-2 text-right tabular-nums">{money(now.total_spent)}</td>
          <td className="py-2 text-right tabular-nums text-ink-muted">{money(prev.total_spent)}</td>
          <td className="hidden md:table-cell" />
        </tr>
      </tbody>
    </table>
  );
}

export default async function MoneyPage() {
  let o: MoneyOverview | null = null;
  let hidden = false;
  try {
    const res = await apiFetch("/money/overview");
    hidden = res.status === 403 || res.status === 404;     // owner-only
    if (res.ok) o = (await res.json()) as MoneyOverview;
  } catch {}
  if (hidden) notFound();
  if (!o) {
    return (
      <main className="mx-auto w-full max-w-[1200px] px-5 py-10 md:px-10">
        <h1 className="mb-6 text-3xl font-semibold tracking-tight">Money</h1>
        <p role="alert" className="text-fox">Couldn&apos;t load your accounts. Is the API running?</p>
      </main>
    );
  }
  const b = o.balances;

  if (o.items.length === 0) {
    return (
      <main className="mx-auto w-full max-w-[1200px] px-5 py-10 md:px-10">
        <h1 className="mb-6 text-3xl font-semibold tracking-tight">Money</h1>
        <p className="max-w-xl text-ink-muted">
          Connect your checking, savings and credit cards to see cash, card debt, net worth and where your money goes.
        </p>
        <Link href="/settings#s-banks" className="mt-4 inline-flex h-10 items-center rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/80">
          Connect a bank or card
        </Link>
      </main>
    );
  }

  const broken = o.items.filter((i) => i.status !== "ok");
  const synced = o.items.map((i) => i.last_synced_at).filter(Boolean).sort().at(0);

  return (
    <main className="mx-auto w-full max-w-[1200px] px-5 py-10 md:px-10">
      <h1 className="text-3xl font-semibold tracking-tight">Money</h1>
      {o.demo && (
        <p className="mt-3 max-w-[38em] text-ink-muted">
          Sample data: these accounts and transactions are made up for the demo. Try asking the chat &ldquo;which card should I pay
          down first?&rdquo;
        </p>
      )}
      {broken.length > 0 && (
        <p role="alert" className="mt-4 text-fox">
          {broken.map((i) => i.institution).join(", ")} need{broken.length === 1 ? "s" : ""} attention.{" "}
          <Link href="/settings#s-banks" className="font-semibold underline">Fix in Settings</Link>
        </p>
      )}

      <div className="mt-8 mb-10">
        <p className="text-ink-muted">Net worth</p>
        <p className="text-5xl font-semibold tracking-tight tabular-nums">{money(b.net_worth)}</p>
        <p className="mt-3 text-ink-muted">
          {money(b.investments)} invested + {money(b.total_cash)} cash − {money(b.total_debt)} owed on cards and loans
        </p>
        {synced && !o.demo && (
          <p className="mt-1 text-sm text-ink-muted">
            Bank data as of {new Date(synced).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
          </p>
        )}
      </div>

      {b.cards.length > 0 && (
        <Section id="m-cards" title="Credit cards" note="Highest interest rate first.">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-ink-muted">
                <tr className="border-b border-rule">
                  <th className="py-2 font-medium">Card</th>
                  <th className="py-2 text-right font-medium">Balance</th>
                  <th className="py-2 text-right font-medium">Limit used</th>
                  <th className="py-2 text-right font-medium">APR</th>
                  <th className="py-2 text-right font-medium">Minimum due</th>
                </tr>
              </thead>
              <tbody>
                {b.cards.map((c, i) => (
                  <tr key={i} className="border-b border-rule last:border-0">
                    <td className="py-2">{acct(c)}</td>
                    <td className="py-2 text-right tabular-nums">{money(c.balance, { cents: true })}</td>
                    <td className="py-2 text-right tabular-nums">
                      {c.utilization_pct == null ? "n/a" : `${c.utilization_pct.toFixed(0)}% of ${money(c.limit ?? 0)}`}
                    </td>
                    <td className="py-2 text-right tabular-nums">{c.purchase_apr == null ? "n/a" : `${c.purchase_apr.toFixed(2)}%`}</td>
                    <td className={`py-2 text-right tabular-nums ${c.is_overdue ? "text-fox" : ""}`}>
                      {c.minimum_payment == null ? "n/a" : money(c.minimum_payment, { cents: true })}
                      {c.next_due && ` by ${localDate(c.next_due).toLocaleDateString("en-US", { month: "short", day: "numeric" })}`}
                      {c.is_overdue && " (overdue)"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}

      {(b.cash.length > 0 || b.loans.length > 0 || b.not_counted.length > 0) && (
        <Section id="m-accounts" title="Cash and loans">
          <ul className="max-w-xl divide-y divide-rule text-sm">
            {[...b.cash.map((r) => ({ r, kind: "cash" })), ...b.loans.map((r) => ({ r, kind: "loan" })), ...b.not_counted.map((r) => ({ r, kind: "other" }))].map(({ r, kind }, i) => (
              <li key={i} className="flex justify-between gap-4 py-2">
                <span>
                  {acct(r)}
                  {kind === "loan" && <span className="text-ink-muted"> (loan)</span>}
                  {kind === "other" && <span className="text-ink-muted"> (not counted: may overlap your holdings)</span>}
                </span>
                <span className="tabular-nums">{kind === "loan" ? money(-r.balance, { cents: true }) : money(r.balance, { cents: true })}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section id="m-month" title="Spending by category" note="Transfers, card payments and income aren't counted as spending.">
        <MonthCompare now={o.this_month} prev={o.last_month} />
        {o.this_month.income > 0 && <p className="mt-3 text-sm text-ink-muted">Income this month so far: {money(o.this_month.income)}</p>}
      </Section>

      <Section id="m-trend" title="Spending over the last year">
        <SpendingChart months={o.by_month.groups} />
      </Section>

      <Section id="m-txns" title="Transactions">
        <TxnSearch recent={o.recent} />
      </Section>
    </main>
  );
}
