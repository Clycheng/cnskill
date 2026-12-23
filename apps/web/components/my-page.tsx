"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Library } from "@/components/library";
import { buttonVariants } from "@/components/ui/button";
import { Icon } from "@/components/ui/icons";
import { Notice } from "@/components/ui/notice";
import { api, JOB_STATUS_ZH, type JobSummary, type SkillSummary } from "@/lib/api";
import { cn } from "@/lib/utils";

const when = (iso: string) => new Date(iso).toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });

export function MyPage() {
  const [data, setData] = useState<{ skills: SkillSummary[]; jobs: JobSummary[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<SkillSummary[]>("/api/my/skills"), api<JobSummary[]>("/api/my/jobs")])
      .then(([skills, jobs]) => setData({ skills, jobs }))
      .catch((e: Error) => setError(e.message));
  }, []);

  return (
    <div className="mx-auto max-w-5xl px-5 pb-24 pt-12 sm:px-6 sm:pt-16">
      <h1 className="text-[clamp(2.3rem,5vw,3.5rem)] tracking-[-0.02em]">我的 Skill</h1>
      <p className="mt-2 text-[19px] text-label-2">这里的内容只有你能看到。</p>
      {error && <Notice className="mt-10">{error}</Notice>}
      {!data && !error && <p className="py-24 text-center text-label-2">正在读取</p>}
      {data && (data.skills.length ? (
        <Library skills={data.skills} />
      ) : (
        <div className="py-20 text-center">
          <h2 className="text-2xl">还没有 Skill</h2>
          <p className="mt-2 text-label-2">写下你的需求，生成第一个。</p>
          <Link href="/new" className={`${buttonVariants()} mt-6`}>开始生成</Link>
        </div>
      ))}
      {data && data.jobs.length > 0 && (
        <section className="mt-16" aria-labelledby="records">
          <h2 id="records" className="text-[1.6rem]">生成记录</h2>
          <ul className="mt-4 overflow-hidden rounded-[20px] bg-bg-2">
            {data.jobs.map((j) => (
              <li key={j.id} className="border-b border-line/60 last:border-0">
                <Link href={`/jobs/${j.id}`} className="flex min-h-15 items-center gap-4 px-5 py-3 text-label no-underline hover:bg-fill">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{j.requirement}</span>
                    <span className="block text-[14px] text-label-2">{when(j.created_at)}</span>
                  </span>
                  <span className={cn("shrink-0 text-[14px]", j.status === "failed" ? "text-red" : j.status === "succeeded" ? "text-green" : "text-orange")}>{JOB_STATUS_ZH[j.status]}</span>
                  <Icon name="chevron" className="size-4 shrink-0 text-label-2" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
