import type { Metadata } from "next";
import { JobView } from "@/components/job-view";
import { RequireLogin } from "@/components/require-login";

export const metadata: Metadata = { title: "生成进度" };

export default async function JobPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <RequireLogin><JobView id={id} /></RequireLogin>;
}
