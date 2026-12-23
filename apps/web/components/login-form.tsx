"use client";

import { useEffect, useRef, useState } from "react";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { postJson, type Me } from "@/lib/api";

/** 邮箱验证码登录。第一次登录会自动建账号。 */
export function LoginForm({ title = "登录 CNskill", onDone }: { title?: string; onDone?: () => void }) {
  const { setMe } = useSession();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [wait, setWait] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const codeBox = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (wait <= 0) return;
    const t = setTimeout(() => setWait(wait - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  async function send() {
    setBusy(true);
    setError(null);
    try {
      await postJson("/api/auth/code", { email });
      setSent(true);
      setWait(60);
      setCode("");
      setTimeout(() => codeBox.current?.focus(), 0);
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  async function login() {
    setBusy(true);
    setError(null);
    try {
      setMe(await postJson<Me>("/api/auth/login", { email, code }));
      onDone?.();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy) (sent ? login : send)();
      }}
      className="rise mx-auto w-full max-w-md rounded-[28px] bg-card p-6 shadow-pop sm:p-8"
    >
      <h2 className="text-[1.6rem]">{title}</h2>
      <p className="mt-1 text-[15px] text-label-2">用邮箱收验证码登录，不用设密码。第一次登录会自动建账号，登录后每天可以免费生成。</p>
      <label htmlFor="email" className="mt-5 block text-[14px] text-label-2">邮箱</label>
      <Input id="email" type="email" required autoComplete="email" value={email} readOnly={sent} onChange={(e) => setEmail(e.target.value)} className="mt-1.5" />
      {sent && (
        <div className="rise">
          <label htmlFor="code" className="mt-4 block text-[14px] text-label-2">6 位验证码，10 分钟内有效</label>
          <Input ref={codeBox} id="code" required inputMode="numeric" autoComplete="one-time-code" pattern="\s*[0-9]{6}\s*" title="6 位数字" value={code} onChange={(e) => setCode(e.target.value)} className="mt-1.5 text-[20px] tracking-[0.3em]" />
        </div>
      )}
      {error && <Notice className="mt-4">{error}</Notice>}
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <Button type="submit" disabled={busy}>{sent ? "登录" : busy ? "正在发送" : "获取验证码"}</Button>
        {sent && <Button type="button" variant="plain" disabled={busy || wait > 0} onClick={send}>{wait > 0 ? `${wait} 秒后可重发` : "重新发送"}</Button>}
        {sent && <Button type="button" variant="plain" disabled={busy} onClick={() => { setSent(false); setError(null); }}>换个邮箱</Button>}
      </div>
    </form>
  );
}

/** 需要登录的页面：没登录就在原地显示登录框。 */
export function RequireLogin({ title, children }: { title: string; children: React.ReactNode }) {
  const { me, error } = useSession();
  if (me) return <>{children}</>;
  return (
    <div className="px-5 py-20">
      {me === undefined ? <p className="text-center text-label-2">正在读取账号</p> : error ? <Notice className="justify-center">{error}</Notice> : <LoginForm title={title} />}
    </div>
  );
}
