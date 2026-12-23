import { cn } from "@/lib/utils";

const COLORS = [
  ["#ff7a45", "#e8320a"],
  ["#3d9bff", "#0058d0"],
  ["#4cd964", "#0a8f3c"],
  ["#b07cff", "#6a2bd9"],
  ["#ff6aa2", "#d81b60"],
  ["#ffb340", "#e07800"],
  ["#4fd3e6", "#00789c"],
];

/** 按网址名固定配色，同一个 Skill 到哪都是同一个图标。 */
export function SkillIcon({ slug, name, className }: { slug: string; name: string; className?: string }) {
  const [a, b] = COLORS[[...slug].reduce((n, c) => (n * 31 + c.charCodeAt(0)) >>> 0, 7) % COLORS.length];
  return (
    <span aria-hidden className={cn("grid size-16 shrink-0 place-items-center rounded-[23%] text-[1.8rem] font-semibold text-white shadow-[inset_0_1px_1px_rgb(255_255_255/0.45),0_6px_16px_-6px_rgb(0_0_0/0.4)]", className)} style={{ background: `linear-gradient(160deg, ${a}, ${b})` }}>
      {[...name.trim()][0] ?? "技"}
    </span>
  );
}
