import type { SVGProps } from "react";

// 一套线条图标，粗细和圆角一致
const PATHS = {
  copy: "M9 9h9a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-7a2 2 0 0 1-2-2V9Zm0 0H7a2 2 0 0 0-2 2M15 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3",
  check: "m5 12.5 4.5 4.5L19 7.5",
  close: "M7 7l10 10M17 7 7 17",
  up: "M12 19V5m0 0-6 6m6-6 6 6",
  plus: "M12 5v14M5 12h14",
  link: "M10 14a4 4 0 0 0 5.7 0l3-3A4 4 0 0 0 13 5.300l-1 1M14 10a4 4 0 0 0-5.700 0l-3 3A4 4 0 0 0 11 18.700l1-1",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM3.500 12h17M12 3c2.500 2.500 3.500 5.500 3.500 9s-1 6.500-3.500 9c-2.500-2.500-3.500-5.500-3.500-9S9.500 5.500 12 3Z",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14Zm5-2 4 4",
  chevron: "m9 6 6 6-6 6",
  doc: "M7 3h7l4 4v12a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm7 0v4h4",
  warn: "M12 8v5m0 3.200v.1M10.300 4.500 3.400 17a2 2 0 0 0 1.700 3h13.800a2 2 0 0 0 1.700-3L13.700 4.500a2 2 0 0 0-3.400 0Z",
} as const;

export function Icon({ name, className = "size-5", ...props }: { name: keyof typeof PATHS } & SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden className={className} {...props}>
      <path d={PATHS[name]} />
    </svg>
  );
}
