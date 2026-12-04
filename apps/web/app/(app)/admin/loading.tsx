import { Block, PageLoading, Rows } from "@/components/loading";

export default function Loading() {
  return (
    <PageLoading title="Admin">
      <Block className="mt-10 h-5 w-40" />
      <Rows n={2} className="mt-4 max-w-md" />
      <Block className="mt-12 h-5 w-24" />
      <Rows n={5} className="mt-4" />
    </PageLoading>
  );
}
