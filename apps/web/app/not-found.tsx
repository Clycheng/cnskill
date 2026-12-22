import Link from "next/link";

export default function NotFound() {
  return (
    <div className="pt-10">
      <h1 className="font-serif text-3xl font-semibold">没有找到这个页面</h1>
      <p className="mt-2">可能是 Skill 已被删除，或者网址写错了。<Link href="/skills">回到技能库</Link></p>
    </div>
  );
}
