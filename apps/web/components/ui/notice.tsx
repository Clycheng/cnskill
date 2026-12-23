import { Icon } from "@/components/ui/icons";
import { cn } from "@/lib/utils";

/** 出错或需要留意时的一行提示。 */
export function Notice({ tone = "error", className, children }: { tone?: "error" | "warn"; className?: string; children: React.ReactNode }) {
  return (
    <div role={tone === "error" ? "alert" : undefined} className={cn("flex items-start gap-2 text-[15px]", tone === "error" ? "text-red" : "text-orange", className)}>
      <Icon name="warn" className="mt-0.5 size-5 shrink-0" />
      <div className="min-w-0 [overflow-wrap:anywhere]">{children}</div>
    </div>
  );
}
