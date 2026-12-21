import { z } from "zod";

/**
 * Optional runtime API client for connecting the dashboard to ml/api.py.
 * Never embeds API keys in the browser (no secret VITE_* keys).
 * Falls back cleanly to the static snapshot when no runtime API is running.
 */
export const RuntimeStatusSchema = z.object({
  status: z.string(),
  modelVersion: z.string(),
  dataMode: z.enum(["replay", "live", "simulated", "stale"]),
  isStale: z.boolean(),
  staleWarning: z.string().nullable().optional(),
  dataAsOf: z.string().nullable().optional(),
  forecastOrigin: z.string().nullable().optional(),
  generatedAt: z.string().nullable().optional(),
  timezone: z.string(),
  units: z.string(),
  horizonSteps: z.number(),
  cohortSize: z.number(),
  lastRefreshAt: z.string().nullable().optional(),
  lastRefreshError: z.string().nullable().optional(),
  evaluationLabel: z.string().optional(),
  officialTestStatus: z.string().optional(),
});

export type RuntimeStatus = z.infer<typeof RuntimeStatusSchema>;

export const API_BASE_URL: string =
  (typeof import.meta !== "undefined" && (import.meta.env?.["VITE_GRIDPULSE_API_URL"] as string | undefined)) ||
  "http://127.0.0.1:8000";

export async function fetchRuntimeStatus(signal?: AbortSignal): Promise<RuntimeStatus> {
  const res = await fetch(`${API_BASE_URL}/api/v1/status`, signal ? { signal } : undefined);
  if (!res.ok) {
    throw new Error(`API status HTTP ${res.status}`);
  }
  const json: unknown = await res.json();
  return RuntimeStatusSchema.parse(json);
}

export interface RefreshResult {
  status: string;
  durationMs?: number;
  inferenceMs?: number;
  alertsCount?: number;
  feedersSucceeded?: number;
  dataAsOf?: string | null;
  error?: string;
}

export async function triggerForecastRefresh(): Promise<RefreshResult> {
  const res = await fetch(`${API_BASE_URL}/api/v1/forecast/refresh`, { method: "POST" });
  const json = (await res.json()) as {
    status?: string;
    durationMs?: number;
    alertsCount?: number;
    meta?: { inferenceMs?: number; feedersSucceeded?: number; dataAsOf?: string | null };
    error?: string;
  };
  if (!res.ok) {
    throw new Error(json.error ?? `Refresh HTTP ${res.status}`);
  }
  const out: RefreshResult = { status: json.status ?? "ok" };
  if (json.durationMs !== undefined) out.durationMs = json.durationMs;
  if (json.meta?.inferenceMs !== undefined) out.inferenceMs = json.meta.inferenceMs;
  if (json.alertsCount !== undefined) out.alertsCount = json.alertsCount;
  if (json.meta?.feedersSucceeded !== undefined) out.feedersSucceeded = json.meta.feedersSucceeded;
  if (json.meta?.dataAsOf !== undefined) out.dataAsOf = json.meta.dataAsOf;
  return out;
}
