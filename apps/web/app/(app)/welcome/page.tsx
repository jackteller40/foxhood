import type { BrokerageState } from "@/components/settings/brokerage";
import type { Profile } from "@/components/settings/profile-form";
import { Welcome } from "@/components/welcome/welcome";
import { apiFetch } from "@/lib/api";
import type { Settings } from "@/lib/today";

export const metadata = { title: "Welcome" };

async function get<T>(path: string): Promise<T | null> {
  try {
    const res = await apiFetch(path);
    return res.ok ? ((await res.json()) as T) : null;
  } catch {
    return null;
  }
}

// The first-run tour. Today sends new people here until they finish or skip it; the account menu reopens it.
export default async function WelcomePage({ searchParams }: { searchParams: Promise<{ step?: string; brokerage?: string }> }) {
  const [profile, settings, brokerage, holdings, params] = await Promise.all([
    get<Profile>("/me/profile"),
    get<Settings>("/me/settings"),
    get<BrokerageState>("/brokerage"),
    get<unknown[]>("/holdings"),
    searchParams,
  ]);
  if (!profile || !settings) {
    return (
      <main className="mx-auto w-full max-w-[760px] px-5 py-10 md:px-10">
        <p role="alert" className="text-fox">Couldn&apos;t load your account. Is the API running?</p>
      </main>
    );
  }
  return (
    <Welcome profile={profile} settings={settings} brokerage={brokerage} holdingCount={holdings?.length ?? 0}
      startStep={params.step === "holdings" ? 2 : 0} justConnected={params.brokerage === "connected"} />
  );
}
