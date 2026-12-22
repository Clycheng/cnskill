"use client";

import { useEffect, useState } from "react";
import { api, type Health } from "@/lib/api";

/** 没有配置大模型时提示当前是演示模式；后端连不上时直接说明。 */
export function ModeNotice() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Health>("/api/health").then(setHealth).catch((e: Error) => setError(e.message));
  }, []);

  if (error) {
    return <p className="mb-6 border-l-4 border-cinnabar bg-sheet px-4 py-3">{error}</p>;
  }
  if (!health) return null;
  if (health.llm_mode === "mock") {
    return (
      <p className="mb-6 border-l-4 border-gamboge bg-sheet px-4 py-3">
        现在是演示模式：后端没有配置大模型，生成的 Skill 只用于体验流程。配置 <code className="font-mono text-sm">LLM_BASE_URL</code>、
        <code className="font-mono text-sm">LLM_API_KEY</code>、<code className="font-mono text-sm">LLM_MODEL</code> 后即可正式生成。
      </p>
    );
  }
  return (
    <p className="mb-6 text-sm text-ink-soft">
      当前模型：{health.model}；联网搜索：{health.search_provider === "none" ? "未配置" : health.search_provider}
    </p>
  );
}
