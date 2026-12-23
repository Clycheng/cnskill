"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useSession } from "@/components/session";
import { Notice } from "@/components/ui/notice";
import { loginHref } from "@/lib/draft";

/** 需要登录的页面：没登录就去登录页，登录后回到这里。 */
export function RequireLogin({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { me, error } = useSession();
  const leave = me === null && !error;
  useEffect(() => {
    if (leave) router.replace(loginHref(location.pathname + location.search));
  }, [leave, router]);
  if (me) return <>{children}</>;
  return <div className="px-5 py-20">{error ? <Notice className="justify-center">{error}</Notice> : <p className="text-center text-label-2">正在读取账号</p>}</div>;
}
