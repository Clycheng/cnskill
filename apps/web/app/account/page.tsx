import type { Metadata } from "next";
import { AccountPage } from "@/components/account-page";
import { RequireLogin } from "@/components/require-login";

export const metadata: Metadata = { title: "账号" };

export default function Page() {
  return <RequireLogin><AccountPage /></RequireLogin>;
}
