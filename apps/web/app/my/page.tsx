import type { Metadata } from "next";
import { RequireLogin } from "@/components/login-form";
import { MyPage } from "@/components/my-page";

export const metadata: Metadata = { title: "我的 Skill" };

export default function Page() {
  return <RequireLogin title="登录后查看你的 Skill"><MyPage /></RequireLogin>;
}
