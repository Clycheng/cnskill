import type { Metadata } from "next";
import Link from "next/link";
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
    <div className="pt-6">
      <h1 className="font-serif text-3xl font-semibold">技能库</h1>
      <p className="mt-1 text-ink-soft">这里是在本站生成的全部 Skill，每个都带校验结果和来源。</p>
      {error && <p role="alert" className="mt-6 border-l-4 border-cinnabar bg-sheet px-4 py-3">{error}</p>}
      {!error && skills.length === 0 && (
        <p className="mt-8">
          还没有 Skill。<Link href="/">写下第一个需求</Link>，几分钟后它就会出现在这里。
        </p>
      )}
      <ul className="mt-6 border-t-2 border-ink">
        {skills.map((s) => (
          <li key={s.slug} className="grid gap-x-8 gap-y-1 border-b border-grid py-5 sm:grid-cols-[minmax(12rem,1fr)_2fr]">
            <Link href={`/skills/${s.slug}`} className="flex flex-col text-ink no-underline hover:text-azure">
              <span className="font-serif text-xl font-semibold hover:underline">{s.name_zh}</span>
              <span className="font-mono text-sm text-ink-soft">
                {s.slug} · v{s.latest_version}
              </span>
            </Link>
            <p className="line-clamp-3">{s.description_zh}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
