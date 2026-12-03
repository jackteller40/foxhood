"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { finishLink } from "@/components/money/banks";
import { forgetLink, openLink, recallLink } from "@/lib/plaid";

// OAuth banks (Chase, Bank of America, ...) send you back here. Link picks up where it left off using the
// token saved before leaving, then the connection is saved and synced like any other.
export default function PlaidOAuth() {
  const router = useRouter();
  const [msg, setMsg] = useState("Finishing your bank connection…");
  const [failed, setFailed] = useState(false);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    void (async () => {
      const saved = recallLink();
      if (!saved) {
        setFailed(true);
        setMsg("This connection was started in another tab or has expired. Start again from Settings.");
        return;
      }
      try {
        const publicToken = await openLink(saved.token, window.location.href);
        if (!publicToken) {
          forgetLink();
          router.replace("/settings#s-banks");
          return;
        }
        setMsg("Connected. Syncing your accounts…");
        const r = await finishLink(saved.mode, publicToken);
        if (r.error) throw new Error(r.error);
        router.replace("/money");
      } catch (e) {
        forgetLink();
        setFailed(true);
        setMsg(e instanceof Error ? e.message : "The bank connection didn't finish.");
      }
    })();
  }, [router]);

  return (
    <main className="mx-auto w-full max-w-[760px] px-5 py-12 md:px-10">
      <p role={failed ? "alert" : "status"} className={failed ? "text-fox" : "text-ink-muted"}>{msg}</p>
      {failed && <Link href="/settings#s-banks" className="mt-4 inline-block font-semibold text-fox hover:text-fox-dark">Back to Settings</Link>}
    </main>
  );
}
