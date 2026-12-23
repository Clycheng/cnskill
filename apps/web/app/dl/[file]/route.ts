// 固定下载地址 /dl/<slug>.zip，指向最新版的 Claude Code 包。
export const dynamic = "force-dynamic";

export async function GET(_: Request, { params }: { params: Promise<{ file: string }> }) {
  const match = /^([a-z0-9]+(?:-[a-z0-9]+)*)\.zip$/.exec((await params).file);
  if (!match) return new Response("没有这个文件", { status: 404 });
  // 用相对地址，避免把反向代理后面的内部主机名写进跳转
  return new Response(null, { status: 307, headers: { Location: `/api/skills/${match[1]}/versions/latest/download?format=claude` } });
}
