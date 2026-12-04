import { Block } from "@/components/loading";

export default function Loading() {
  return (
    <main className="fx-loading mx-auto flex h-full min-h-0 w-full max-w-[1200px] gap-8 px-5 pt-4 pb-3 md:px-10" aria-busy="true">
      <p className="sr-only" role="status">Loading chat…</p>
      <div className="hidden w-60 shrink-0 gap-3 md:grid md:content-start">
        {[0, 1, 2, 3, 4].map((i) => <Block key={i} className="h-4 w-full" />)}
      </div>
      <div className="flex min-w-0 flex-1 flex-col justify-end gap-3 pb-1">
        <Block className="h-12 w-full rounded-xl" />
      </div>
    </main>
  );
}
