"use client";

import Link from "next/link";
import { useEffect } from "react";

// Shown in place of a page that crashed, with the header and tabs still around it.
export default function PageError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <main className="mx-auto w-full max-w-[1200px] px-5 py-10 md:px-10">
      <h1 className="text-3xl font-semibold tracking-tight">This page didn&apos;t load</h1>
      <p className="mt-4 max-w-[38em] text-lg text-ink-muted">
        Foxhood couldn&apos;t get what this page needs, usually because the server was waking up or the connection dropped.
        Trying again normally fixes it.
      </p>
      <div className="mt-8 flex flex-wrap items-center gap-5">
        <button type="button" onClick={reset}
          className="h-10 cursor-pointer rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/80">
          Try again
        </button>
        <Link href="/dashboard" className="font-semibold text-fox hover:text-fox-dark">Go to Today</Link>
      </div>
      {error.digest && <p className="mt-8 text-sm text-ink-muted">Reference: {error.digest}</p>}
    </main>
  );
}
