"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Icon } from "@/components/ui/icons";
import { Textarea } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { api, postJson, type Health, type Job } from "@/lib/api";
import { cn } from "@/lib/utils";

const EXAMPLES = ["整理会议纪要，列出待办和负责人", "按固定步骤做项目复盘", "根据日志排查程序报错"];
const ACCEPT = ".pdf,.epub,.docx,.txt,.md,.markdown,.html,.htm,.srt,.vtt,.mp3,.m4a,.wav,.ogg,.flac,.mp4,.mov,.webm,.mkv";
const TYPES = new Set(ACCEPT.split(","));
const size = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.ceil(n / 1024)} KB`);
const tool = "inline-flex h-11 items-center gap-1.5 rounded-full px-3 text-[15px] transition-colors sm:px-4";

export function GenerateForm() {
  const router = useRouter();
  const [requirement, setRequirement] = useState("");
  const [urls, setUrls] = useState("");
  const [showUrls, setShowUrls] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [useSearch, setUseSearch] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    api<Health>("/api/health").then(setHealth).catch((e: Error) => setError(e.message));
  }, []);

  function add(list: FileList | null) {
    const incoming = Array.from(list ?? []);
    const bad = incoming.filter((f) => !TYPES.has(`.${f.name.split(".").pop()?.toLowerCase()}`));
    setError(bad.length ? `不支持这种文件：${bad.map((f) => f.name).join("、")}` : null);
    setFiles((prev) => [...prev, ...incoming.filter((f) => !bad.includes(f) && !prev.some((p) => p.name === f.name && p.size === f.size))]);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError(null);
    if (requirement.trim().length < 2) {
      setError("请先写下你的需求，至少两个字。");
      box.current?.focus();
      return;
    }
    try {
      const uploadIds: string[] = [];
      for (const [i, file] of files.entries()) {
        setBusy(`正在上传 ${i + 1}/${files.length}`);
        const form = new FormData();
        form.append("file", file);
        uploadIds.push((await api<{ id: string }>("/api/uploads", { method: "POST", body: form })).id);
      }
      setBusy("正在创建任务");
      const job = await postJson<Job>("/api/jobs", { requirement: requirement.trim(), upload_ids: uploadIds, urls: urls.split(/\s+/).filter(Boolean), use_search: useSearch });
      router.push(`/jobs/${job.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(null);
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto max-w-3xl">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node) && setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          add(e.dataTransfer.files);
        }}
        className={cn("rounded-[28px] bg-card shadow-pop transition-shadow focus-within:shadow-[0_0_0_2px_var(--blue),var(--shadow)]", dragging && "shadow-[0_0_0_4px_var(--blue),var(--shadow)]")}
      >
        <label htmlFor="requirement" className="sr-only">你的需求</label>
        <textarea
          ref={box}
          id="requirement"
          rows={3}
          maxLength={2000}
          value={requirement}
          onChange={(e) => setRequirement(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.nativeEvent.isComposing && e.currentTarget.form?.requestSubmit()}
          placeholder="例如：核对发票的抬头、税号和金额，找出重复报销的发票"
          className="field-sizing-content block max-h-80 min-h-32 w-full resize-none bg-transparent px-6 pb-2 pt-6 text-[19px] leading-relaxed outline-none placeholder:text-label-2"
        />
        {files.length > 0 && (
          <ul className="flex flex-wrap gap-2 px-5 pb-2" aria-label="已选资料">
            {files.map((f) => (
              <li key={`${f.name}${f.size}`} className="rise flex max-w-full items-center gap-2 rounded-xl bg-fill pl-3 text-[14px]">
                <Icon name="doc" className="size-4 shrink-0 text-link" />
                <span className="truncate">{f.name}</span>
                <span className="shrink-0 text-label-2">{size(f.size)}</span>
                <button type="button" aria-label={`移除 ${f.name}`} onClick={() => setFiles((all) => all.filter((x) => x !== f))} className="grid size-10 shrink-0 place-items-center rounded-xl text-label-2 hover:text-label">
                  <Icon name="close" className="size-4" />
                </button>
              </li>
            ))}
          </ul>
        )}
        {showUrls && (
          <div className="rise px-5 pb-2">
            <label htmlFor="urls" className="mb-1.5 block text-[14px] text-label-2">网址，每行一个</label>
            <Textarea id="urls" rows={3} autoFocus value={urls} onChange={(e) => setUrls(e.target.value)} placeholder="https://" className="bg-transparent text-[15px]" />
          </div>
        )}
        <div className="flex items-center gap-1 p-3">
          <input ref={picker} type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
          <button type="button" onClick={() => picker.current?.click()} className={cn(tool, "hover:bg-fill")}>
            <Icon name="plus" />文件
          </button>
          <button type="button" aria-expanded={showUrls} onClick={() => setShowUrls(!showUrls)} className={cn(tool, showUrls || urls.trim() ? "bg-blue/12 text-link" : "hover:bg-fill")}>
            <Icon name="link" />网址
          </button>
          <button type="button" aria-pressed={useSearch} onClick={() => setUseSearch(!useSearch)} className={cn(tool, useSearch ? "bg-blue/12 text-link" : "hover:bg-fill")}>
            <Icon name="globe" />联网
          </button>
          <span className="ml-auto text-[14px] text-label-2 max-sm:sr-only" aria-live="polite">{busy}</span>
          <button type="submit" disabled={busy !== null} aria-label="开始生成" className="ml-auto grid size-11 shrink-0 place-items-center rounded-full bg-blue text-white transition hover:bg-blue-hover active:scale-90 disabled:opacity-50 sm:ml-2">
            <Icon name="up" className={cn("size-6", busy && "animate-pulse")} />
          </button>
        </div>
      </div>

      {error && <Notice className="mt-4 px-3">{error}</Notice>}
      <div className="mt-5 flex flex-wrap justify-center gap-2" aria-label="示例需求">
        {EXAMPLES.map((ex) => (
          <button key={ex} type="button" onClick={() => { setRequirement(ex); box.current?.focus(); }} className="min-h-11 rounded-full bg-fill px-4 text-[15px] transition-colors hover:bg-fill-2 active:scale-[0.97]">
            {ex}
          </button>
        ))}
      </div>
      <div className="mx-auto mt-8 max-w-[38em] space-y-2 text-center text-[14px] text-balance text-label-2">
        <p>没有资料也可以生成，系统会自己找公开的书和文章，找不到时会告诉你。单个文档最大 25MB，单个音频或视频最大 300MB。</p>
        <p>你的资料会发给大模型处理，做好的 Skill 会公开显示在技能库里，所以请不要上传机密或隐私内容。</p>
        {health?.llm_mode === "mock" && <p className="font-medium text-orange">现在是演示模式，没有接入大模型，生成的内容只能用来体验流程。</p>}
        {health?.llm_mode === "llm" && <p>当前模型：{health.model}</p>}
      </div>
    </form>
  );
}
