import type { Metadata } from "next";
import Link from "next/link";
import { Library } from "@/components/library";
import { buttonVariants } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { api, type SkillSummary } from "@/lib/api";

export const metadata: Metadata = { title: "技能库" };
export const dynamic = "force-dynamic";

export default async function SkillsPage() {
  let skills: SkillSummary[] = [];
  let error: string | null = null;
  try {
    skills = await api<SkillSummary[]>("/api/skills");
  } catch (e) {
    error = (e as Error).message;
  }
  return (
    <div className="mx-auto max-w-5xl px-5 pb-24 pt-12 sm:px-6 sm:pt-16">
      <h1 className="text-[clamp(2.3rem,5vw,3.5rem)] tracking-[-0.02em]">技能库</h1>
      <p className="mt-2 text-[19px] text-label-2">打开任意一个 Skill，都能看到里面的文件和资料来源。</p>
      {error ? (
        <Notice className="mt-10">{error}</Notice>
      ) : skills.length ? (
        <Library skills={skills} />
      ) : (
        <div className="py-24 text-center">
          <h2 className="text-2xl">还没有 Skill</h2>
          <p className="mt-2 text-label-2">写一句需求，做好的 Skill 会出现在这里。</p>
          <Link href="/new" className={`${buttonVariants()} mt-6`}>开始生成</Link>
        </div>
      )}
    </div>
  );
}
