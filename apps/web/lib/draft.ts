// 去登录之前先存下正在写的需求，登录回来接着用。
// 文件只能放在内存里：站内跳转不会丢，整页刷新后要重新选。
const KEY = "cnskill:draft";

export interface Draft {
  requirement: string;
  urls: string;
  useSearch: boolean;
  files: File[];
  /** 刷新后丢掉的文件数 */
  lostFiles: number;
  /** 刚刚登录成功，可以直接提交 */
  ready: boolean;
}

let memory: Draft | null = null;

function store(key: string, value: string | null) {
  try {
    if (value === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, value);
  } catch {
    // 浏览器禁用了存储，只靠内存
  }
}

export function saveDraft(d: Pick<Draft, "requirement" | "urls" | "useSearch" | "files">) {
  memory = { ...d, lostFiles: 0, ready: false };
  store(KEY, JSON.stringify({ requirement: d.requirement, urls: d.urls, useSearch: d.useSearch, fileCount: d.files.length }));
}

export function peekDraft(): Draft | null {
  if (memory) return memory;
  try {
    const d = JSON.parse(sessionStorage.getItem(KEY) ?? "null");
    if (d) memory = { requirement: String(d.requirement ?? ""), urls: String(d.urls ?? ""), useSearch: Boolean(d.useSearch), files: [], lostFiles: Number(d.fileCount) || 0, ready: false };
  } catch {
    // 内容坏了就当没有
  }
  return memory;
}

export function clearDraft() {
  memory = null;
  store(KEY, null);
}

/** 登录成功后调用。少了文件就不自动提交，免得白用一次。 */
export function markDraftReady() {
  const d = peekDraft();
  if (d && d.lostFiles === 0) d.ready = true;
}

/** 登录后回到哪里。只接受本站地址，防止被别人的链接带走。 */
export function safeNext(next: string | null): string {
  try {
    const url = new URL(next ?? "", location.origin);
    if (next?.startsWith("/") && url.origin === location.origin && url.pathname !== "/login") return url.pathname + url.search;
  } catch {
    // 地址不合法
  }
  return "/my";
}

export const loginHref = (next: string) => `/login?next=${encodeURIComponent(next)}`;
