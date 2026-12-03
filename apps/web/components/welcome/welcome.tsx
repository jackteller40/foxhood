"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Field, inputClass, send } from "@/components/field";
import { AddHolding } from "@/components/portfolio/add-holding";
import { CsvImport } from "@/components/portfolio/csv-import";
import { Automation } from "@/components/settings/automation";
import type { BrokerageState } from "@/components/settings/brokerage";
import type { Profile } from "@/components/settings/profile-form";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/stream";
import type { Settings } from "@/lib/today";

const STEPS = ["Welcome", "About you", "Your holdings", "Briefs and alerts"] as const;

type Props = {
  profile: Profile;
  settings: Settings;
  brokerage: BrokerageState | null;
  holdingCount: number;
  startStep: number;
  justConnected: boolean;
};

// First-run tour: what Foxhood is, a little about you, getting holdings in, and briefs and alerts.
export function Welcome({ profile, settings, brokerage, holdingCount, startStep, justConnected }: Props) {
  const router = useRouter();
  const [step, setStep] = useState(startStep);
  const [leaving, setLeaving] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => heading.current?.focus(), [step]);

  async function finish() {
    setLeaving(true);
    await send("me/settings", "PATCH", { onboarded: true });
    router.push("/dashboard");
  }

  return (
    <main className="mx-auto w-full max-w-[760px] px-5 py-8 md:px-10 md:py-12">
      <div className="mb-8 flex items-center justify-between gap-4">
        <p className="text-sm text-ink-muted" aria-live="polite">
          Step {step + 1} of {STEPS.length}: {STEPS[step]}
        </p>
        <button type="button" onClick={() => void finish()} disabled={leaving} className="cursor-pointer text-sm text-ink-muted hover:text-fox">
          Skip the tour
        </button>
      </div>
      <div className="mb-10 grid grid-cols-4 gap-1.5" aria-hidden="true">
        {STEPS.map((s, i) => (
          <div key={s} className={`h-1 rounded-full ${i <= step ? "bg-fox" : "bg-rule"}`} />
        ))}
      </div>

      <h1 ref={heading} tabIndex={-1} className="mb-5 text-3xl font-semibold tracking-tight outline-none">
        {["Welcome to Foxhood", "A little about you", "Add what you own", "Briefs and alerts"][step]}
      </h1>

      {step === 0 && <Intro />}
      {step === 1 && <AboutYou profile={profile} onDone={() => setStep(2)} onBack={() => setStep(0)} />}
      {step === 2 && <Holdings brokerage={brokerage} holdingCount={holdingCount} justConnected={justConnected} />}
      {step === 3 && (
        <div className="grid gap-8">
          <Automation initial={settings} email={profile.email} />
          <div className="border-t border-rule pt-6 text-ink-muted">
            <p>
              Your holdings, notes and conversations are encrypted before they&apos;re stored. Foxhood has no ads or
              tracking, and you can download or delete everything from Settings. The{" "}
              <Link href="/privacy" className="font-semibold text-fox hover:text-fox-dark">privacy page</Link> lists who handles what.
            </p>
          </div>
        </div>
      )}

      {step !== 1 && (
        <div className="mt-10 flex items-center justify-between gap-4 border-t border-rule pt-6">
          {step > 0 ? (
            <Button type="button" variant="outline" onClick={() => setStep(step - 1)} className="h-10 bg-paper-raised px-4">Back</Button>
          ) : <span />}
          {step < STEPS.length - 1 ? (
            <Button type="button" onClick={() => setStep(step + 1)} className="h-10 px-5">
              {step === 0 ? "Get started" : "Next"}
            </Button>
          ) : (
            <Button type="button" onClick={() => void finish()} disabled={leaving} className="h-10 px-5">
              {leaving ? "Opening…" : "Open Today"}
            </Button>
          )}
        </div>
      )}
    </main>
  );
}

