import { Block, PageLoading, Rows, Section } from "@/components/loading";

export default function Loading() {
  return (
    <PageLoading title="Portfolio">
      <Block className="mt-8 h-5 w-32" />
      <Rows n={6} className="mt-4" />
      <Section />
      <Section />
    </PageLoading>
  );
}
