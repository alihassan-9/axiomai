import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV !== "production";
const supabase = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const supabaseWs = supabase.replace(/^https:/, "wss:");

/**
 * Content-Security-Policy. Sign-in tokens live in browser storage, so the main
 * defence against a script-injection bug is this policy: scripts load only from this
 * site, and the page can only talk to this site and Supabase (Google sign-in), so
 * injected code could not send a stolen token anywhere. Next.js needs inline
 * scripts; development also needs eval for hot reload. Paddle (the payment page on
 * the Admin page) is allowed by its exact hosts only.
 */
const paddle = {
  script: "https://cdn.paddle.com",
  frame: "https://buy.paddle.com https://sandbox-buy.paddle.com",
  connect: "https://*.paddle.com",
};
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline' ${paddle.script}${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self' ${paddle.connect}${supabase ? ` ${supabase} ${supabaseWs}` : ""}${isDev ? " ws: http://localhost:*" : ""}`,
  `frame-src 'self' blob: ${paddle.frame}`, // invoice preview (this site's /api path) and Paddle checkout
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const nextConfig: NextConfig = {
  output: "standalone",
  // A separate output folder lets a production build run beside `npm run dev`.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  poweredByHeader: false,
  async headers() {
    // Not on /api: those responses come from the backend, which sets its own headers.
    return [{ source: "/((?!api/).*)", headers: securityHeaders }];
  },
  async rewrites() {
    // Proxy API calls to the FastAPI backend (Kong/ingress handles this in prod).
    const api = process.env.API_PROXY_TARGET || "http://localhost:8000";
    return [{ source: "/api/v1/:path*", destination: `${api}/api/v1/:path*` }];
  },
};

export default nextConfig;
