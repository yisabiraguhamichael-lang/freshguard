/**
 * Runtime configuration.
 *
 * Defaults work out of the box on a local development machine. To point the
 * dashboard at another host, export the variables in the shell before starting
 * Vite (no .env file is required or used):
 *
 *   $env:VITE_API_BASE_URL = "http://192.168.218.97:8000"
 *   $env:VITE_AI_BASE_URL  = "http://192.168.218.97:8001"
 *   npm run dev
 *
 * With the defaults below, the browser calls /api/... and /ai/... relative to
 * the Vite dev-server origin. Vite's proxy forwards them to Django (127.0.0.1:8000)
 * and the FastAPI inference service (127.0.0.1:8001). No hardcoded IP is needed,
 * so phones and other PCs on the same WiFi reach the dashboard via
 * http://<PC-IP>:5173/ without editing any file when the hotspot changes subnet.
 */
function normalizeBase(value: string | undefined, fallback: string): string {
  if (value === undefined) return fallback;
  return value.trim().replace(/\/+$/, "");
}

const apiBaseUrl = normalizeBase(
  import.meta.env.VITE_API_BASE_URL,
  "",
);

// In development the AI service is reached through Vite's "/ai" proxy
// (see vite.config.ts), so health checks can never land on Django.
const aiFallback = import.meta.env.DEV ? "/ai" : "/ai";
let aiBaseUrl = normalizeBase(import.meta.env.VITE_AI_BASE_URL, aiFallback);

// A copy/paste mistake is setting VITE_AI_BASE_URL to the Django API URL.
// That made the browser poll /health on port 8000 and spam the backend log
// with "GET /health 404". Always fall back to the safe proxy.
if (!aiBaseUrl || aiBaseUrl === apiBaseUrl) {
  aiBaseUrl = aiFallback;
}

export const config = {
  apiBaseUrl,
  aiBaseUrl,
  appName: "FreshGuard",
  appTagline: "Smart Food Storage",
} as const;