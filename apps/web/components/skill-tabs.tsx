"use client";

import { CopyButton } from "@/components/copy-button";
import { FileBrowser } from "@/components/file-browser";
import { TryPanel } from "@/components/try-panel";
import { Icon } from "@/components/ui/icons";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { SOURCE_KIND_ZH, type SkillVersionDetail, type SourceMeta } from "@/lib/api";
import { cn } from "@/lib/utils";

const KIND_ZH = { should_trigger: "应该用到它的提问", should_not_trigger: "不该用到它的提问", output: "实际任务" } as const;
const when = (iso: string) => new Date(iso).toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Shanghai" });

export function SkillTabs({ id, version, tab = "files" }: { id: string; version: SkillVersionDetail; tab?: "files" | "try" }) {
  return (
    <Tabs defaultValue={tab} className="mt-12">
      <div className="flex justify-center">
        <TabsList aria-label="Skill 内容">
          <TabsTrigger value="files">文件</TabsTrigger>
          <TabsTrigger value="try">试用</TabsTrigger>
          <TabsTrigger value="report">测试</TabsTrigger>
          <TabsTrigger value="sources">来源</TabsTrigger>
        </TabsList>
      </div>
      <TabsContent value="files"><FileBrowser id={id} version={version} /></TabsContent>
      <TabsContent value="try"><TryPanel id={id} version={version.version} /></TabsContent>
      <TabsContent value="report"><Report version={version} /></TabsContent>
      <TabsContent value="sources"><Sources version={version} /></TabsContent>
    </Tabs>
  );
}

function Block({ title, copy, children }: { title: string; copy: string; children: React.ReactNode }) {
  return (
    <section>
      <div className="mb-1.5 flex min-h-9 items-center justify-between gap-3 px-1">
        <h3 className="text-[1.15rem]">{title}</h3>
        <CopyButton text={copy} />
      </div>
      <div className="overflow-hidden rounded-[20px] bg-bg-2">{children}</div>
    </section>
  );
}

const row = "border-b border-line/60 px-5 py-3.5 last:border-0 [overflow-wrap:anywhere]";

function Report({ version }: { version: SkillVersionDetail }) {
  const r = version.report;
  const results = r.tests.results ?? [];
  const intro = version.mode === "curated" ? "这个 Skill 由人工收录，本站只检查了脚本安全，没有运行自动测试。" : "系统先检查了文件格式、脚本安全和是否大段照抄原文，再用测试题试跑了一遍。";
  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <p className="text-center text-pretty text-label-2">{intro}<span className="block">检查时间：{when(r.checked_at)}</span></p>
      {[{ title: "没有通过的检查", list: r.errors, tone: "text-red" }, { title: "提醒", list: r.warnings, tone: "text-orange" }].map(
        ({ title, list, tone }) =>
          list.length > 0 && (
            <Block key={title} title={title} copy={list.join("\n")}>
              <ul>{list.map((x) => <li key={x} className={cn(row, "flex gap-3")}><Icon name="warn" className={cn("mt-1 size-5 shrink-0", tone)} /><span className="min-w-0">{x}</span></li>)}</ul>
            </Block>
          ),
      )}
      {results.length === 0 && <p className="text-center text-label-2">这个版本没有测试记录。</p>}
      {(Object.keys(KIND_ZH) as (keyof typeof KIND_ZH)[]).map((kind) => {
        const list = results.filter((t) => t.kind === kind);
        if (!list.length) return null;
        const title = `${KIND_ZH[kind]}：通过 ${list.filter((t) => t.passed).length}/${list.length}`;
        return (
          <Block key={kind} title={title} copy={[title, ...list.map((t) => `${t.passed ? "通过" : "未通过"}：${t.name}${t.detail ? `（${t.detail}）` : ""}`)].join("\n")}>
            <ul>
              {list.map((t) => (
                <li key={t.id} className={cn(row, "flex gap-3")}>
                  <Icon name={t.passed ? "check" : "close"} strokeWidth={2.4} className={cn("mt-1 size-5 shrink-0", t.passed ? "text-green" : "text-red")} />
                  <div className="min-w-0">
                    <p><span className="sr-only">{t.passed ? "通过：" : "未通过："}</span>{t.name}</p>
                    {t.detail && <p className="text-[14px] text-label-2">{t.detail}</p>}
                  </div>
                </li>
              ))}
            </ul>
          </Block>
        );
      })}
    </div>
  );
}

const describe = (s: SourceMeta) => [SOURCE_KIND_ZH[s.kind], s.author && `作者：${s.author}`, s.path && `文件：${s.path}`, s.fetched_at && `获取时间：${when(s.fetched_at)}`].filter(Boolean).join("；");

function Sources({ version }: { version: SkillVersionDetail }) {
  if (version.mode === "curated") {
    const text = [version.manifest.source_note, version.manifest.license && `许可：${version.manifest.license}`].filter(Boolean).join("\n");
    return (
      <div className="mx-auto max-w-3xl">
        <Block title="来源说明" copy={text}><p className="whitespace-pre-line px-5 py-4">{text}</p></Block>
      </div>
    );
  }
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <p className="text-center text-pretty text-label-2">Skill 里只保留方法、步骤和不超过 150 字的短引文，不收录大段原文。</p>
      <Block title={`${version.sources.length} 份资料`} copy={version.sources.map((s) => `${s.title}${s.url ? ` ${s.url}` : ""}\n${describe(s)}`).join("\n\n")}>
        <ul>
          {version.sources.map((s) => (
            <li key={s.id} className={row}>
              <p className="font-medium">{s.url ? <a href={s.url} rel="noopener noreferrer" target="_blank">{s.title}</a> : s.title}</p>
              <p className="text-[14px] text-label-2">{describe(s)}</p>
              {s.sections && s.sections.length > 0 && <p className="text-[14px] text-label-2">用到的章节：{s.sections.join("、")}</p>}
            </li>
          ))}
        </ul>
      </Block>
    </div>
  );
}
