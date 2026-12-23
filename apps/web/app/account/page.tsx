import type { Metadata } from "next";
import { AccountPage } from "@/components/account-page";
import { RequireLogin } from "@/components/login-form";

export const metadata: Metadata = { title: "账号" };

export default function Page() {
  return <RequireLogin title="登录 CNskill"><AccountPage /></RequireLogin>;
}
