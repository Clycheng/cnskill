"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Mark } from "@/components/logo";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { postJson, type Me } from "@/lib/api";
import { markDraftReady, peekDraft, safeNext } from "@/lib/draft";
import { cn } from "@/lib/utils";

const SENT = "cnskill:login"; // 去邮箱看验证码时页面可能被刷新，回来仍停在填验证码这一步
const LENGTH = 6;

export function LoginPage() {
  const router = useRouter();
  const { me, error: sessionError, setMe } = useSession();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [resendAt, setResendAt] = useState(0);
  const [now, setNow] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const emailBox = useRef<HTMLInputElement>(null);
  const codeBox = useRef<HTMLInputElement>(null);
  const wait = Math.max(0, Math.ceil((resendAt - now) / 1000));

  useEffect(() => {
    if (safeNext(new URLSearchParams(location.search).get("next")) === "/new") setPending(peekDraft()?.requirement.trim() || null);
    try {
      const saved = JSON.parse(sessionStorage.getItem(SENT) ?? "null");
      if (saved && Date.now() - saved.at < 10 * 60 * 1000) {
        setEmail(saved.email);
        setSent(true);
        setResendAt(saved.at + 60_000);
      }
    } catch {
      // 没有存过
    }
  }, []);

  // 已经登录（包括刚刚登录成功）就回到原来的页面
  useEffect(() => {
    if (me) router.replace(safeNext(new URLSearchParams(location.search).get("next")));
  }, [me, router]);

  useEffect(() => {
    (sent ? codeBox : emailBox).current?.focus();
  }, [sent, me]);

  useEffect(() => {
    if (!sent) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [sent, resendAt]);

  async function send() {
    setBusy(true);
    setError(null);
    try {
      await postJson("/api/auth/code", { email });
      const at = Date.now();
      try {
        sessionStorage.setItem(SENT, JSON.stringify({ email, at }));
      } catch {
        // 存不了也不影响登录
      }
      setCode("");
      setSent(true);
      setResendAt(at + 60_000);
      codeBox.current?.focus();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  async function login(value: string) {
    setBusy(true);
    setError(null);
    try {
      const user = await postJson<Me>("/api/auth/login", { email, code: value });
      sessionStorage.removeItem(SENT);
      markDraftReady();
      setMe(user);
    } catch (e) {
      setError((e as Error).message);
      setCode("");
      setBusy(false);
      setTimeout(() => codeBox.current?.focus(), 0);
    }
  }

  function type(value: string) {
    const digits = value.replace(/\D/g, "").slice(0, LENGTH);
    setCode(digits);
    if (digits.length === LENGTH && !busy) login(digits);
  }

  function changeEmail() {
    sessionStorage.removeItem(SENT);
    setSent(false);
    setCode("");
    setError(null);
  }

  const notice = error ?? sessionError;
  return (
    <div className="grid min-h-[calc(100svh-3.25rem)] max-md:grid-rows-[auto_1fr] md:grid-cols-2">
      <section aria-hidden={!pending} className={cn("relative flex flex-col overflow-hidden bg-blue text-white max-md:min-h-40 max-md:justify-end", !pending && "max-md:hidden")}>
        <div className="grid flex-1 place-items-center max-md:absolute max-md:-right-8 max-md:-top-4">
          <Mark open={sent} spine="currentColor" className="w-[min(58%,22rem)] max-md:w-48 max-md:opacity-25" />
        </div>
        {pending ? (
          <div className="relative p-6 md:p-10">
            <p className="text-[15px]">登录后马上开始生成</p>
            <p className="mt-1 line-clamp-3 text-[clamp(1.3rem,2.4vw,1.9rem)] font-semibold leading-snug [overflow-wrap:anywhere]">{pending}</p>
          </div>
        ) : (
          <p className="p-10 text-[clamp(1.3rem,2.4vw,1.9rem)] font-semibold leading-snug">把书里的方法，教给 AI</p>
        )}
      </section>

      <section className="flex flex-col justify-center px-6 py-12 sm:px-12 max-md:justify-start">
        <div className="mx-auto w-full max-w-sm">
          {!pending && <Mark open={sent} className="mb-6 -ml-1.5 size-16 text-link md:hidden" />}
          {sent ? (
            <form key="code" className="rise" onSubmit={(e) => { e.preventDefault(); if (code.length === LENGTH && !busy) login(code); }}>
              <h1 className="text-[2.2rem] tracking-[-0.02em]">输入验证码</h1>
              <p className="mt-3 text-label-2 [overflow-wrap:anywhere]">
                已发到 <span className="font-medium text-label">{email}</span>，10 分钟内有效。没看到的话，请找一下垃圾箱。
              </p>
              <label htmlFor="code" className="sr-only">6 位验证码</label>
              <div className="group relative mt-8 grid grid-cols-6 gap-2">
                <input
                  ref={codeBox}
                  id="code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  value={code}
                  readOnly={busy}
                  aria-invalid={error !== null}
                  onChange={(e) => type(e.target.value)}
                  className="absolute inset-0 z-10 size-full cursor-text opacity-0"
                />
                {Array.from({ length: LENGTH }, (_, i) => (
                  <span
                    key={i}
                    aria-hidden
                    className={cn(
                      "grid h-15 place-items-center rounded-2xl bg-fill text-[1.7rem] font-semibold tabular-nums transition-shadow",
                      i === Math.min(code.length, LENGTH - 1) && "group-focus-within:shadow-[inset_0_0_0_2px_var(--blue)]",
                      error && "shadow-[inset_0_0_0_2px_var(--red)]",
                    )}
                  >
                    {code[i]}
                  </span>
                ))}
              </div>
              <p className="mt-4 min-h-6 text-[15px] text-label-2" aria-live="polite">{busy ? "正在登录" : ""}</p>
              {notice && <Notice>{notice}</Notice>}
              <div className="-ml-4 mt-4 flex flex-wrap">
                <Button type="button" variant="plain" disabled={busy || wait > 0} onClick={send}>{wait > 0 ? `${wait} 秒后可以重发` : "重新发送"}</Button>
                <Button type="button" variant="plain" disabled={busy} onClick={changeEmail}>换个邮箱</Button>
              </div>
            </form>
          ) : (
            <form key="email" className="rise" onSubmit={(e) => { e.preventDefault(); if (!busy) send(); }}>
              <h1 className="text-[2.2rem] tracking-[-0.02em]">登录 CNskill</h1>
              <p className="mt-3 text-label-2">填邮箱，收一个验证码就能登录。没有账号会自动创建，不用设密码。</p>
              <label htmlFor="email" className="mt-8 block text-[15px] font-medium">邮箱</label>
              <Input ref={emailBox} id="email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@example.com" className="mt-2 h-14 text-[17px]" />
              {notice && <Notice className="mt-4">{notice}</Notice>}
              <Button type="submit" size="lg" disabled={busy} className="mt-5 h-14 w-full">{busy ? "正在发送" : "获取验证码"}</Button>
            </form>
          )}
        </div>
      </section>
    </div>
  );
}
