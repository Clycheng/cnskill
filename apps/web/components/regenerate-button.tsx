"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { postJson, type Job } from "@/lib/api";

/** 用同样的需求重新生成，结果作为这个 Skill 的新版本。 */
export function RegenerateButton({ slug, requirement }: { slug: string; requirement: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const job = await postJson<Job>("/api/jobs", { requirement: `重新生成：${requirement}`, skill_slug: slug, skip_questions: true });
      router.push(`/jobs/${job.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <Button variant="soft" onClick={run} disabled={busy}>{busy ? "正在创建任务" : "重新生成"}</Button>
      {error && <Notice className="basis-full">{error}</Notice>}
    </>
  );
}
