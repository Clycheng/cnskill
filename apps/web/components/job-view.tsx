"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CopyButton } from "@/components/copy-button";
import { SkillIcon } from "@/components/skill-icon";
import { Button, buttonVariants } from "@/components/ui/button";
import { Icon } from "@/components/ui/icons";
import { Textarea } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { api, postJson, type Job, type JobEvent } from "@/lib/api";
import { cn } from "@/lib/utils";

// 流水线的真实先后顺序
const STAGES = [
  { key: "plan", label: "理解需求" },
  { key: "retrieve", label: "获取资料" },
  { key: "parse", label: "整理资料" },
  { key: "distill", label: "提取方法" },
  { key: "build", label: "写成 Skill" },
  { key: "validate", label: "运行测试" },
];

const STATUS_ZH: Record<Job["status"], string> = { queued: "正在排队", running: "正在生成", needs_input: "需要你补充信息", succeeded: "已经做好", failed: "生成失败" };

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

  if (error && !job) return <div className="px-6 py-32"><Notice className="justify-center">{error}</Notice></div>;
  if (!job) return <p className="px-6 py-32 text-center text-label-2">正在读取生成进度</p>;

  const live = job.status === "queued" || job.status === "running";
  const progress = job.status === "succeeded" ? 1 : (job.events.at(-1)?.progress ?? 0);
  const name = job.plan?.name_zh ?? job.requirement;

  return (
    <div className="mx-auto max-w-3xl px-5 pb-24 pt-12 sm:pt-16">
      <header className="text-center">
        <Ring value={progress} status={job.status}>
          {job.status === "succeeded" && job.result ? <SkillIcon slug={job.result.slug} name={name} className="rise size-24 text-[2.8rem]" /> : null}
        </Ring>
        <p className="mt-6 text-[17px] text-label-2" aria-live="polite">{STATUS_ZH[job.status]}</p>
        <h1 className="mt-1 text-[clamp(1.75rem,4.500vw,2.75rem)] tracking-[-0.015em] [overflow-wrap:anywhere]">{name}</h1>
        {job.plan && job.plan.name_zh !== job.requirement && <p className="mx-auto mt-3 max-w-[36em] text-label-2 [overflow-wrap:anywhere]">{job.requirement}</p>}
        <CopyButton text={job.requirement} label="复制需求" className="mt-1" />
      </header>

      {job.status === "needs_input" && <Questions job={job} onDone={setJob} />}
      {job.status === "succeeded" && job.result && <Result job={job} />}
      {job.status === "failed" && (
        <section className="rise mt-8 rounded-[24px] bg-bg-2 p-6 text-center">
          <Notice className="justify-center text-left">{job.error}</Notice>
          <p className="mt-3 text-[15px] text-label-2">你可以换一份资料重新提交，或者稍后再试。</p>
          <div className="mt-5 flex justify-center gap-2">
            <Link href="/new" className={buttonVariants()}>重新提交</Link>
            <CopyButton text={job.error ?? ""} label="复制原因" className="h-11" />
          </div>
        </section>
      )}
      <Steps job={job} live={live} />
    </div>
  );
}

function Ring({ value, status, children }: { value: number; status: Job["status"]; children: React.ReactNode }) {
  const pct = Math.round(value * 100);
  const color = status === "failed" ? "var(--red)" : status === "succeeded" ? "var(--ok)" : status === "needs_input" ? "var(--orange)" : "var(--blue)";
  return (
    <div className="relative mx-auto size-44" role="progressbar" aria-label="生成进度" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <svg viewBox="0 0 100 100" className="size-full -rotate-90">
        <circle cx="50" cy="50" r="45" fill="none" stroke="var(--fill)" strokeWidth="7" />
        <circle cx="50" cy="50" r="45" fill="none" stroke={color} strokeWidth="7" strokeLinecap="round" pathLength={100} strokeDasharray={`${Math.max(pct, 0.01)} 100`} className="transition-[stroke-dasharray,stroke] duration-700 ease-out" />
      </svg>
      <div className="absolute inset-0 grid place-items-center">
        {children || (status === "failed" ? <Icon name="close" className="size-14 text-red" /> : <span className="text-[2.6rem] font-semibold tabular-nums">{pct}%</span>)}
      </div>
    </div>
  );
}

