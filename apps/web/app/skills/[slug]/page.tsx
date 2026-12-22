import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { RegenerateButton } from "@/components/regenerate-button";
import { SkillTabs } from "@/components/skill-tabs";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { api, ApiError, PERMISSION_ZH, type SkillDetail, type SkillVersionDetail } from "@/lib/api";
import { cn } from "@/lib/utils";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ slug: string }>; searchParams: Promise<{ v?: string }> };

async function load(slug: string, v?: string) {
  try {
    const skill = await api<SkillDetail>(`/api/skills/${encodeURIComponent(slug)}`);
    const version = await api<SkillVersionDetail>(`/api/skills/${encodeURIComponent(slug)}/versions/${encodeURIComponent(v ?? "latest")}`);
    return { skill, version };
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  try {
    const skill = await api<SkillDetail>(`/api/skills/${encodeURIComponent(slug)}`);
    return { title: skill.name_zh, description: skill.description_zh };
  } catch {
    return { title: slug };
  }
}

export default async function SkillPage({ params, searchParams }: Props) {
  const { slug } = await params;
  const { v } = await searchParams;
  const { skill, version } = await load(slug, v);
  const base = `/api/skills/${slug}/versions/${version.version}`;
  const tests = version.report.tests;

  return (
    <div className="pt-6">
      <p className="text-sm text-ink-soft">
        <Link href="/skills">技能库</Link> / {slug}
      </p>
      <h1 className="mt-2 font-serif text-[clamp(1.9rem,5vw,2.6rem)] font-semibold leading-tight">{version.manifest.name_zh}</h1>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Badge tone={version.passed ? "pass" : "fail"}>{version.passed ? "校验通过" : "校验未通过"}</Badge>
        {tests.total ? <Badge>测试 {tests.passed}/{tests.total}</Badge> : null}
        {version.report.judge_score != null && <Badge>裁判平均 {version.report.judge_score} 分</Badge>}
        {version.mode === "mock" && <Badge tone="warn">演示模式生成，不可直接使用</Badge>}
        <Badge>权限：{version.manifest.permissions.map((p) => PERMISSION_ZH[p] ?? p).join("、")}</Badge>
      </div>
      <p className="mt-4 max-w-3xl">{version.manifest.description_zh}</p>

      <div className="mt-6 flex flex-wrap items-center gap-3">
        <a href={`${base}/download?format=claude`} className={cn(buttonVariants(), "text-paper no-underline")}>
          下载 Claude Code 版
        </a>
        <a href={`${base}/download?format=zip`} className={cn(buttonVariants({ variant: "outline" }), "text-ink no-underline")}>
          下载完整包
        </a>
        <a href={`${base}/download?format=openai`} className={cn(buttonVariants({ variant: "outline" }), "text-ink no-underline")}>
          导出 OpenAI tools
        </a>
        <RegenerateButton slug={slug} requirement={version.manifest.name_zh} />
      </div>

      <details className="mt-4 max-w-3xl text-sm">
        <summary className="cursor-pointer text-azure">怎么安装</summary>
        <div className="mt-2 space-y-2 text-ink-soft">
          <p>Claude Code：下载 Claude Code 版，解压到 <code className="font-mono">~/.claude/skills/</code>（或项目里的 <code className="font-mono">.claude/skills/</code>），重启后直接提问。</p>
          <p>支持 OpenAI Function Calling 的客户端：导出 OpenAI tools，把其中的 system_prompt 作为系统提示词，tools 放进请求的 tools 参数。</p>
        </div>
      </details>

      {skill.versions.length > 1 && (
        <nav aria-label="版本" className="mt-6 flex flex-wrap items-center gap-2 text-sm">
          <span className="text-ink-soft">版本：</span>
          {skill.versions.map((ver) => (
            <Link
              key={ver.version}
              href={`/skills/${slug}?v=${ver.version}`}
              aria-current={ver.version === version.version ? "page" : undefined}
              className={cn("border px-2 py-0.5 no-underline", ver.version === version.version ? "border-azure bg-azure text-paper" : "border-grid bg-sheet text-ink")}
            >
              v{ver.version}
              {ver.passed ? "" : "（未通过）"}
            </Link>
          ))}
        </nav>
      )}

      <SkillTabs slug={slug} version={version} />
    </div>
  );
}
