import * as React from "react";
import { cn } from "@/lib/utils";

export function Textarea({ className, ...props }: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn("w-full resize-none rounded-2xl border border-line bg-card px-4 py-3 text-label transition-shadow placeholder:text-label-2 focus:border-blue focus:shadow-[0_0_0_4px_color-mix(in_srgb,var(--blue)_22%,transparent)] focus:outline-none", className)} {...props} />;
}
