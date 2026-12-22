"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { api, postJson, type Job } from "@/lib/api";

const EXAMPLES = ["帮我做一个发票核对 Skill", "把《项目复盘方法》蒸馏成一个项目复盘 Skill", "生成一个本地日志诊断 Skill"];
const ACCEPT = ".pdf,.epub,.docx,.txt,.md,.markdown,.html,.htm";

export function GenerateForm() {
  const router = useRouter();
  const [requirement, setRequirement] = useState("");
  const [urls, setUrls] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [useSearch, setUseSearch] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (requirement.trim().length < 2) {
      setError("先写下你的需求，至少两个字。");
      return;
    }
    try {
      const uploadIds: string[] = [];
      for (const [i, file] of files.entries()) {
        setBusy(`正在上传资料 ${i + 1}/${files.length}`);
        const form = new FormData();
        form.append("file", file);
        const res = await api<{ id: string }>("/api/uploads", { method: "POST", body: form });
        uploadIds.push(res.id);
      }
      setBusy("正在创建任务");
      const job = await postJson<Job>("/api/jobs", {
        requirement: requirement.trim(),
        upload_ids: uploadIds,
        urls: urls.split(/\s+/).filter(Boolean),
        use_search: useSearch,
      });
      router.push(`/jobs/${job.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(null);
    }
  }

  return (
    <form onSubmit={submit} className="border-t-2 border-ink pt-8" aria-describedby={error ? "form-error" : undefined}>
      <label htmlFor="requirement" className="mb-2 block font-serif text-2xl font-semibold">
        你的需求
      </label>
      <Textarea
        id="requirement"
        rows={4}
        maxLength={2000}
        value={requirement}
        onChange={(e) => setRequirement(e.target.value)}
        placeholder="例如：帮我做一个发票核对 Skill，检查抬头、税号、金额和重复报销"
        className="text-lg"
      />
      <div className="mt-3 flex flex-wrap gap-2" aria-label="示例需求">
        {EXAMPLES.map((ex) => (
          <button key={ex} type="button" onClick={() => setRequirement(ex)} className="cursor-pointer border border-grid bg-sheet px-3 py-1 text-sm text-ink-soft hover:border-azure hover:text-azure">
            {ex}
          </button>
        ))}
      </div>

      <fieldset className="mt-8 grid gap-6 sm:grid-cols-2">
        <legend className="mb-3 font-serif text-xl font-semibold">资料（可选）</legend>
        <div>
          <p className="mb-2 text-sm text-ink-soft">上传电子书或文档：PDF、EPUB、DOCX、TXT、Markdown、HTML，每个不超过 25MB。</p>
          <input ref={fileInput} type="file" multiple accept={ACCEPT} className="sr-only" id="files" onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
          <Button type="button" variant="outline" onClick={() => fileInput.current?.click()}>
            选择文件
          </Button>
          {files.length > 0 && (
            <ul className="mt-2 text-sm">
              {files.map((f) => (
                <li key={f.name}>
                  {f.name}（{Math.ceil(f.size / 1024)} KB）
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <label htmlFor="urls" className="mb-2 block text-sm text-ink-soft">
            资料网址，每行一个（公开文档、规范、教程等）
          </label>
          <Textarea id="urls" rows={3} value={urls} onChange={(e) => setUrls(e.target.value)} placeholder="https://..." className="font-mono text-sm" />
        </div>
        <label className="flex cursor-pointer items-center gap-2 sm:col-span-2">
          <input type="checkbox" checked={useSearch} onChange={(e) => setUseSearch(e.target.checked)} className="size-4 accent-azure" />
          联网搜索更多公开资料
        </label>
      </fieldset>
      <p className="mt-4 text-sm text-ink-soft">什么资料都不给时，会整理模型已有的知识，并在结果里标明“未核对外部来源”。</p>
      <p className="mt-2 text-sm text-ink-soft">生成的 Skill 会公开显示在技能库，资料内容会发给大模型处理。请不要上传机密或个人隐私资料。</p>

      {error && (
        <p id="form-error" role="alert" className="mt-4 border-l-4 border-cinnabar bg-sheet px-4 py-2">
          {error}
        </p>
      )}
      <Button type="submit" size="lg" className="mt-6" disabled={busy !== null}>
        {busy ?? "开始生成"}
      </Button>
    </form>
  );
}
