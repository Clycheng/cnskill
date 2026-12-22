"use client";

import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { postJson, SOURCE_KIND_ZH, type SkillVersionDetail } from "@/lib/api";
import { cn } from "@/lib/utils";

const KIND_ZH = { should_trigger: "应触发", should_not_trigger: "不应触发", output: "输出" } as const;

export function SkillTabs({ slug, version }: { slug: string; version: SkillVersionDetail }) {
  return (
    <Tabs defaultValue="files" className="mt-10">
      <TabsList>
        <TabsTrigger value="files">文件</TabsTrigger>
        <TabsTrigger value="try">试用</TabsTrigger>
        <TabsTrigger value="report">校验</TabsTrigger>
        <TabsTrigger value="sources">来源</TabsTrigger>
      </TabsList>
      <TabsContent value="files">
        <FileBrowser slug={slug} version={version} />
      </TabsContent>
      <TabsContent value="try">
        <TryPanel slug={slug} version={version} />
      </TabsContent>
      <TabsContent value="report">
        <Report version={version} />
      </TabsContent>
      <TabsContent value="sources">
        <Sources version={version} />
      </TabsContent>
    </Tabs>
  );
}

function FileBrowser({ slug, version }: { slug: string; version: SkillVersionDetail }) {
  const [current, setCurrent] = useState("SKILL.md");
  const [content, setContent] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    fetch(`/api/skills/${slug}/versions/${version.version}/files/${current}`)
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`读取失败（${r.status}）`))))
      .then(setContent)
      .catch((e: Error) => setError(e.message));
  }, [slug, version.version, current]);

  return (
    <div className="grid gap-6 md:grid-cols-[15rem_1fr]">
      <ul className="space-y-0.5 font-mono text-sm" aria-label="文件列表">
        {version.files.map((f) => (
          <li key={f}>
            <button
              type="button"
              onClick={() => setCurrent(f)}
              aria-current={f === current ? "true" : undefined}
              className={cn("w-full cursor-pointer truncate px-2 py-1 text-left", f === current ? "bg-azure text-paper" : "text-ink hover:bg-sheet")}
              title={f}
            >
              {f}
            </button>
          </li>
        ))}
      </ul>
      <div className="prose-skill min-w-0 border-2 border-grid bg-sheet">
        <p className="border-b border-grid px-4 py-2 font-mono text-sm text-ink-soft">{current}</p>
        {error ? <p className="p-4 text-cinnabar">{error}</p> : <pre className="max-h-[70vh] overflow-auto p-4 font-mono text-[0.85rem] leading-relaxed">{content}</pre>}
      </div>
    </div>
  );
}

function TryPanel({ slug, version }: { slug: string; version: SkillVersionDetail }) {
  const [input, setInput] = useState("");
  const [output, setOutput] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await postJson<{ output: string }>(`/api/skills/${slug}/try`, { input, version: version.version });
      setOutput(res.output);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={run} className="max-w-3xl">
      <label htmlFor="try-input" className="mb-2 block">
        像平时一样提问。模型会带着这个 Skill 的提示词和工作流回答；Skill 声明的工具在试用时不会真的执行。
      </label>
      <Textarea id="try-input" rows={5} maxLength={4000} value={input} onChange={(e) => setInput(e.target.value)} placeholder="写下你的任务和材料……" />
      <Button type="submit" className="mt-3" disabled={busy || !input.trim()}>
        {busy ? "正在回答" : "试一试"}
      </Button>
      {error && <p role="alert" className="mt-3 text-cinnabar">{error}</p>}
      {output !== null && (
        <section className="mt-6 border-l-4 border-azure bg-sheet p-4" aria-live="polite">
          <h3 className="mb-2 font-serif text-lg font-semibold">回答</h3>
          <pre className="whitespace-pre-wrap font-sans">{output}</pre>
        </section>
      )}
    </form>
  );
}

function Report({ version }: { version: SkillVersionDetail }) {
  const r = version.report;
  const results = r.tests.results ?? [];
  return (
    <div className="max-w-3xl space-y-6">
      <p>
        校验时间：{new Date(r.checked_at).toLocaleString("zh-CN")}。检查了文件结构和格式、脚本安全、是否大段照抄原文，并用测试用例试跑。
      </p>
      {r.errors.length > 0 && (
        <section>
          <h3 className="font-serif text-lg font-semibold text-cinnabar">没通过的项</h3>
          <ul className="mt-2 list-disc pl-5">{r.errors.map((e) => <li key={e}>{e}</li>)}</ul>
        </section>
      )}
      {r.warnings.length > 0 && (
        <section>
          <h3 className="font-serif text-lg font-semibold">提醒</h3>
          <ul className="mt-2 list-disc pl-5">{r.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </section>
      )}
      <section>
        <h3 className="font-serif text-lg font-semibold">测试用例（{r.tests.passed ?? 0}/{r.tests.total ?? 0} 通过）</h3>
        {results.length === 0 ? (
          <p className="mt-2 text-ink-soft">没有运行测试。</p>
        ) : (
          <table className="mt-3 w-full border-collapse text-[0.95rem]">
            <thead>
              <tr className="border-b-2 border-ink text-left">
                <th className="py-2 pr-3 font-semibold">用例</th>
                <th className="py-2 pr-3 font-semibold">类型</th>
                <th className="py-2 pr-3 font-semibold">结果</th>
                <th className="py-2 font-semibold">说明</th>
              </tr>
            </thead>
            <tbody>
              {results.map((t) => (
                <tr key={t.id} className="border-b border-grid align-top">
                  <td className="py-2 pr-3">{t.name}</td>
                  <td className="py-2 pr-3 whitespace-nowrap">{KIND_ZH[t.kind]}</td>
                  <td className="py-2 pr-3"><Badge tone={t.passed ? "pass" : "fail"}>{t.passed ? "通过" : "未通过"}</Badge></td>
                  <td className="py-2 text-ink-soft">{t.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

function Sources({ version }: { version: SkillVersionDetail }) {
  return (
    <div className="max-w-3xl">
      <p className="mb-4">这个 Skill 的内容来自下面的资料。生成结果只保留方法、步骤和不超过 150 字的短引文，不包含原文的大段内容。</p>
      <ul className="border-t-2 border-ink">
        {version.sources.map((s) => (
          <li key={s.id} className="border-b border-grid py-3">
            <p>
              <span className="mr-2 font-mono text-sm text-ink-soft">{s.id}</span>
              {s.url ? <a href={s.url} rel="noopener noreferrer" target="_blank">{s.title}</a> : s.title}
            </p>
            <p className="text-sm text-ink-soft">
              {SOURCE_KIND_ZH[s.kind]}
              {s.author ? `；作者：${s.author}` : ""}
              {s.path ? `；文件：${s.path}` : ""}
              {s.fetched_at ? `；获取时间：${new Date(s.fetched_at).toLocaleString("zh-CN")}` : ""}
            </p>
            {s.sections && s.sections.length > 0 && <p className="text-sm text-ink-soft">用到的章节：{s.sections.join("、")}</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}
