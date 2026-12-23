"use client";

import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { SkillIcon } from "@/components/skill-icon";
import { Icon } from "@/components/ui/icons";
import type { SkillSummary } from "@/lib/api";

export function Library({ skills }: { skills: SkillSummary[] }) {
  const [query, setQuery] = useState("");
  const words = useDeferredValue(query).trim().toLowerCase().split(/\s+/).filter(Boolean);
  const found = skills.filter((s) => {
    const text = [s.name_zh, s.slug, s.description_zh, ...s.tags].join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  });
  return (
    <>
      <div className="relative mt-7 max-w-md">
        <Icon name="search" className="pointer-events-none absolute left-3.5 top-3 size-5 text-label-2" />
        <input type="search" aria-label="搜索 Skill" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="搜索名称或用途" className="h-11 w-full rounded-xl bg-fill pl-11 pr-4 outline-none transition-shadow placeholder:text-label-2 focus:shadow-[0_0_0_3px_var(--blue)]" />
      </div>
      {found.length === 0 && <p className="mt-14 text-label-2">没有找到和“{query}”有关的 Skill，换个词试试。</p>}
      <ul className="mt-8 grid gap-x-10 md:grid-cols-2">
        {found.map((s) => (
          <li key={s.slug} className="min-w-0 border-b border-line/60">
            <Link href={`/skills/${s.slug}`} className="group -mx-3 flex items-center gap-4 rounded-2xl px-3 py-4 text-label no-underline transition-colors hover:bg-fill active:bg-fill-2">
              <SkillIcon slug={s.slug} name={s.name_zh} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[17px] font-semibold">{s.name_zh}</span>
                <span className="mt-0.5 line-clamp-2 text-[14px] leading-snug text-label-2">{s.description_zh}</span>
              </span>
              <span className="shrink-0 rounded-full bg-fill px-4 py-1.5 text-[14px] font-semibold text-link">查看</span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
