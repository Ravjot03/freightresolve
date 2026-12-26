import type { NextConfig } from "next";

const api = process.env.API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  rewrites: async () => [{ source: "/api/:path*", destination: `${api}/api/:path*` }],
  agentRules: false,
  devIndicators: false,
  // Advancing the clock can wait on several model calls in live mode.
  experimental: { proxyTimeout: 300_000, agentUpgrade: false },
};

export default config;
