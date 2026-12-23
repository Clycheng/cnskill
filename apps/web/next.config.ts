import type { NextConfig } from "next";

// 浏览器只访问同源 /api，由 app/api/[...path]/route.ts 在运行时转发到 API_ORIGIN
const nextConfig: NextConfig = {
  output: "standalone",
  devIndicators: false,
};

export default nextConfig;
