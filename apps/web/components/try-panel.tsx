"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { CopyButton } from "@/components/copy-button";
import { useSession } from "@/components/session";
import { Icon } from "@/components/ui/icons";
import { Notice } from "@/components/ui/notice";
import { postJson } from "@/lib/api";
import { loginHref } from "@/lib/draft";

interface Turn {
  ask: string;
  answer?: string;
  error?: string;
}

export function TryPanel({ id, version }: { id: string; version: string }) {
  const [input, setInput] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const box = useRef<HTMLTextAreaElement>(null);
  const { me, refresh } = useSession();
  const router = useRouter();
  const key = `cnskill:try:${id}`; // 去登录之前写的内容，回来放回输入框
  useEffect(() => {
    const saved = sessionStorage.getItem(key);
    if (saved) setInput(saved);
    if (saved && me) sessionStorage.removeItem(key);
  }, [key, me]);
  const busy = turns.some((t) => t.answer === undefined && t.error === undefined);

  async function run(e: React.FormEvent) {
    e.preventDefault();
    const ask = input.trim();
    if (!ask || busy) return;
    if (me === null) {
      sessionStorage.setItem(key, ask);
      router.push(loginHref(`/skills/${id}?tab=try`));
      return;
    }
    setInput("");
    setTurns((all) => [...all, { ask }]);
    let end: Partial<Turn>;
    try {
      end = { answer: (await postJson<{ output: string }>(`/api/skills/${id}/try`, { input: ask, version })).output };
    } catch (err) {
      end = { error: (err as Error).message };
      setInput(ask); // 没发成功，内容还给用户
    }
    setTurns((all) => all.map((t, i) => (i === all.length - 1 ? { ...t, ...end } : t)));
    refresh();
    box.current?.focus();
  }

  return (
    <div className="mx-auto max-w-2xl">
      {turns.length === 0 && (
        <div className="py-12 text-center">
          <h3 className="text-[1.5rem]">交给它一个任务试试</h3>
          <p className="mx-auto mt-2 max-w-[30em] text-label-2">每次提问都会单独回答，不会参考前面的对话。Skill 里的工具在这里不会真正运行。{me && `你还能试用 ${me.free.try + me.credits.try} 次。`}</p>
        </div>
      )}
      <ol className="space-y-6 pb-6" aria-live="polite">
        {turns.map((t, i) => (
          <li key={i} className="space-y-2">
            <div className="rise flex flex-col items-end">
              <p className="max-w-[85%] whitespace-pre-wrap rounded-[22px] rounded-br-md bg-blue px-4 py-2.5 text-white [overflow-wrap:anywhere]">{t.ask}</p>
              <CopyButton text={t.ask} />
            </div>
            {t.error ? (
              <Notice>{t.error}</Notice>
            ) : t.answer === undefined ? (
              <p className="typing inline-flex gap-1.5 rounded-[22px] rounded-bl-md bg-fill px-5 py-4" aria-label="正在回答">
                {[0, 1, 2].map((k) => <i key={k} className="size-2 rounded-full bg-label-2" />)}
              </p>
            ) : (
              <div className="rise">
                <p className="w-fit max-w-[92%] whitespace-pre-wrap rounded-[22px] rounded-bl-md bg-fill px-4 py-2.5 [overflow-wrap:anywhere]">{t.answer}</p>
                <CopyButton text={t.answer} />
              </div>
            )}
          </li>
        ))}
      </ol>
      <form onSubmit={run} className="flex items-end gap-2 rounded-[26px] border border-line bg-card p-1.5 focus-within:border-blue">
        <label htmlFor="try-input" className="sr-only">你的任务</label>
        <textarea
          ref={box}
          id="try-input"
          rows={1}
          maxLength={4000}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
          placeholder="写下任务，并贴上材料"
          className="field-sizing-content max-h-60 min-h-11 flex-1 resize-none bg-transparent px-4 py-2 outline-none placeholder:text-label-2"
        />
        <button type="submit" disabled={busy || !input.trim()} aria-label="发送" className="grid size-11 shrink-0 place-items-center rounded-full bg-blue text-white transition active:scale-90 disabled:opacity-35">
          <Icon name="up" className="size-6" />
        </button>
      </form>
    </div>
  );
}
