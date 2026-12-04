import { Block } from "@/components/loading";

export default function Loading() {
  return (
    <main className="fx-loading mx-auto w-full max-w-[1200px] px-5 md:px-10" aria-busy="true">
      <p className="sr-only" role="status">Loading today…</p>
      <section className="mt-8 flex flex-wrap items-end gap-x-16 gap-y-8 md:mt-12">
        <div className="min-w-0 flex-[999_1_560px]">
          <Block className="mb-4 h-4 w-44" />
          <Block className="h-9 max-w-[34rem] md:h-11" />
          <Block className="mt-3 h-9 max-w-[24rem] md:h-11" />
        </div>
        <div className="grid flex-[1_1_240px] gap-4">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex items-baseline justify-between gap-4 border-b border-rule pb-3 last:border-0">
              <Block className="h-4 w-28" />
              <Block className="h-7 w-24" />
            </div>
          ))}
        </div>
      </section>
      <Block className="mt-12 h-5 w-48 md:mt-14" />
      <Block className="mt-4 h-64 w-full md:h-80" />
    </main>
  );
}