function Intro() {
  const pages: [string, string][] = [
    ["Today", "How your portfolio is doing against the S&P 500, your morning brief, and any alerts."],
    ["Chat", "Ask anything about your holdings, a stock, or the market. You can see what it looked up to answer."],
    ["Portfolio", "Your holdings, and where you add or import them."],
    ["Settings", "Your profile, brokerage connection, emails, and your data."],
  ];
  return (
    <div className="grid gap-8 text-[17px] leading-relaxed">
      <p className="max-w-[38em]">
        Foxhood is a research assistant for your own portfolio. It reads what you hold, compares it with the market,
        and answers questions about it in plain English, using live prices, company data, news and economic figures.
      </p>
      <dl className="grid gap-4 border-y border-rule py-6 sm:grid-cols-[8rem_1fr]">
        {pages.map(([name, what]) => (
          <div key={name} className="contents">
            <dt className="font-semibold">{name}</dt>
            <dd className="text-ink-muted">{what}</dd>
          </div>
        ))}
      </dl>
      <div>
        <h2 className="mb-2 text-lg font-semibold">Good to know</h2>
        <ul className="grid list-disc gap-2 pl-5 text-ink-muted">
          <li>It&apos;s research, not financial advice. It can&apos;t place trades or move money.</li>
          <li>Anything that changes your data, like saving a note or adding to your watchlist, asks you first.</li>
          <li>Everyone has a daily AI allowance. It resets at midnight Eastern, and Settings shows how much you&apos;ve used.</li>
        </ul>
      </div>
    </div>
  );
}

function AboutYou({ profile, onDone, onBack }: { profile: Profile; onDone: () => void; onBack: () => void }) {
  const [name, setName] = useState(profile.name ?? "");
  const [risk, setRisk] = useState(profile.risk_tolerance);
  const [horizon, setHorizon] = useState(profile.horizon ?? "");
  const [persona, setPersona] = useState(profile.persona ?? "");
  const [interests, setInterests] = useState(profile.interests.join(", "));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function next(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const err = await send("me/profile", "PATCH", {
      name: name.trim() || null,
      risk_tolerance: risk,
      horizon: horizon.trim() || null,
      persona: persona.trim() || null,
      interests: interests.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 20),
    });
    setBusy(false);
    if (err) return setError(err);
    onDone();
  }

  return (
    <form onSubmit={next} className="grid gap-6">
      <p className="max-w-[38em] text-[17px] text-ink-muted">
        All optional. Foxhood reads this to pitch its answers and briefs at you, for example how much weight to put on
        risk. You can change it in Settings any time.
      </p>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field id="w-name" label="What should Foxhood call you?">
          <input id="w-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} className={inputClass} />
        </Field>
        <Field id="w-risk" label="Risk tolerance">
          <select id="w-risk" value={risk} onChange={(e) => setRisk(e.target.value)} className={inputClass}>
            <option value="low">Low: protect what I have</option>
            <option value="medium">Medium: balanced</option>
            <option value="high">High: comfortable with big swings</option>
          </select>
        </Field>
        <Field id="w-horizon" label="Time horizon" hint="How long you plan to hold, e.g. “5+ years”.">
          <input id="w-horizon" value={horizon} onChange={(e) => setHorizon(e.target.value)} maxLength={100} className={inputClass} />
        </Field>
        <Field id="w-persona" label="Investing style" hint="A few words, e.g. “long-term index investor”.">
          <input id="w-persona" value={persona} onChange={(e) => setPersona(e.target.value)} maxLength={100} className={inputClass} />
        </Field>
      </div>
      <Field id="w-interests" label="Interests" hint="Sectors or themes to watch, separated by commas, e.g. “AI, healthcare, dividends”.">
        <input id="w-interests" value={interests} onChange={(e) => setInterests(e.target.value)} className={inputClass} />
      </Field>
      {error && <p role="alert" className="text-fox">{error}</p>}
      <div className="mt-4 flex items-center justify-between gap-4 border-t border-rule pt-6">
        <Button type="button" variant="outline" onClick={onBack} className="h-10 bg-paper-raised px-4">Back</Button>
        <Button type="submit" disabled={busy} className="h-10 px-5">{busy ? "Saving…" : "Save and continue"}</Button>
      </div>
    </form>
  );
}

