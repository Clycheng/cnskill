import type { SVGProps } from "react";
import { cn } from "@/lib/utils";

/** 标志：一个“中”字，也是一本摊开的书。open 为 false 时两页放平，就是“中”。 */
export function Mark({ open = true, className, spine = "var(--label)", ...props }: { open?: boolean; spine?: string } & SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 48 48" fill="none" strokeWidth={5} strokeLinecap="round" strokeLinejoin="round" aria-hidden data-open={open} className={cn("mark", className)} {...props}>
      <path d="M24 15H6V33H24" stroke="currentColor" />
      <path d="M24 15H42V33H24" stroke="currentColor" />
      <path d="M24 5V43" stroke={spine} />
    </svg>
  );
}
