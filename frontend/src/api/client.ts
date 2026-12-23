/**
 * Typed fetch wrapper for the Django API and the FastAPI inference service.
 *
 * Responsibilities:
 *  - attach the JWT access token to Django requests,
 *  - transparently refresh an expired access token once per request,
 *  - normalise DRF error payloads into readable messages,
 *  - keep session state in localStorage so a refresh does not log the user out.
 */

import { config } from "../config";
import type {
  AiClasses,
  AiHealth,
  AiMetricsResponse,
  AnalyticsSummary,
  AuthSession,
  ChatMessage,
  Device,
  DeviceSummary,
  FoodItem,
  FoodPayload,
  PredictionResult,
  RegisterPayload,
  SensorLog,
  SensorPayload,
  StorageSuggestion,
  User,
} from "../types";

const ACCESS_KEY = "freshguard.access";
const REFRESH_KEY = "freshguard.refresh";
const USER_KEY = "freshguard.user";
const AUTH_EVENT = "freshguard:auth";

export class ApiError extends Error {
  readonly status: number;
  readonly data: unknown;

  constructor(message: string, status: number, data: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
  }
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong. Please try again.";
}

function prettyField(field: string): string {
  const cleaned = field.replace(/_/g, " ").trim();
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

export function extractErrorMessage(data: unknown, status?: number): string {
  if (typeof data === "string" && data.trim()) return data;
  if (data && typeof data === "object") {
    const record = data as Record<string, unknown>;
    if (typeof record.detail === "string") return record.detail;
    const parts: string[] = [];
    for (const [field, value] of Object.entries(record)) {
      if (Array.isArray(value)) {
        const messages = value.filter((item) => typeof item === "string");
        if (messages.length) parts.push(`${prettyField(field)}: ${messages.join(" ")}`);
      } else if (typeof value === "string" && value.trim()) {
        parts.push(`${prettyField(field)}: ${value}`);
      } else if (value && typeof value === "object") {
        const nested = extractErrorMessage(value);
        if (nested) parts.push(`${prettyField(field)}: ${nested}`);
      }
    }
    if (parts.length) return parts.join(" · ");
  }
  return status ? `Request failed with status ${status}.` : "Request failed.";
}

export function getAccessToken(): string | null {
  return localStorage.getItem(ACCESS_KEY);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY);
}

export function getStoredUser(): User | null {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    localStorage.removeItem(USER_KEY);
    return null;
  }
}

function emitAuthChange(): void {
  window.dispatchEvent(new Event(AUTH_EVENT));
}

export function subscribeToAuthChanges(handler: () => void): () => void {
  window.addEventListener(AUTH_EVENT, handler);
  return () => window.removeEventListener(AUTH_EVENT, handler);
}

export function storeSession(session: AuthSession): void {
  localStorage.setItem(ACCESS_KEY, session.access);
  localStorage.setItem(REFRESH_KEY, session.refresh);
  localStorage.setItem(USER_KEY, JSON.stringify(session.user));
  emitAuthChange();
}

export function clearSession(): void {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
  emitAuthChange();
}

let refreshInFlight: Promise<string | null> | null = null;

