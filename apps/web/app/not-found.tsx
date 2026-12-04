import Link from "next/link";
import { Wordmark } from "@/components/fox-mark";

export const metadata = { title: "Not found" };

export default function NotFound() {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[1200px] flex-col px-5 py-8 md:px-10">
      <Link href="/" aria-label="Foxhood home"><Wordmark size={26} /></Link>
      <div className="my-auto max-w-[36rem] py-16">
        <h1 className="text-4xl leading-tight font-semibold tracking-tight">There&apos;s nothing here.</h1>
        <p className="mt-4 text-lg text-ink-muted">The link may be old, or the page may have moved.</p>
        <Link href="/dashboard" className="mt-8 inline-flex h-11 items-center rounded-lg bg-primary px-5 text-[15px] font-semibold text-primary-foreground hover:bg-primary/80">
          Go to Today
        </Link>
      </div>
    </main>
  );
}
