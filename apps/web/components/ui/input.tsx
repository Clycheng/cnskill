import * as React from "react";
import { cn } from "@/lib/utils";

export function Input({ className, ...props }: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn("h-11 w-full border-2 border-grid bg-sheet px-3 text-ink placeholder:text-ink-soft/70 focus:border-azure focus:outline-none", className)} {...props} />;
}

export function Textarea({ className, ...props }: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cn("w-full border-2 border-grid bg-sheet px-3 py-2 text-ink placeholder:text-ink-soft/70 focus:border-azure focus:outline-none", className)} {...props} />;
}
