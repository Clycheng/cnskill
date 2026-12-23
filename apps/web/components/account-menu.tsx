"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useSession } from "@/components/session";
import { loginHref } from "@/lib/draft";

export function AccountMenu({ className }: { className: string }) {
  const { me } = useSession();
  const path = usePathname();
  if (me === undefined) return <span className="w-14" aria-hidden />;
  return me ? (
    <>
      <Link href="/my" className={className}>我的</Link>
      <Link href="/account" className={className}>账号</Link>
    </>
  ) : (
    <Link href={["/", "/login"].includes(path) ? "/login" : loginHref(path)} className={className}>登录</Link>
  );
}