function Steps({ job, live }: { job: Job; live: boolean }) {
  // 每条记录归到它所在的步骤；不认识的步骤名跟着上一条走
  const groups: JobEvent[][] = STAGES.map(() => []);
  let at = 0;
  for (const e of job.events) {
    const i = STAGES.findIndex((s) => s.key === e.stage);
    if (i >= 0) at = i;
    groups[at].push(e);
  }
  const current = job.events.length ? Math.max(...groups.map((g, i) => (g.length ? i : 0))) : -1;
  const log = STAGES.map((s, i) => (groups[i].length ? `${s.label}\n${groups[i].map((e) => `- ${e.message}`).join("\n")}` : "")).filter(Boolean).join("\n\n");

  return (
    <section className="mt-12" aria-labelledby="steps">
      <div className="mb-2 flex min-h-9 items-center justify-between px-1">
        <h2 id="steps" className="text-[1.3rem]">生成过程</h2>
        {log && <CopyButton text={log} label="复制记录" />}
      </div>
      <ol className="overflow-hidden rounded-[24px] bg-bg-2">
        {STAGES.map((s, i) => {
          const done = job.status === "succeeded" || i < current;
          const active = i === current && (live || job.status === "needs_input");
          const failed = i === current && job.status === "failed";
          const events = groups[i];
          const problems = events.filter((e) => e.level !== "info").length;
          return (
            <li key={s.key} aria-current={active ? "step" : undefined} className="border-b border-line/60 last:border-0">
              <details open={active || failed || undefined} className="group">
                <summary className={cn("flex min-h-15 list-none items-center gap-3.5 px-5 py-3 [&::-webkit-details-marker]:hidden", !events.length && "pointer-events-none")} tabIndex={events.length ? undefined : -1}>
                  <span className={cn("grid size-7 shrink-0 place-items-center rounded-full", done ? "bg-ok text-white" : failed ? "bg-red text-bg" : active ? (job.status === "needs_input" ? "bg-orange text-bg" : "bg-blue text-white") : "border-2 border-line")}>
                    {done ? <Icon name="check" className="size-4" strokeWidth={2.6} /> : failed ? <Icon name="close" className="size-4" strokeWidth={2.6} /> : active ? <span className="size-2.5 animate-pulse rounded-full bg-current" /> : null}
                  </span>
                  <span className={cn("shrink-0", active ? "font-semibold" : !done && !failed && "text-label-2")}>{s.label}</span>
                  <span className="min-w-0 flex-1 truncate text-right text-[14px] text-label-2 group-open:invisible">{problems ? `${problems} 条提醒` : events.at(-1)?.message}</span>
                  {events.length > 0 && <Icon name="chevron" className="size-4 shrink-0 text-label-2 transition-transform group-open:rotate-90" />}
                </summary>
                <ul className="space-y-1.5 pb-4 pl-[3.900rem] pr-5 text-[15px]" aria-live={active ? "polite" : undefined}>
                  {events.map((e, k) => (
                    <li key={k} className={cn("[overflow-wrap:anywhere]", e.level === "error" ? "text-red" : e.level === "warning" ? "text-orange" : "text-label-2")}>{e.message}</li>
                  ))}
                </ul>
              </details>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/** 一次只问一个问题。 */
function Questions({ job, onDone }: { job: Job; onDone: (j: Job) => void }) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [index, setIndex] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const question = job.questions[index] ?? "";
  const last = index >= job.questions.length - 1;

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
    <form
      className="rise mt-10 rounded-[28px] bg-card p-6 shadow-pop sm:p-8"
      onSubmit={(e) => {
        e.preventDefault();
        if (last) send(false);
        else setIndex(index + 1);
      }}
    >
      <div key={index} className="rise">
        <div className="flex items-start justify-between gap-3">
          <label htmlFor="answer" className="text-[1.35rem] font-semibold leading-snug">{question}</label>
          <CopyButton text={question} />
        </div>
        <Textarea id="answer" rows={3} autoFocus className="mt-4" value={answers[question] ?? ""} onChange={(e) => setAnswers({ ...answers, [question]: e.target.value })} />
      </div>
      {error && <Notice className="mt-3">{error}</Notice>}
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <Button type="submit" disabled={busy}>{last ? "继续生成" : "下一题"}</Button>
        {index > 0 && <Button type="button" variant="soft" onClick={() => setIndex(index - 1)} disabled={busy}>上一题</Button>}
        <Button type="button" variant="plain" onClick={() => send(true)} disabled={busy}>全部跳过</Button>
        <span className="ml-auto text-[14px] tabular-nums text-label-2">{index + 1}/{job.questions.length}</span>
      </div>
    </form>
  );
}

function Result({ job }: { job: Job }) {
  const s = job.stats;
  const { slug, version } = job.result!;
  const summary = s && `一共读了 ${s.sources} 份资料，找到 ${s.candidates} 条线索${s.rejected_quotes ? `，去掉了 ${s.rejected_quotes} 条和原文对不上的` : ""}。其中 ${s.verified} 个方法通过核对，写成了 ${s.cards} 张能力卡，并准备了 ${s.tests} 道测试题。`;
  return (
    <section className="rise mt-7 text-center">
      <Link href={`/skills/${slug}?v=${version}`} className={buttonVariants({ size: "lg" })}>查看 Skill</Link>
      {summary && (
        <>
          <p className="mx-auto mt-6 max-w-[36em] text-balance text-label-2">{summary}</p>
          <CopyButton text={summary} />
        </>
      )}
    </section>
  );
}
