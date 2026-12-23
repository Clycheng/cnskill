import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { CopyButton } from "@/components/copy-button";
import { RegenerateButton } from "@/components/regenerate-button";
import { SkillIcon } from "@/components/skill-icon";
import { SkillTabs } from "@/components/skill-tabs";
import { buttonVariants } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { ApiError, PERMISSION_ZH, type SkillDetail, type SkillVersionDetail } from "@/lib/api";
import { serverApi } from "@/lib/server-api";
import { cn } from "@/lib/utils";

export const dynamic = "force-dynamic";

type Props = { params: Promise<{ id: string }>; searchParams: Promise<{ v?: string; tab?: string }> };

async function load(id: string, v?: string) {
  try {
    const skill = await serverApi<SkillDetail>(`/api/skills/${encodeURIComponent(id)}`);
    const version = await serverApi<SkillVersionDetail>(`/api/skills/${encodeURIComponent(id)}/versions/${encodeURIComponent(v ?? "latest")}`);
    return { skill, version };
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id } = await params;
  try {
    const skill = await serverApi<SkillDetail>(`/api/skills/${encodeURIComponent(id)}`);
    return { title: skill.name_zh, description: skill.description_zh };
  } catch {
    return { title: "Skill" };
  }
}

export default async function SkillPage({ params, searchParams }: Props) {
  const { id } = await params;
  const { v, tab } = await searchParams;
  const { skill, version } = await load(id, v);
  const slug = skill.slug;
  const { manifest, report } = version;
  const base = `/api/skills/${id}/versions/${version.version}`;
  const curated = version.mode === "curated";
  const site = process.env.SITE_URL ?? "https://cnskill.org";
  const install = `curl -fL ${site}/dl/${slug}.zip -o /tmp/${slug}.zip && unzip -o /tmp/${slug}.zip -d ~/.claude/skills`;

  const facts: { label: string; value: string; tone?: string }[] = [
    curated ? { label: "检查", value: "人工收录" } : { label: "检查", value: version.passed ? "通过" : "未通过", tone: version.passed ? "text-green" : "text-red" },
    ...(report.tests.total ? [{ label: "测试", value: `${report.tests.passed}/${report.tests.total}` }] : []),
    ...(report.judge_score != null ? [{ label: "AI 评分", value: String(report.judge_score) }] : []),
    { label: "权限", value: manifest.permissions.map((p) => PERMISSION_ZH[p] ?? p).join("、") || "无" },
    { label: "版本", value: version.version },
    ...(manifest.license ? [{ label: "许可", value: manifest.license }] : []),
  ];

  return (
    <div className="mx-auto max-w-5xl px-5 pb-24 pt-10 sm:px-6 sm:pt-14">
      <header className="flex flex-col gap-6 sm:flex-row sm:gap-8">
        <SkillIcon slug={slug} name={manifest.name_zh} className="size-28 text-[3.3rem] sm:size-40 sm:text-[4.700rem]" />
        <div className="min-w-0 flex-1">
          <h1 className="text-[clamp(1.900rem,4.500vw,3rem)] tracking-[-0.02em]">{manifest.name_zh}</h1>
          <p className="mt-3 max-w-[42em] text-pretty text-label-2 [overflow-wrap:anywhere]">{manifest.description_zh}</p>
          <div className="-ml-3">
            <CopyButton text={`${manifest.name_zh}\n${manifest.description_zh}`} label="复制介绍" />
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <a href={`${base}/download?format=claude`} className={buttonVariants()}>下载 Skill</a>
            <a href={`${base}/download?format=zip`} className={buttonVariants({ variant: "soft" })}>下载完整包</a>
            {!curated && <a href={`${base}/download?format=openai`} className={buttonVariants({ variant: "soft" })}>下载 OpenAI 格式</a>}
            {skill.is_owner && <RegenerateButton id={id} requirement={manifest.name_zh} />}
          </div>
          {version.mode === "mock" && <Notice tone="warn" className="mt-4">这是演示模式生成的示例，内容不能直接使用。</Notice>}
        </div>
      </header>

      <dl className="mt-10 flex overflow-x-auto border-y border-line/70 py-4 [scrollbar-width:none]">
        {facts.map((f) => (
          <div key={f.label} className="min-w-28 flex-1 shrink-0 border-l border-line/70 px-4 text-center first:border-0">
            <dt className="text-[13px] text-label-2">{f.label}</dt>
            <dd className={cn("mt-1 whitespace-nowrap text-[17px] font-semibold", f.tone)}>{f.value}</dd>
          </div>
        ))}
      </dl>

      <section className="mt-8 rounded-[20px] bg-bg-2 p-5" aria-labelledby="install">
        <div className="flex items-center justify-between gap-3">
          <h2 id="install" className="text-[1.15rem]">装到 Claude Code</h2>
          {skill.public && <CopyButton text={install} label="复制命令" />}
        </div>
        {skill.public ? (
          <>
            <p className="mt-1 text-[15px] text-label-2">在终端运行下面的命令，就会安装最新版，装好后重启 Claude Code。也可以下载 Skill，自己解压到 ~/.claude/skills/。</p>
            <code className="mt-3 block font-mono text-[14px] [overflow-wrap:anywhere]">{install}</code>
          </>
        ) : (
          <p className="mt-1 text-[15px] text-label-2">这个 Skill 只有你能看到。点上面的“下载 Skill”，解压到 ~/.claude/skills/，再重启 Claude Code。</p>
        )}
        {!curated && <p className="mt-4 text-[15px] text-label-2">如果你用的是支持 OpenAI Function Calling 的客户端，请下载 OpenAI 格式，把 system_prompt 设为系统提示词，再把 tools 放进请求的 tools 参数。</p>}
      </section>

      {skill.versions.length > 1 && (
        <nav aria-label="版本" className="mt-6 flex flex-wrap items-center gap-2 text-[15px]">
          <span className="mr-1 text-label-2">历史版本</span>
          {skill.versions.map((ver) => {
            const on = ver.version === version.version;
            return (
              <Link key={ver.version} href={`/skills/${id}?v=${ver.version}`} scroll={false} aria-current={on ? "page" : undefined} className={cn("flex h-11 items-center rounded-full px-4 no-underline", on ? "bg-label text-bg" : "bg-fill text-label hover:bg-fill-2")}>
                {ver.version}{ver.passed ? "" : "（未通过）"}
              </Link>
            );
          })}
        </nav>
      )}

      <SkillTabs key={version.version} id={id} version={version} tab={tab === "try" ? "try" : "files"} />
    </div>
  );
}
