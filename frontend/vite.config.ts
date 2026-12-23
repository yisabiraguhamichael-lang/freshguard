import { defineConfig, type ProxyOptions } from "vite";
import react from "@vitejs/plugin-react";
import type { ServerResponse } from "node:http";

const AI_OFFLINE_DETAIL =
  "AI service is not running yet. Run start-all.cmd (or start-ai.cmd) and retry.";

let warnedAiOffline = false;

function handleAiProxyError(
  error: Error,
  request: { url?: string },
  response: unknown,
): void {
  const res = response as ServerResponse;
  if (res.headersSent || res.writableEnded) return;

  if (!warnedAiOffline) {
    console.warn(
      `[vite] AI service unavailable at http://127.0.0.1:8001 (${error.message}).`,
    );
    warnedAiOffline = true;
  }

  const isHealthCheck = /(^|\/)health(\?|$)/.test(request.url ?? "");
  if (isHealthCheck) {
    res.writeHead(200, {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
    });
    res.end(
      JSON.stringify({
        status: "degraded",
        ready: false,
        phase: "starting",
        detail: AI_OFFLINE_DETAIL,
        champion_model: null,
        model_loaded: false,
        model_artifact_present: false,
        class_names_present: false,
        benchmark_report_present: false,
        version: "offline",
      }),
    );
    return;
  }

  res.writeHead(503, {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
  });
  res.end(JSON.stringify({ detail: AI_OFFLINE_DETAIL }));
}

const proxies: Record<string, ProxyOptions> = {
  "/ai/": {
    target: "http://127.0.0.1:8001",
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/ai/, ""),
    configure: (proxy) => {
      proxy.on("error", handleAiProxyError);
    },
  },
  "/api/": {
    target: "http://127.0.0.1:8000",
    changeOrigin: true,
  },
  "/esp32/": {
    target: "http://esp32.local",
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/esp32/, ""),
  },
};

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    host: "0.0.0.0",
    proxy: proxies,
  },
  preview: {
    port: 4173,
    strictPort: true,
    host: "0.0.0.0",
    proxy: proxies,
  },
  build: {
    outDir: "dist",
    sourcemap: false,
  },
});