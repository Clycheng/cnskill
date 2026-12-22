import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva("inline-flex items-center px-2 py-0.5 text-[0.8rem] leading-5", {
  variants: {
    tone: {
      neutral: "bg-sheet text-ink-soft border border-grid",
      pass: "bg-jade/10 text-jade border border-jade/40",
      fail: "bg-cinnabar/10 text-cinnabar border border-cinnabar/40",
      warn: "bg-gamboge/15 text-ink border border-gamboge/60",
    },
  },
  defaultVariants: { tone: "neutral" },
});

export function Badge({ className, tone, ...props }: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}