async function refreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;
  const refresh = getRefreshToken();
  if (!refresh) return null;

  refreshInFlight = (async () => {
    try {
      const response = await fetch(`${config.apiBaseUrl}/api/auth/token/refresh/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh }),
      });
      if (!response.ok) {
        clearSession();
        return null;
      }
      const data = (await response.json()) as { access: string; refresh?: string };
      localStorage.setItem(ACCESS_KEY, data.access);
      if (data.refresh) localStorage.setItem(REFRESH_KEY, data.refresh);
      return data.access;
    } catch {
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

interface RequestOptions {
  baseUrl?: string;
  auth?: boolean;
  retryOnUnauthorized?: boolean;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  options: RequestOptions = {},
): Promise<T> {
  const baseUrl = options.baseUrl ?? config.apiBaseUrl;
  const useAuth = options.auth ?? baseUrl === config.apiBaseUrl;

  // Fail fast on the one configuration mistake that produced endless
  // "GET /health 404" warnings in the Django log: the AI health check was
  // pointed at the Django port instead of the AI service. Port 8000 is Django
  // in this stack; leave VITE_AI_BASE_URL unset to use the /ai proxy.
  if (path === "/health" && baseUrl === config.apiBaseUrl && /:\d+$/.test(baseUrl)) {
    throw new ApiError(
      "The AI health check is pointing at the Django API (port 8000). Leave VITE_AI_BASE_URL unset to use the /ai proxy, or set it to the AI service on port 8001.",
      0,
      null,
    );
  }

  const headers = new Headers(init.headers);

  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (useAuth) {
    const token = getAccessToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(`${baseUrl}${path}`, { ...init, headers });
  } catch (caught) {
    if (caught instanceof DOMException && caught.name === "AbortError") {
      throw new ApiError("The request was cancelled.", 0, null);
    }
    throw new ApiError(
      baseUrl === config.aiBaseUrl
        ? "The AI service is not responding yet. It starts with the backend when you run start-all.cmd; wait a few seconds and try again."
        : `The API is unreachable at ${config.apiBaseUrl}. Start the Django server and try again.`,
      0,
      null,
    );
  }

  if (response.status === 401 && useAuth && options.retryOnUnauthorized !== false) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      return request<T>(path, init, { ...options, retryOnUnauthorized: false });
    }
  }

  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }

  if (!response.ok) {
    throw new ApiError(extractErrorMessage(data, response.status), response.status, data);
  }
  return data as T;
}

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const serialised = search.toString();
  return serialised ? `?${serialised}` : "";
}

export const api = {
  auth: {
    async login(identifier: string, password: string): Promise<AuthSession> {
      const session = await request<AuthSession>("/api/auth/login/", {
        method: "POST",
        body: JSON.stringify({ username: identifier.trim(), password }),
      });
      storeSession(session);
      return session;
    },
    register(payload: RegisterPayload): Promise<User> {
      return request<User>("/api/auth/register/", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },
    requestPasswordReset(identifier: string, newPassword: string): Promise<{ detail: string }> {
      return request<{ detail: string }>("/api/auth/password-reset/", {
        method: "POST",
        body: JSON.stringify({ identifier: identifier.trim(), new_password: newPassword }),
      });
    },
    me(): Promise<User> {
      return request<User>("/api/auth/me/");
    },
    users(params: { search?: string; ordering?: string } = {}): Promise<User[]> {
      return request<User[]>(`/api/auth/users/${query(params)}`);
    },
    logout(): void {
      clearSession();
    },
  },

  devices: {
    list(params: { search?: string; ordering?: string } = {}): Promise<Device[]> {
      return request<Device[]>(`/api/devices/${query(params)}`);
    },
    create(payload: { device_uid: string; name: string }): Promise<Device> {
      return request<Device>("/api/devices/", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },
    update(id: number, payload: { device_uid: string; name: string }): Promise<Device> {
      return request<Device>(`/api/devices/${id}/`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
    },
    remove(id: number): Promise<void> {
      return request<void>(`/api/devices/${id}/`, { method: "DELETE" });
    },
    rotateKey(id: number): Promise<{ id: number; device_uid: string; api_key: string; detail: string }> {
      return request(`/api/devices/${id}/rotate-key/`, { method: "POST" });
    },
    summary(): Promise<DeviceSummary> {
      return request<DeviceSummary>("/api/devices/summary/");
    },
  },

  food: {
    list(
      params: {
        device?: number;
        category?: string;
        storage_location?: string;
        status?: string;
        search?: string;
        ordering?: string;
      } = {},
    ): Promise<FoodItem[]> {
      return request<FoodItem[]>(`/api/food/${query(params)}`);
    },
    create(payload: FoodPayload): Promise<FoodItem> {
      return request<FoodItem>("/api/food/", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },
    /** Save an identified image together with its inventory entry. */
    createWithImage(payload: FoodPayload, image: File): Promise<FoodItem> {
      const form = new FormData();
      if (payload.device !== null) form.append("device", String(payload.device));
      form.append("name", payload.name);
      form.append("category", payload.category);
      form.append("quantity", String(payload.quantity));
      form.append("expiry_date", payload.expiry_date);
      form.append("storage_location", payload.storage_location);
      form.append("image", image, image.name);
      return request<FoodItem>("/api/food/", {
        method: "POST",
        body: form,
      });
    },
    /** Storage location and suggested expiry date for a recognised food. */
    storageGuide(food: string): Promise<StorageSuggestion> {
      return request<StorageSuggestion>(
        `/api/food/storage-guide/?food=${encodeURIComponent(food)}`,
      );
    },
    update(id: number, payload: FoodPayload): Promise<FoodItem> {
      return request<FoodItem>(`/api/food/${id}/`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
    },
    remove(id: number): Promise<void> {
      return request<void>(`/api/food/${id}/`, { method: "DELETE" });
    },
  },

  sensors: {
    list(params: { device?: number; ordering?: string } = {}): Promise<SensorLog[]> {
      return request<SensorLog[]>(`/api/sensors/${query(params)}`);
    },
    latest(device?: number): Promise<SensorLog | null> {
      return request<SensorLog | null>(`/api/sensors/latest/${query({ device })}`);
    },
    create(payload: SensorPayload): Promise<SensorLog> {
      return request<SensorLog>("/api/sensors/", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },
  },

  chat: {
    list(): Promise<ChatMessage[]> {
      return request<ChatMessage[]>("/api/chat/");
    },
    send(message: string): Promise<ChatMessage> {
      // The assistant is English-only; ignore any stale language value from an
      // older client and always send the supported code.
      return request<ChatMessage>("/api/chat/", {
        method: "POST",
        body: JSON.stringify({ message, language: "en" }),
      });
    },
    delete(id: number): Promise<void> {
      return request<void>(`/api/chat/${id}/`, { method: "DELETE" });
    },
    clear(): Promise<{ deleted: number }> {
      return request<{ deleted: number }>("/api/chat/clear/", { method: "DELETE" });
    },
  },

  analytics: {
    summary(device?: number): Promise<AnalyticsSummary> {
      return request<AnalyticsSummary>(`/api/analytics/summary/${query({ device })}`);
    },
  },

  ai: {
    health(): Promise<AiHealth> {
      return request<AiHealth>("/health", {}, { baseUrl: config.aiBaseUrl, auth: false });
    },
    metrics(): Promise<AiMetricsResponse> {
      return request<AiMetricsResponse>("/metrics", {}, { baseUrl: config.aiBaseUrl, auth: false });
    },
    classes(): Promise<AiClasses> {
      return request<AiClasses>("/classes", {}, {
        baseUrl: config.aiBaseUrl,
        auth: false,
      });
    },
    predict(file: File, signal?: AbortSignal): Promise<PredictionResult> {
      const form = new FormData();
      form.append("file", file);
      return request<PredictionResult>(
        "/predict",
        { method: "POST", body: form, signal },
        { baseUrl: config.aiBaseUrl, auth: false },
      );
    },
  },
};