/**
 * Alert rules for the forecast horizon.
 *
 *   critical  forecast demand reaches the feeder's rated capacity
 *   warning   forecast demand reaches the operator's threshold (% of capacity)
 *   watch     forecast stays below the threshold, but the upper bound of the
 *             90 % prediction interval reaches it
 *
 * Consecutive 15-minute intervals at risk are merged into one alert window,
 * which takes the most severe level seen inside it.
 */
export type AlertLevel = "critical" | "warning" | "watch";

const RANK: Record<AlertLevel, number> = { watch: 1, warning: 2, critical: 3 };

export interface AlertInput {
  id: string;
  name: string;
  district: string;
  capacityMw: number;
  startMs: number;
  stepMs: number;
  meanMw: number[];
  upperMw: number[];
}

export interface GridAlert {
  id: string;
  feederId: string;
  feederName: string;
  district: string;
  level: AlertLevel;
  startMs: number;
  endMs: number;
  peakMw: number;
  peakMs: number;
  peakPct: number;
  capacityMw: number;
}

export function levelAt(
  meanMw: number,
  upperMw: number,
  capacityMw: number,
  thresholdPct: number,
): AlertLevel | null {
  const limit = (capacityMw * thresholdPct) / 100;
  if (meanMw >= capacityMw) return "critical";
  if (meanMw >= limit) return "warning";
  if (upperMw >= limit) return "watch";
  return null;
}

export function findAlerts(input: AlertInput, thresholdPct: number): GridAlert[] {
  const alerts: GridAlert[] = [];
  let open: GridAlert | null = null;

  input.meanMw.forEach((mean, i) => {
    const level = levelAt(mean, input.upperMw[i] ?? mean, input.capacityMw, thresholdPct);
    const t = input.startMs + i * input.stepMs;
    if (level === null) {
      open = null;
      return;
    }
    if (open === null) {
      open = {
        id: `${input.id}-${t}`,
        feederId: input.id,
        feederName: input.name,
        district: input.district,
        level,
        startMs: t,
        endMs: t + input.stepMs,
        peakMw: mean,
        peakMs: t,
        peakPct: (mean / input.capacityMw) * 100,
        capacityMw: input.capacityMw,
      };
      alerts.push(open);
      return;
    }
    open.endMs = t + input.stepMs;
    if (RANK[level] > RANK[open.level]) open.level = level;
    if (mean > open.peakMw) {
      open.peakMw = mean;
      open.peakMs = t;
      open.peakPct = (mean / input.capacityMw) * 100;
    }
  });
  return alerts;
}

export function sortAlerts(alerts: GridAlert[]): GridAlert[] {
  return [...alerts].sort((a, b) => RANK[b.level] - RANK[a.level] || a.startMs - b.startMs);
}

export function worstLevel(alerts: GridAlert[]): AlertLevel | null {
  let worst: AlertLevel | null = null;
  for (const a of alerts) {
    if (worst === null || RANK[a.level] > RANK[worst]) worst = a.level;
  }
  return worst;
}

export const ALERT_COPY: Record<AlertLevel, { label: string; action: string }> = {
  critical: {
    label: "Critical",
    action: "Forecast reaches rated capacity. Arrange load transfer or demand response before the window opens.",
  },
  warning: {
    label: "Warning",
    action: "Forecast crosses your threshold. Check transfer capacity on neighbouring feeders.",
  },
  watch: {
    label: "Watch",
    action: "Only the upper bound of the forecast range crosses your threshold. Monitor the next update.",
  },
};
