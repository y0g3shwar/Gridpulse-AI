import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import { findAlerts, sortAlerts, type GridAlert } from "./alerts";
import { grid, parseTs, STEP_MS } from "./grid-data";

export const DEFAULT_THRESHOLD_PCT = 85;
export const MIN_THRESHOLD_PCT = 60;
export const MAX_THRESHOLD_PCT = 100;

interface Settings {
  thresholdPct: number;
  setThresholdPct: (value: number) => void;
  alerts: GridAlert[];
  acknowledged: ReadonlySet<string>;
  toggleAcknowledged: (id: string) => void;
}

const SettingsContext = createContext<Settings | null>(null);

export function alertsForThreshold(thresholdPct: number): GridAlert[] {
  return sortAlerts(
    grid.feeders.flatMap((f) =>
      findAlerts(
        {
          id: f.id,
          name: f.name,
          district: f.district,
          capacityMw: f.capacityMw,
          startMs: parseTs(f.forecast.start),
          stepMs: STEP_MS,
          meanMw: f.forecast.meanMw,
          upperMw: f.forecast.upperMw,
        },
        thresholdPct,
      ),
    ),
  );
}

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [thresholdPct, setThresholdPct] = useState(DEFAULT_THRESHOLD_PCT);
  const [acknowledged, setAcknowledged] = useState<ReadonlySet<string>>(new Set());

  const alerts = useMemo(() => alertsForThreshold(thresholdPct), [thresholdPct]);
  const toggleAcknowledged = useCallback((id: string) => {
    setAcknowledged((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const value = useMemo(
    () => ({ thresholdPct, setThresholdPct, alerts, acknowledged, toggleAcknowledged }),
    [thresholdPct, alerts, acknowledged, toggleAcknowledged],
  );
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export function useSettings(): Settings {
  const ctx = useContext(SettingsContext);
  if (!ctx) throw new Error("useSettings must be used inside SettingsProvider");
  return ctx;
}
