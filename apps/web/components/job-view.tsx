"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { api, postJson, type Job, type JobEvent } from "@/lib/api";
import { cn } from "@/lib/utils";

// 流水线的真实先后顺序
const STAGES = [
  { key: "plan", label: "拆解需求" },
  { key: "retrieve", label: "获取资料" },
  { key: "parse", label: "切分资料" },
  { key: "distill", label: "蒸馏方法" },
  { key: "build", label: "生成 Skill" },
  { key: "validate", label: "校验测试" },
];

const STATUS_ZH: Record<Job["status"], string> = {
  queued: "排队中",
  running: "生成中",
  needs_input: "需要你补充信息",
  succeeded: "已完成",
  failed: "失败",
};

export function JobView({ id }: { id: string }) {
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => api<Job>(`/api/jobs/${id}`).then(setJob).catch((e: Error) => setError(e.message)), [id]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // 运行中用 SSE 接收进度；连接断开就退回轮询
  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return;
    const source = new EventSource(`/api/jobs/${id}/events`);
    // 服务端每次连接都从第一条事件开始发送，这里整体替换，避免重复
    const received: JobEvent[] = [];
    let timer: ReturnType<typeof setInterval> | undefined;
    source.addEventListener("progress", (e) => {
      received.push(JSON.parse((e as MessageEvent).data) as JobEvent);
      setJob((prev) => (prev ? { ...prev, events: [...received] } : prev));
    });
    source.addEventListener("status", () => {
      source.close();
      refresh();
    });
    source.onerror = () => {
      source.close();
      timer ??= setInterval(refresh, 2000);
    };
    return () => {
      source.close();
      if (timer) clearInterval(timer);
    };
  }, [id, job?.status, refresh]); // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <p role="alert" className="mt-8 border-l-4 border-cinnabar bg-sheet px-4 py-3">{error}</p>;
  if (!job) return <p className="mt-8 text-ink-soft">正在读取任务……</p>;

  const latest = job.events.at(-1);
  const reached = new Set(job.events.map((e) => e.stage));
  const currentIdx = Math.max(...STAGES.map((s, i) => (reached.has(s.key) ? i : -1)));

  return (
    <div className="pt-6">
      <p className="text-sm text-ink-soft">
        <Link href="/">重新写一个需求</Link>
      </p>
      <h1 className="mt-2 font-serif text-3xl font-semibold leading-snug">{job.plan?.name_zh ?? job.requirement}</h1>
      <p className="mt-1 text-ink-soft">需求：{job.requirement}</p>
      <p className="mt-3">
        <Badge tone={job.status === "succeeded" ? "pass" : job.status === "failed" ? "fail" : job.status === "needs_input" ? "warn" : "neutral"}>{STATUS_ZH[job.status]}</Badge>
      </p>

      <ol className="mt-8 grid grid-cols-2 gap-y-4 sm:grid-cols-6" aria-label="生成步骤">
        {STAGES.map((s, i) => {
          const done = i < currentIdx || job.status === "succeeded";
          const active = i === currentIdx && ["queued", "running"].includes(job.status);
          return (
            <li key={s.key} className="flex items-center gap-2" aria-current={active ? "step" : undefined}>
              <span
                className={cn(
                  "grid size-9 shrink-0 place-items-center border-2 font-serif text-lg",
                  done ? "border-azure bg-azure text-paper" : active ? "border-azure bg-sheet text-azure" : "border-grid bg-sheet text-ink-soft",
                )}
              >
                {i + 1}
              </span>
              <span className={cn(active ? "font-semibold" : done ? "text-ink" : "text-ink-soft")}>{s.label}</span>
            </li>
          );
        })}
      </ol>
      {latest && ["queued", "running"].includes(job.status) && (
        <div className="mt-6 h-2 w-full bg-grid-faint" role="progressbar" aria-valuenow={Math.round(latest.progress * 100)} aria-valuemin={0} aria-valuemax={100}>
          <div className="h-2 bg-azure transition-[width] duration-500" style={{ width: `${Math.round(latest.progress * 100)}%` }} />
        </div>
      )}

      {job.status === "needs_input" && <Questions job={job} onDone={setJob} />}
      {job.status === "succeeded" && job.result && <Result job={job} />}
      {job.status === "failed" && <Failed job={job} />}

      <section className="mt-10 border-t-2 border-ink pt-6">
        <h2 className="mb-3 font-serif text-xl font-semibold">过程记录</h2>
        {job.events.length === 0 ? (
          <p className="text-ink-soft">还没有开始，正在排队。</p>
        ) : (
          <ul className="space-y-1.5 text-[0.95rem]" aria-live="polite">
            {job.events.map((e, i) => (
              <li key={i} className={cn("border-l-4 pl-3", e.level === "error" ? "border-cinnabar" : e.level === "warning" ? "border-gamboge" : "border-grid")}>
                {e.message}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function Questions({ job, onDone }: { job: Job; onDone: (j: Job) => void }) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function send(skip: boolean) {
    setBusy(true);
    setError(null);
    try {
      onDone(await postJson<Job>(`/api/jobs/${job.id}/answers`, { answers, skip }));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <section className="mt-8 border-l-4 border-gamboge bg-sheet p-5">
      <h2 className="font-serif text-xl font-semibold">还差一点信息</h2>
      <p className="mt-1 text-ink-soft">回答下面的问题，生成的 Skill 会更贴合你的场景。也可以跳过，按常见情况生成。</p>
      {job.questions.map((q, i) => (
        <div key={q} className="mt-4">
          <label htmlFor={`q${i}`} className="mb-1 block font-medium">
            {q}
          </label>
          <Textarea id={`q${i}`} rows={2} value={answers[q] ?? ""} onChange={(e) => setAnswers({ ...answers, [q]: e.target.value })} />
        </div>
      ))}
      {error && <p role="alert" className="mt-3 text-cinnabar">{error}</p>}
      <div className="mt-4 flex gap-3">
        <Button onClick={() => send(false)} disabled={busy}>提交并继续生成</Button>
        <Button variant="ghost" onClick={() => send(true)} disabled={busy}>跳过，直接生成</Button>
      </div>
    </section>
  );
}

function Result({ job }: { job: Job }) {
  const s = job.stats;
  const { slug, version } = job.result!;
  return (
    <section className="mt-8 border-l-4 border-jade bg-sheet p-5">
      <h2 className="font-serif text-xl font-semibold">生成完成</h2>
      {s && (
        <p className="mt-2">
          读了 {s.sources} 份资料（{s.chunks_used}/{s.chunks_total} 块），抽出 {s.candidates} 条候选，其中 {s.rejected_quotes} 条引文对不上原文被淘汰；{s.verified} 个方法通过三重验证，写成 {s.cards} 张能力卡，设计了 {s.tests} 个测试。
        </p>
      )}
      <Button asChild className="mt-4">
        <Link href={`/skills/${slug}?v=${version}`} className="text-paper no-underline">
          查看 Skill 和校验结果
        </Link>
      </Button>
    </section>
  );
}

function Failed({ job }: { job: Job }) {
  return (
    <section className="mt-8 border-l-4 border-cinnabar bg-sheet p-5">
      <h2 className="font-serif text-xl font-semibold">生成失败</h2>
      <p className="mt-2">{job.error}</p>
      <p className="mt-2 text-sm text-ink-soft">常见原因：模型服务不可用、资料无法读取。可以换一份资料或稍后重试。</p>
      <Button asChild variant="outline" className="mt-4">
        <Link href="/" className="text-ink no-underline">重新提交</Link>
      </Button>
    </section>
  );
}
