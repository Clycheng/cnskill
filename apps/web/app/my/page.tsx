import type { Metadata } from "next";
import { RequireLogin } from "@/components/require-login";
import { MyPage } from "@/components/my-page";

export const metadata: Metadata = { title: "我的 Skill" };

export default function Page() {
  return <RequireLogin><MyPage /></RequireLogin>;
}
