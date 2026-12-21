import { Link } from "@tanstack/react-router";
import { RefreshCw } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { fmtDayTime, grid, NOW_MS, parseTs } from "@/lib/grid-data";
import { fetchRuntimeStatus, triggerForecastRefresh, type RuntimeStatus } from "@/lib/runtime-api";
import { MAX_THRESHOLD_PCT, MIN_THRESHOLD_PCT, useSettings } from "@/lib/settings";
import { cn } from "@/lib/utils";

const NAV = [
  { to: "/", label: "Overview" },
  { to: "/feeders", label: "Feeders" },
  { to: "/alerts", label: "Alerts" },
  { to: "/model", label: "Model" },
] as const;

function Logo() {
  return (
    <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary/15 shadow-glow">
      <svg viewBox="0 0 64 64" className="size-6" aria-hidden="true">
        <path
          d="M6 34h13l5-17 9 32 7-23 4 8h14"
          fill="none"
          stroke="var(--primary)"
          strokeWidth="5.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </span>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { thresholdPct, setThresholdPct, alerts, acknowledged } = useSettings();
  const [runtime, setRuntime] = useState<RuntimeStatus | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNote, setRefreshNote] = useState<string | null>(null);
  const openAlerts = alerts.filter((a) => !acknowledged.has(a.id) && a.level !== "watch").length;

  const handleRefresh = async () => {
    setRefreshing(true);
    setRefreshNote(null);
    try {
      await triggerForecastRefresh();
      const updated = await fetchRuntimeStatus();
      setRuntime(updated);
      setRefreshNote("Forecast refreshed");
    } catch {
      setRefreshNote("API offline");
    } finally {
      setRefreshing(false);
      window.setTimeout(() => setRefreshNote(null), 3500);
    }
  };

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    const poll = () => {
      fetchRuntimeStatus(controller.signal)
        .then((status) => {
          if (active) setRuntime(status);
        })
        .catch(() => {
          if (active) setRuntime(null);
        });
    };
    poll();
    const timer = window.setInterval(poll, 30_000);
    return () => {
      active = false;
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b bg-background/85 backdrop-blur-md">
        <div
          className="h-[2px] w-full bg-gradient-to-r from-primary via-primary/40 to-destructive/80"
          aria-hidden="true"
        />
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-3 px-4 py-3 sm:px-6">
          <Link to="/" className="flex items-center gap-3">
            <Logo />
            <span className="font-display text-lg font-semibold tracking-tight">
              GridPulse <span className="text-primary">AI</span>
              <span className="ml-1.5 inline-block size-1.5 rounded-full bg-destructive align-middle shadow-[0_0_8px_var(--destructive)]" />
            </span>
          </Link>

          <nav aria-label="Main" className="order-3 -mx-1 flex w-full gap-1 overflow-x-auto md:order-none md:w-auto">
            {NAV.map((item) => (
              <Link
                key={item.to}
                to={item.to}
                activeOptions={{ exact: item.to === "/" }}
                className="flex shrink-0 items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-foreground"
                activeProps={{ className: "bg-accent text-foreground" }}
              >
                {item.label}
                {item.to === "/alerts" && openAlerts > 0 ? (
                  <span className="rounded-full bg-warning px-1.5 font-mono text-xs text-primary-foreground">
                    {openAlerts}
                  </span>
                ) : null}
              </Link>
            ))}
          </nav>

          <div className="ml-auto flex items-center gap-3">
            <label htmlFor="threshold" className="text-sm text-muted-foreground">
              Alert threshold
            </label>
            <Slider
              id="threshold"
              aria-label="Alert threshold, percent of feeder capacity"
              className="w-28 sm:w-40"
              min={MIN_THRESHOLD_PCT}
              max={MAX_THRESHOLD_PCT}
              step={1}
              value={[thresholdPct]}
              onValueChange={(v) => setThresholdPct(v[0] ?? thresholdPct)}
            />
            <span className="w-12 font-mono text-sm tabular-nums" data-testid="threshold-value">
              {thresholdPct}%
            </span>
          </div>
        </div>
        <div className="border-t bg-muted/40">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-3 gap-y-1 px-4 py-1.5 text-xs text-muted-foreground sm:px-6">
            {(() => {
              const mode =
                runtime?.dataMode ??
                grid.meta.dataMode ??
                (grid.meta.source === "synthetic" ? "simulated" : "replay");
              const modeLabel =
                mode === "live"
                  ? "LIVE"
                  : mode === "simulated"
                    ? "SIMULATED"
                    : mode === "stale"
                      ? "STALE / OFFLINE"
                      : "HISTORICAL REPLAY";
              const modeTone =
                mode === "live"
                  ? "border-success/50 bg-success/10 text-success"
                  : mode === "stale"
                    ? "border-destructive/50 bg-destructive/10 text-destructive"
                    : "border-warning/50 bg-warning/10 text-warning";
              return (
                <span className={cn("inline-flex items-center gap-1.5 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold tracking-wide", modeTone)}>
                  <span className="gp-pulse-dot size-1.5 rounded-full bg-current" />
                  {modeLabel}
                </span>
              );
            })()}
            <span>
              {grid.meta.source === "synthetic"
                ? "Synthetic demo data, not live grid readings."
                : `${grid.meta.datasetName ?? "Real utility dataset"}${grid.fleet ? ` · ${grid.fleet.activeMeters.toLocaleString("en-IN")} active feeders (${grid.feeders.length}-feeder cohort)` : ""}`}
            </span>
            <span>
              Data as of{" "}
              <span className="font-mono">
                {fmtDayTime(parseTs(runtime?.dataAsOf ?? grid.meta.dataAsOf ?? grid.meta.dataEnd))}
              </span>{" "}
              IST
            </span>
            <span>
              Forecast origin{" "}
              <span className="font-mono">
                {fmtDayTime(parseTs(runtime?.forecastOrigin ?? grid.meta.now) || NOW_MS)}
              </span>{" "}
              IST (96 × 15 min)
            </span>
            {(runtime?.modelVersion ?? grid.meta.modelVersion) ? (
              <span className="font-mono text-[11px]">{runtime?.modelVersion ?? grid.meta.modelVersion}</span>
            ) : null}
            <span className={cn("inline-flex items-center gap-1 font-mono text-[11px]", runtime ? "text-success" : "text-muted-foreground")}>
              <span className={cn("size-1.5 rounded-full", runtime ? "bg-success" : "bg-muted-foreground/60")} />
              {runtime ? "API connected" : "Snapshot fallback"}
            </span>
            {runtime ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleRefresh}
                disabled={refreshing}
                className="h-6 gap-1 px-2 font-mono text-[10px]"
              >
                <RefreshCw className={cn("size-3", refreshing && "animate-spin")} />
                {refreshing ? "Running..." : "Run Forecast"}
              </Button>
            ) : null}
            {refreshNote ? (
              <span className="font-mono text-[10px] text-primary">{refreshNote}</span>
            ) : null}
            {(runtime?.generatedAt ?? grid.meta.generatedAt) ? (
              <span className="ml-auto hidden sm:inline">
                Generated{" "}
                <span className="font-mono">
                  {(runtime?.generatedAt ?? grid.meta.generatedAt ?? "").replace("T", " ").slice(0, 16)} UTC
                </span>
              </span>
            ) : null}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 sm:py-8">{children}</main>
    </div>
  );
}
