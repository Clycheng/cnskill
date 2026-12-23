import type { Metadata, Viewport } from "next";
import Link from "next/link";
import { AccountMenu } from "@/components/account-menu";
import { Mark } from "@/components/logo";
import { SessionProvider } from "@/components/session";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "CNskill：把书里的方法，教给 AI", template: "%s - CNskill" },
  description: "给一本书、一段视频，或者写一句需求，生成带测试结果和资料来源的中文 Skill。",
};
export const viewport: Viewport = {
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#000000" },
  ],
};

const REPO = "https://github.com/Clycheng/cnskill";
const item = "flex h-11 items-center rounded-full px-3 text-[15px] text-label no-underline transition-colors hover:bg-fill";

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <SessionProvider>
        <a href="#main" className="fixed -left-[999px] top-2 z-50 rounded-full bg-blue px-4 py-2 text-white focus:left-4">
          跳到正文
        </a>
        <header className="bar sticky top-0 z-40 h-13">
          <div className="mx-auto flex h-full max-w-5xl items-center justify-between px-3 sm:px-4">
            <Link href="/" className="flex h-11 items-center gap-2 px-2 text-[18px] font-semibold tracking-[-0.01em] text-label no-underline">
              <Mark className="size-7 text-link" />
              CNskill
            </Link>
            <nav aria-label="主导航" className="flex items-center gap-0.5 sm:gap-2">
              <Link href="/skills" className={item}>技能库</Link>
              <a href={REPO} className={cn(item, "max-sm:hidden")}>GitHub</a>
              <AccountMenu className={item} />
              <Link href="/new" className={cn(buttonVariants({ size: "sm" }), "ml-1")}>生成</Link>
            </nav>
          </div>
        </header>
        <main id="main" className="min-h-[calc(100svh-9rem)]">{children}</main>
        <footer className="bg-bg-2 py-8 text-[13px] text-label-2">
          <p className="mx-auto max-w-5xl px-5 sm:px-6">CNskill 是采用 MIT 许可的开源项目，拆书方法来自 cangjie-skill。每个 Skill 都会记录资料来源。</p>
        </footer>
        </SessionProvider>
      </body>
    </html>
  );
}
