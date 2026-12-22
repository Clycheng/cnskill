import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "CNskill · 需求变成中文技能", template: "%s · CNskill" },
  description: "输入一个中文需求，自动找资料、蒸馏、生成并验证可以直接给 AI 助手使用的中文 Skill。",
};

const REPO = "https://github.com/Clycheng/cnskill";

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body className="min-h-screen">
        <a href="#main" className="absolute -left-[999px] focus:left-4 focus:top-4 focus:bg-paper focus:px-3 focus:py-1">
          跳到正文
        </a>
        <header className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-6 py-5">
          <Link href="/" className="flex items-center gap-2.5 text-lg font-semibold text-ink no-underline" aria-label="CNskill 首页">
            <span className="grid h-8 w-8 place-items-center bg-azure font-serif text-xl text-paper">技</span>
            CNskill
          </Link>
          <nav aria-label="主导航" className="flex gap-5 text-ink-soft">
            <Link href="/" className="text-ink-soft no-underline hover:text-azure hover:underline">生成</Link>
            <Link href="/skills" className="text-ink-soft no-underline hover:text-azure hover:underline">技能库</Link>
            <a href={REPO} className="text-ink-soft no-underline hover:text-azure hover:underline">GitHub</a>
          </nav>
        </header>
        <main id="main" className="mx-auto max-w-5xl px-6 pb-16">
          {children}
        </main>
        <footer className="mx-auto max-w-5xl border-t-2 border-ink px-6 py-6 text-sm text-ink-soft">
          <p>CNskill 是开源项目（MIT）。蒸馏方法基于 cangjie-skill 的 RIA-TV++ 流程。每个 Skill 都记录了资料来源。</p>
        </footer>
      </body>
    </html>
  );
}
