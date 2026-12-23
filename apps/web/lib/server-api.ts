import "server-only";
import { cookies } from "next/headers";
import { api } from "@/lib/api";

/** 服务端渲染时带上访客的登录状态，这样本人能打开自己的私有内容。 */
export async function serverApi<T>(path: string): Promise<T> {
  return api<T>(path, { headers: { cookie: (await cookies()).toString() } });
}