function Holdings({ brokerage, holdingCount, justConnected }: { brokerage: BrokerageState | null; holdingCount: number; justConnected: boolean }) {
  const router = useRouter();
  const [state, setState] = useState(brokerage);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const synced = useRef(false);
  const available = state?.available ?? false;

  async function call(path: string): Promise<{ url?: string; data?: BrokerageState; error?: string }> {
    try {
      const res = await fetch(`/api/foxhood/${path}`, { method: "POST" });
      if (!res.ok) return { error: await errorMessage(res) };
      const json = await res.json();
      return "url" in json ? { url: json.url } : { data: json as BrokerageState };
    } catch {
      return { error: "Couldn't reach Foxhood. Check your connection and try again." };
    }
  }

  async function connect() {
    setBusy(true);
    setMsg(null);
    const r = await call("brokerage/connect?return_to=welcome");
    if (r.url) return window.location.assign(r.url);
    setBusy(false);
    setMsg({ ok: false, text: r.error ?? "Couldn't open SnapTrade." });
  }

  // Back from SnapTrade: sync straight away and say what came in.
  useEffect(() => {
    if (!justConnected || synced.current) return;
    synced.current = true;
    window.history.replaceState(null, "", "/welcome?step=holdings");
    setBusy(true);
    void call("brokerage/sync").then((r) => {
      setBusy(false);
      if (r.error || !r.data) return setMsg({ ok: false, text: r.error ?? "The sync didn't finish." });
      setState(r.data);
      const n = r.data.needs_date.length;
      setMsg({ ok: true, text: `Connected. ${r.data.synced_lots} holding${r.data.synced_lots === 1 ? "" : "s"} synced${n ? `; ${n} need${n === 1 ? "s" : ""} a purchase date, which you can add in Settings` : ""}.` });
      router.refresh();
    });
  }, [justConnected]); // eslint-disable-line react-hooks/exhaustive-deps

  const connected = (state?.connections.length ?? 0) > 0;
  return (
    <div className="grid gap-8">
      <p className="max-w-[38em] text-[17px] text-ink-muted">
        Foxhood measures each purchase from the day you made it. That&apos;s how it can tell you whether you&apos;re beating
        the S&amp;P 500. {holdingCount > 0 ? `You have ${holdingCount} holding${holdingCount === 1 ? "" : "s"} so far.` : "Pick whichever is easiest; you can skip this and add holdings later."}
      </p>

      <section aria-labelledby="w-broker" className="border-l-4 border-fox pl-5">
        <h2 id="w-broker" className="text-lg font-semibold">Connect your brokerage <span className="text-sm font-normal text-ink-muted">(easiest)</span></h2>
        <p className="mt-1 max-w-[38em] text-ink-muted">
          Foxhood reads your positions through SnapTrade with read-only access: it can see what you hold but can&apos;t trade
          or move money. You sign in on SnapTrade&apos;s screen, so Foxhood never sees your password. Your holdings then
          stay in sync every weekday.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          {available ? (
            <Button type="button" onClick={() => void connect()} disabled={busy} className="h-10 px-4">
              {busy ? (justConnected ? "Syncing…" : "Opening SnapTrade…") : connected ? "Connect another brokerage" : "Connect a brokerage"}
            </Button>
          ) : (
            <p className="text-ink-muted">Brokerage connections aren&apos;t switched on yet. Use one of the options below.</p>
          )}
          {connected && (
            <span className="text-sm text-ink-muted">
              Connected: {state!.connections.map((c) => c.brokerage ?? "Brokerage").join(", ")}
            </span>
          )}
        </div>
        {msg && <p role={msg.ok ? "status" : "alert"} className={`mt-3 ${msg.ok ? "text-up" : "text-fox"}`}>{msg.text}</p>}
      </section>

      <details className="group border-t border-rule pt-5">
        <summary className="cursor-pointer text-lg font-semibold">Import a CSV</summary>
        <p className="mt-1 mb-4 text-ink-muted">A positions export from your brokerage works, or any file with ticker, date and shares columns.</p>
        <CsvImport />
      </details>

      <details className="border-t border-rule pt-5">
        <summary className="cursor-pointer text-lg font-semibold">Add one by hand</summary>
        <p className="mt-1 mb-4 text-ink-muted">
          Or just tell Chat, e.g. &ldquo;I bought 10 shares of AAPL on March 3, 2025&rdquo;. It will ask before saving.
        </p>
        <AddHolding />
      </details>
    </div>
  );
}
