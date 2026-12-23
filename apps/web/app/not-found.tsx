import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="px-6 py-32 text-center">
      <h1 className="text-4xl">找不到这个页面</h1>
      <p className="mt-3 text-label-2">网址可能写错了，也可能是这个 Skill 已经删除。</p>
      <Link href="/skills" className={`${buttonVariants()} mt-7`}>去技能库</Link>
    </div>
  );
}
