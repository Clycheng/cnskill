import type { Metadata } from "next";
import { LoginPage } from "@/components/login-page";

export const metadata: Metadata = { title: "登录", robots: { index: false } };

export default function Page() {
  return <LoginPage />;
}
