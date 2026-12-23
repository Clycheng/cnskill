"use client";

import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { CopyButton } from "@/components/copy-button";
import { Icon } from "@/components/ui/icons";
import { Notice } from "@/components/ui/notice";
import type { SkillVersionDetail } from "@/lib/api";
import { cn } from "@/lib/utils";

/** 把文件里的相对链接换算成包内路径 */
function resolve(from: string, href: string) {
  const parts = from.split("/").slice(0, -1);
  for (const p of decodeURIComponent(href.split("#")[0]).split("/")) {
    if (p === "..") parts.pop();
    else if (p && p !== ".") parts.push(p);
  }
  return parts.join("/");
}

export function FileBrowser({ slug, version }: { slug: string; version: SkillVersionDetail }) {
  const [current, setCurrent] = useState(version.files.includes("SKILL.md") ? "SKILL.md" : (version.files[0] ?? ""));
  const [loaded, setLoaded] = useState<{ file: string; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!current) return;
    const stop = new AbortController();
    setError(null);
    fetch(`/api/skills/${slug}/versions/${version.version}/files/${current.split("/").map(encodeURIComponent).join("/")}`, { signal: stop.signal })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`文件读取失败（${r.status}），请刷新页面再试`))))
      .then((text) => setLoaded({ file: current, text }))
      .catch((e: Error) => e.name !== "AbortError" && setError(e.message));
    return () => stop.abort();
  }, [slug, version.version, current]);

  const ready = loaded?.file === current ? loaded.text : null;
  const front = /^---\n([\s\S]*?)\n---\n/.exec(ready ?? "");

  return (
    <div className="overflow-hidden rounded-[22px] border border-line bg-card md:grid md:h-[min(46rem,80svh)] md:grid-cols-[15rem_1fr]">
      <nav aria-label="文件" className="bg-bg-2 max-md:border-b max-md:border-line max-md:p-3 md:overflow-y-auto md:border-r md:border-line md:p-3">
        <select aria-label="选择文件" value={current} onChange={(e) => setCurrent(e.target.value)} className="h-11 w-full rounded-xl bg-fill px-3 text-[16px] md:hidden">
          {version.files.map((f) => <option key={f}>{f}</option>)}
        </select>
        <ul className="max-md:hidden">
          {version.files.map((f) => {
            const cut = f.lastIndexOf("/") + 1;
            return (
              <li key={f}>
                <button type="button" title={f} onClick={() => setCurrent(f)} aria-current={f === current || undefined} className={cn("flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[14px]", f === current ? "bg-blue text-white" : "hover:bg-fill")}>
                  <Icon name="doc" className={cn("size-4 shrink-0", f !== current && "text-link")} />
                  <span className="min-w-0">
                    <span className="block truncate">{f.slice(cut)}</span>
                    {cut > 0 && <span className={cn("block truncate text-[12px]", f === current ? "text-white/85" : "text-label-2")}>{f.slice(0, cut - 1)}</span>}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </nav>
      <div className="flex min-w-0 flex-col md:min-h-0">
        <div className="flex min-h-13 items-center justify-between gap-3 border-b border-line px-5 py-1.5">
          <span className="truncate text-[15px] font-medium">{current}</span>
          {ready !== null && <CopyButton text={ready} label="复制全文" />}
        </div>
        <div key={current} className="min-h-0 flex-1 px-5 py-6 sm:px-8 md:overflow-y-auto" tabIndex={0} role="region" aria-label="文件内容">
          {error ? (
            <Notice>{error}</Notice>
          ) : ready === null ? null : /\.(md|markdown)$/i.test(current) ? (
            <div className="doc text-[16px]">
              {front && <pre><code className="whitespace-pre-wrap">{front[1]}</code></pre>}
              <Markdown
                remarkPlugins={[remarkGfm]}
                components={{
                  a({ href = "", children }) {
                    if (/^[a-z][a-z0-9+.-]*:/i.test(href)) return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
                    const target = resolve(current, href);
                    return version.files.includes(target) ? <button type="button" onClick={() => setCurrent(target)} className="text-left text-link hover:underline">{children}</button> : <>{children}</>;
                  },
                }}
              >
                {ready.slice(front?.[0].length ?? 0)}
              </Markdown>
            </div>
          ) : (
            <pre className="whitespace-pre-wrap font-mono text-[14px] [overflow-wrap:anywhere]">{ready}</pre>
          )}
        </div>
      </div>
    </div>
  );
}
