import * as React from "react";
import { cn } from "@/lib/utils";

const field = "w-full rounded-2xl border border-line bg-card px-4 text-label transition-shadow placeholder:text-label-2 focus:border-blue focus:shadow-[0_0_0_4px_color-mix(in_srgb,var(--blue)_22%,transparent)] focus:outline-none";

export function Textarea({ className, ...props }: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn(field, "resize-none py-3", className)} {...props} />;
}

export function Input({ className, ...props }: React.ComponentProps<"input">) {
  return <input className={cn(field, "h-12 read-only:bg-fill read-only:text-label-2", className)} {...props} />;
}
