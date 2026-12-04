import { Block, PageLoading, Rows } from "@/components/loading";

export default function Loading() {
  return (
    <PageLoading title="Money">
      <Block className="mt-8 h-4 w-20" />
      <Block className="mt-2 h-12 w-64" />
      <Block className="mt-4 h-4 max-w-md" />
      <Block className="mt-12 h-5 w-32" />
      <Rows n={3} className="mt-4" />
      <Block className="mt-12 h-5 w-48" />
      <Rows n={6} className="mt-4" />
    </PageLoading>
  );
}
