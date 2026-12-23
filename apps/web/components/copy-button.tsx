"use client";

import { useEffect, useRef, useState } from "react";
import { Icon } from "@/components/ui/icons";
import { cn } from "@/lib/utils";

async function write(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // 非 HTTPS 或旧浏览器没有剪贴板接口
    const box = document.createElement("textarea");
    box.value = text;
    box.style.cssText = "position:fixed;opacity:0";
    document.body.append(box);
    box.select();
    const ok = document.execCommand("copy");
    box.remove();
    if (!ok) throw new Error("copy failed");
  }
}

/** 每块内容都带一个。text 可以是函数，点的时候才取。 */
export function CopyButton({ text, label = "复制", className }: { text: string | (() => string); label?: string; className?: string }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  async function copy() {
    clearTimeout(timer.current);
    try {
      await write(typeof text === "function" ? text() : text);
      setState("done");
    } catch {
      setState("failed");
    }
    timer.current = setTimeout(() => setState("idle"), 1600);
  }

  return (
    <button type="button" onClick={copy} className={cn("inline-flex h-9 shrink-0 items-center gap-1 rounded-full px-3 text-[14px] text-link transition hover:bg-fill active:scale-95", state === "done" && "text-green", state === "failed" && "text-red", className)}>
      <Icon name={state === "done" ? "check" : state === "failed" ? "close" : "copy"} className="size-4" />
      <span aria-live="polite">{state === "done" ? "已复制" : state === "failed" ? "复制失败" : label}</span>
    </button>
  );
}
