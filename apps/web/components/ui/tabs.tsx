"use client";

import * as React from "react";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import { cn } from "@/lib/utils";

export const Tabs = TabsPrimitive.Root;

/** 分段控件：白色滑块滑到选中的那一段。 */
export function TabsList({ className, children, ...props }: React.ComponentProps<typeof TabsPrimitive.List>) {
  const ref = React.useRef<HTMLDivElement>(null);
  const [box, setBox] = React.useState<{ x: number; w: number } | null>(null);
  React.useEffect(() => {
    const list = ref.current;
    if (!list) return;
    const measure = () => {
      const on = list.querySelector<HTMLElement>('[data-state="active"]');
      if (on) setBox({ x: on.offsetLeft, w: on.offsetWidth });
    };
    measure();
    const changed = new MutationObserver(measure);
    changed.observe(list, { subtree: true, attributes: true, attributeFilter: ["data-state"] });
    const resized = new ResizeObserver(measure);
    resized.observe(list);
    return () => {
      changed.disconnect();
      resized.disconnect();
    };
  }, []);
  return (
    <TabsPrimitive.List ref={ref} className={cn("relative inline-flex max-w-full rounded-full bg-fill p-1", className)} {...props}>
      {box && <span aria-hidden className="absolute inset-y-1 left-0 rounded-full bg-thumb shadow-[0_1px_4px_rgb(0_0_0/0.18)] transition-[transform,width] duration-400 ease-out" style={{ width: box.w, transform: `translateX(${box.x}px)` }} />}
      {children}
    </TabsPrimitive.List>
  );
}

export function TabsTrigger({ className, ...props }: React.ComponentProps<typeof TabsPrimitive.Trigger>) {
  return <TabsPrimitive.Trigger className={cn("relative z-10 h-9 min-w-16 rounded-full px-4 text-[15px] text-label-2 transition-colors data-[state=active]:font-medium data-[state=active]:text-label sm:min-w-24", className)} {...props} />;
}

export function TabsContent({ className, ...props }: React.ComponentProps<typeof TabsPrimitive.Content>) {
  return <TabsPrimitive.Content className={cn("rise pt-6 focus-visible:outline-none", className)} {...props} />;
}
