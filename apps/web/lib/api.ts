// 与 apps/api 的接口约定。浏览器端走同源 /api（由 next.config 转发），服务端渲染直接访问 API_ORIGIN。

export type JobStatus = "queued" | "running" | "needs_input" | "succeeded" | "failed";

export interface JobEvent {
  stage: string;
  message: string;
  progress: number;
  level: "info" | "warning" | "error";
}

export interface Job {
  id: string;
  requirement: string;
  status: JobStatus;
  questions: string[];
  answers: Record<string, string>;
  plan: { name_zh: string; slug: string; goal: string; permissions: string[] } | null;
  events: JobEvent[];
  error: string | null;
  result: { skill_id: string; version: string } | null;
  stats: {
    sources: number;
    chunks_total: number;
    chunks_used: number;
    candidates: number;
    rejected_quotes: number;
    verified: number;
    cards: number;
    tests: number;
  } | null;
  created_at: string;
}

export interface Me {
  id: string;
  email: string;
  is_admin: boolean;
  /** 充值或兑换得到的次数 */
  credits: { job: number; try: number };
  /** 今天还剩的免费次数 */
  free: { job: number; try: number };
}

export interface Pack {
  id: string;
  jobs: number;
  tries: number;
  yuan: number;
}

export interface RedeemCodeInfo {
  hint: string;
  jobs: number;
  tries: number;
  note: string;
  created_at: string;
  expires_at: string | null;
  used_at: string | null;
  used_by: string | null;
}

export type JobSummary = Pick<Job, "id" | "requirement" | "status" | "error" | "created_at">;

export interface SkillSummary {
  id: string;
  public: boolean;
  is_owner: boolean;
  slug: string;
  name_zh: string;
  description_zh: string;
  tags: string[];
  latest_version: string;
  updated_at: string;
}

export interface SkillDetail extends SkillSummary {
  versions: { version: string; passed: boolean; mode: string; created_at: string; job_id: string | null }[];
}

export interface TestResult {
  id: string;
  name: string;
  kind: "should_trigger" | "should_not_trigger" | "output";
  passed: boolean;
  detail: string;
  judge_score?: number;
}

export interface SourceMeta {
  id: string;
  title: string;
  author?: string | null;
  kind: "upload" | "url" | "search" | "book" | "model_knowledge";
  url?: string | null;
  path?: string | null;
  sections?: string[];
  fetched_at?: string;
}

export interface SkillVersionDetail {
  slug: string;
  version: string;
  mode: "llm" | "mock" | "curated";
  passed: boolean;
  report: {
    passed: boolean;
    errors: string[];
    warnings: string[];
    tests: { total?: number; passed?: number; results?: TestResult[]; judge_score?: number | null };
    judge_score: number | null;
    checked_at: string;
  };
  manifest: {
    id: string;
    version: string;
    name_zh: string;
    description_zh: string;
    tags: string[];
    permissions: string[];
    capabilities?: { slug: string; title: string }[];
    generator: { mode: string; model?: string };
    source_note?: string;
    license?: string;
  };
  sources: SourceMeta[];
  files: string[];
  job_id: string;
}

export interface Health {
  ok: boolean;
  llm_mode: "llm" | "mock";
  model: string;
  search_provider: string;
  judge: boolean;
  media_uploads: boolean;
  max_upload_mb: number;
  max_media_mb: number;
  free_daily_jobs: number;
  free_daily_tries: number;
  max_cost_usd: number;
  packs: Pack[];
}

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

function base(): string {
  if (typeof window !== "undefined") return "";
  return process.env.API_ORIGIN ?? "http://localhost:8000";
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${base()}${path}`, { cache: "no-store", ...init });
  } catch {
    throw new ApiError("暂时连不上服务，请稍后再试", 0);
  }
  if (!res.ok) {
    let message = `请求失败（${res.status}）`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join("；");
    } catch {
      /* 响应不是 JSON 时保留默认说明 */
    }
    throw new ApiError(message, res.status);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export function postJson<T>(path: string, body: unknown): Promise<T> {
  return api<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

export function del(path: string, body?: unknown): Promise<void> {
  return api<void>(path, { method: "DELETE", ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}) });
}

export const JOB_STATUS_ZH: Record<JobStatus, string> = { queued: "正在排队", running: "正在生成", needs_input: "需要你补充信息", succeeded: "已经做好", failed: "生成失败" };

export const PERMISSION_ZH: Record<string, string> = {
  read_only: "只读",
  write_files: "写文件",
  run_commands: "执行命令",
  network: "联网",
  external_api: "访问外部 API",
};

export const SOURCE_KIND_ZH: Record<SourceMeta["kind"], string> = {
  upload: "上传文件",
  url: "指定网址",
  search: "联网搜索",
  book: "自动找到的公开资料",
  model_knowledge: "模型自己的知识（没有核对外部来源）",
};
