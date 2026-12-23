"use client";

import Link from "next/link";
import { useSession } from "@/components/session";

export function AccountMenu({ className }: { className: string }) {
  const { me } = useSession();
  if (me === undefined) return <span className="w-14" aria-hidden />;
  return me ? (
    <>
      <Link href="/my" className={className}>我的</Link>
      <Link href="/account" className={className}>账号</Link>
    </>
  ) : (
    <Link href="/account" className={className}>登录</Link>
  );
}
