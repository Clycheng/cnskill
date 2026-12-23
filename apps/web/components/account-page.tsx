"use client";

import { useCallback, useEffect, useState } from "react";
import { CopyButton } from "@/components/copy-button";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { api, del, postJson, type Health, type Me, type RedeemCodeInfo } from "@/lib/api";

const day = (iso: string) => new Date(iso).toLocaleDateString("zh-CN");
const size = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.ceil(n / 1024)} KB`);
const row = "flex min-h-14 items-center gap-3 border-b border-line/60 px-5 py-2 last:border-0";

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="mt-12">
      <h2 className="text-[1.4rem]">{title}</h2>
      {hint && <p className="mt-1 text-[15px] text-label-2">{hint}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

export function AccountPage() {
  const me = useSession().me!;
  return (
    <div className="mx-auto max-w-2xl px-5 pb-24 pt-12 sm:pt-16">
      <h1 className="text-[clamp(2.1rem,5vw,3.2rem)] tracking-[-0.02em]">账号</h1>
      <p className="mt-2 text-label-2 [overflow-wrap:anywhere]">{me.email}</p>
      <dl className="mt-8 grid grid-cols-2 gap-3">
        {[["生成", me.free.job, me.credits.job], ["试用", me.free.try, me.credits.try]].map(([label, free, paid]) => (
          <div key={label} className="rounded-[20px] bg-bg-2 p-5">
            <dt className="text-[15px] text-label-2">还能{label}几次</dt>
            <dd className="mt-1 text-[2.6rem] font-semibold leading-none tabular-nums">{Number(free) + Number(paid)}</dd>
            <dd className="mt-2 text-[14px] text-label-2">今天免费 {free} 次，充值剩余 {paid} 次</dd>
          </div>
        ))}
      </dl>
      <TopUp />
      <Redeem />
      <Materials />
      {me.is_admin && <Codes />}
      <Leave email={me.email} />
    </div>
  );
}

/** 用支付宝或微信充值。付完款回到这里，自动查一次到账结果。 */
function TopUp() {
  const { refresh } = useSession();
  const [health, setHealth] = useState<Health | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    api<Health>("/api/health").then(setHealth).catch((e: Error) => setError(e.message));
    const id = new URLSearchParams(location.search).get("order");
    if (!id) return;
    let stop = false;
    (async () => {
      setNote("正在确认付款结果");
      for (let i = 0; i < 10 && !stop; i++) {
        try {
          const order = await api<{ status: string; jobs: number; tries: number }>(`/api/orders/${encodeURIComponent(id)}`);
          if (order.status !== "pending") {
            setNote(order.status === "paid" ? `充值成功，增加了 ${order.jobs} 次生成和 ${order.tries} 次试用。` : "这笔订单已经退款。");
            history.replaceState(null, "", "/account");
            await refresh();
            return;
          }
        } catch (e) {
          setNote(null);
          setError((e as Error).message);
          return;
        }
        await new Promise((r) => setTimeout(r, 2000));
      }
      if (!stop) setNote("还没有收到付款结果。如果你已经付款，请过几分钟刷新这个页面。");
    })();
    return () => {
      stop = true;
    };
  }, [refresh]);

  async function pay(pack: string) {
    setBusy(true);
    setError(null);
    try {
      location.href = (await postJson<{ url: string }>("/api/orders", { pack })).url;
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  if (health && !health.packs.length && !note && !error) return null;
  return (
    <Section title="充值" hint="按成本价收，包含模型费和支付手续费。次数不过期，免费次数用完后才会扣。生成失败，或成品没有通过检查，都不扣次数。">
      <div className="grid gap-3 sm:grid-cols-2">
        {health?.packs.map((p) => (
          <div key={p.id} className="flex items-center justify-between gap-3 rounded-[20px] bg-bg-2 p-5">
            <div>
              <p className="text-[1.3rem] font-semibold">{p.jobs} 次生成</p>
              <p className="text-[14px] text-label-2">另送 {p.tries} 次试用</p>
            </div>
            <Button disabled={busy} onClick={() => pay(p.id)} aria-label={`充值 ${p.jobs} 次，${p.yuan} 元`}>{p.yuan} 元</Button>
          </div>
        ))}
      </div>
      {health && health.packs.length > 0 && <p className="mt-3 text-[14px] text-label-2">支持支付宝和微信，在 Stripe 的付款页完成。手机上建议用支付宝，微信需要用另一台设备扫码。</p>}
      {note && <p role="status" className="mt-3 text-[15px] text-green">{note}</p>}
      {error && <Notice className="mt-3">{error}</Notice>}
    </Section>
  );
}

function Redeem() {
  const { setMe } = useSession();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setAdded(null);
    try {
      const { added: got, ...me } = await postJson<Me & { added: Me["credits"] }>("/api/redeem", { code });
      setMe(me);
      setCode("");
      setAdded(`兑换成功，增加了 ${got.job} 次生成和 ${got.try} 次试用。`);
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  }

  return (
    <Section title="兑换码">
      <form onSubmit={submit} className="flex gap-2">
        <label htmlFor="redeem" className="sr-only">兑换码</label>
        <Input id="redeem" required autoComplete="off" value={code} onChange={(e) => setCode(e.target.value)} placeholder="XXXX-XXXX-XXXX-XXXX" className="min-w-0 font-mono" />
        <Button type="submit" disabled={busy} className="h-12">兑换</Button>
      </form>
      {error && <Notice className="mt-3">{error}</Notice>}
      {added && <p role="status" className="mt-3 text-[15px] text-green">{added}</p>}
    </Section>
  );
}

function Materials() {
  const [list, setList] = useState<{ id: string; filename: string; size: number; created_at: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => api<typeof list>("/api/my/materials").then(setList).catch((e: Error) => setError(e.message)), []);
  useEffect(() => {
    load();
  }, [load]);

  return (
    <Section title="上传过的资料" hint="文档只保存提取出的文字。删除资料不影响已经做好的 Skill。">
      {error && <Notice className="mb-3">{error}</Notice>}
      {list.length === 0 ? (
        <p className="text-[15px] text-label-2">还没有上传过资料。</p>
      ) : (
        <ul className="overflow-hidden rounded-[20px] bg-bg-2">
          {list.map((m) => (
            <li key={m.id} className={row}>
              <span className="min-w-0 flex-1">
                <span className="block truncate">{m.filename}</span>
                <span className="block text-[14px] text-label-2">{day(m.created_at)}，{size(m.size)}</span>
              </span>
              <Button variant="plain" aria-label={`删除 ${m.filename}`} onClick={() => del(`/api/materials/${m.id}`).then(load).catch((e: Error) => setError(e.message))}>删除</Button>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Codes() {
  const [jobs, setJobs] = useState(5);
  const [count, setCount] = useState(1);
  const [note, setNote] = useState("");
  const [fresh, setFresh] = useState<string[]>([]);
  const [list, setList] = useState<RedeemCodeInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api<RedeemCodeInfo[]>("/api/admin/codes").then(setList).catch((e: Error) => setError(e.message)), []);
  useEffect(() => {
    load();
  }, [load]);

  async function make(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setFresh((await postJson<{ codes: string[] }>("/api/admin/codes", { jobs, count, note })).codes);
      await load();
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  }

  return (
    <Section title="管理兑换码" hint="只有管理员能看到这里。每次生成会另送 20 次试用。">
      <form onSubmit={make} className="grid grid-cols-2 gap-3 text-[14px] text-label-2">
        <label>每个码含几次生成<Input type="number" min={1} max={1000} required value={jobs} onChange={(e) => setJobs(Number(e.target.value))} className="mt-1.5" /></label>
        <label>做几个<Input type="number" min={1} max={200} required value={count} onChange={(e) => setCount(Number(e.target.value))} className="mt-1.5" /></label>
        <label className="col-span-2">备注<Input maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} placeholder="例如：微信付款，39 元" className="mt-1.5" /></label>
        <Button type="submit" disabled={busy} className="col-span-2 justify-self-start">生成兑换码</Button>
      </form>
      {error && <Notice className="mt-3">{error}</Notice>}
      {fresh.length > 0 && (
        <div className="rise mt-4 rounded-[20px] bg-bg-2 p-5">
          <div className="flex items-center justify-between gap-3">
            <p className="text-[15px] text-orange">请现在复制，离开页面后就看不到完整的码了。</p>
            <CopyButton text={fresh.join("\n")} />
          </div>
          <pre className="mt-2 overflow-x-auto font-mono text-[15px] leading-loose">{fresh.join("\n")}</pre>
        </div>
      )}
      {list.length > 0 && (
        <ul className="mt-4 max-h-96 overflow-y-auto rounded-[20px] bg-bg-2" tabIndex={0} aria-label="已有的兑换码">
          {list.map((c) => (
            <li key={`${c.hint}${c.created_at}`} className={row}>
              <span className="min-w-0 flex-1">
                <span className="block truncate">尾号 {c.hint}，{c.jobs} 次生成{c.note && `（${c.note}）`}</span>
                <span className="block truncate text-[14px] text-label-2">{day(c.created_at)} 生成{c.used_at && `，${day(c.used_at)} 被 ${c.used_by ?? "已注销的账号"} 使用`}</span>
              </span>
              <span className={`shrink-0 text-[14px] ${c.used_at ? "text-label-2" : "text-green"}`}>{c.used_at ? "已使用" : "未使用"}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Leave({ email }: { email: string }) {
  const { setMe } = useSession();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const act = (p: Promise<void>) => p.then(() => setMe(null)).catch((e: Error) => setError(e.message));
  return (
    <Section title="退出和注销">
      <div className="flex flex-wrap gap-2">
        <Button variant="soft" onClick={() => act(postJson("/api/auth/logout", {}))}>退出登录</Button>
        <Button variant="soft" onClick={() => act(postJson("/api/auth/logout-all", {}))}>退出所有设备</Button>
        <Button variant="plain" className="text-red" aria-expanded={open} onClick={() => setOpen(!open)}>注销账号</Button>
      </div>
      {open && (
        <form onSubmit={(e) => { e.preventDefault(); act(del("/api/me", { email: typed })); }} className="rise mt-4 rounded-[20px] bg-bg-2 p-5">
          <p className="text-[15px]">注销会永久删除你的 Skill、资料、生成记录和剩余次数，不能恢复。请输入 {email} 确认。</p>
          <Input aria-label="输入邮箱确认" type="email" required value={typed} onChange={(e) => setTyped(e.target.value)} className="mt-3" />
          <Button type="submit" disabled={typed.trim().toLowerCase() !== email} className="mt-3 bg-red hover:bg-red">永久注销</Button>
        </form>
      )}
      {error && <Notice className="mt-3">{error}</Notice>}
    </Section>
  );
}
