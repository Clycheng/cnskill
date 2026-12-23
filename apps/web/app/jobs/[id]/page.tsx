import type { Metadata } from "next";
import { JobView } from "@/components/job-view";
import { RequireLogin } from "@/components/login-form";

export const metadata: Metadata = { title: "生成进度" };

export default async function JobPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <RequireLogin title="登录后查看生成进度"><JobView id={id} /></RequireLogin>;
}
