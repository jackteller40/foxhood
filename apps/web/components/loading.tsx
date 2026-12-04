// Placeholders shown while a page's data loads (each route's loading.tsx). Shaped like the page they stand in
// for, so nothing jumps when the real content arrives.

export function Block({ className = "" }: { className?: string }) {
  return <div aria-hidden="true" className={`fx-block ${className}`} />;
}

export function PageLoading({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="fx-loading mx-auto w-full max-w-[1200px] px-5 py-10 md:px-10" aria-busy="true">
      <h1 className="text-3xl font-semibold tracking-tight">{title}</h1>
      <p className="sr-only" role="status">Loading {title.toLowerCase()}…</p>
      {children}
    </main>
  );
}

export function Rows({ n = 5, className = "" }: { n?: number; className?: string }) {
  return (
    <div className={`grid gap-0 ${className}`}>
      {Array.from({ length: n }, (_, i) => (
        <div key={i} className="flex items-center justify-between gap-6 border-b border-rule py-3.5 last:border-0">
          <Block className="h-4 w-1/3" />
          <Block className="h-4 w-20" />
        </div>
      ))}
    </div>
  );
}

export function Section({ wide = false }: { wide?: boolean }) {
  return (
    <div className="mt-12">
      <Block className="h-5 w-40" />
      <Block className={`mt-4 h-4 ${wide ? "max-w-2xl" : "max-w-md"}`} />
      <Block className="mt-2 h-4 max-w-sm" />
    </div>
  );
}
