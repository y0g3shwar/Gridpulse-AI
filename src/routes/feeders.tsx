import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";

import { DemandChart, Legend } from "@/components/charts";
import { LoadGaugeMeter, ReplayScrubber, TelemetryRadialMeter } from "@/components/grid-meters";
import { LevelBadge, Panel, Stat } from "@/components/panel";
import { Input } from "@/components/ui/input";
import { ALERT_COPY, worstLevel } from "@/lib/alerts";
import {
  CIRCLES,
  currentLoad,
  feederSeries,
  fmtDayTime,
  fmtMw,
  fmtRange,
  fmtTime,
  forecastPeak,
  getFeeder,
  grid,
  NOW_MS,
  STEP_MS,
} from "@/lib/grid-data";
import { useSettings } from "@/lib/settings";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/feeders")({
  validateSearch: (search: Record<string, unknown>): { feeder?: string } => {
    const feeder = search["feeder"];
    return typeof feeder === "string" ? { feeder } : {};
  },
  head: () => ({
    meta: [
      { title: "Feeders | GridPulse AI" },
      { name: "description", content: "Feeder-level 15-minute demand forecasts with prediction ranges, electrical telemetry, and alert thresholds." },
      { property: "og:title", content: "Feeders | GridPulse AI" },
      { property: "og:description", content: "Feeder-level 15-minute demand forecasts with prediction ranges, electrical telemetry, and alert thresholds." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
  }),
  component: Feeders,
});

function Feeders() {
  const search = Route.useSearch();
  const { alerts, thresholdPct } = useSettings();
  const [circle, setCircle] = useState<string>("ALL");
  const [query, setQuery] = useState("");
  const [step, setStep] = useState<number>(0);
  const [playing, setPlaying] = useState<boolean>(false);
  const [speed, setSpeed] = useState<number>(2);
  const feeder = getFeeder(search.feeder) ?? grid.feeders[0];

  const maxStep = Math.max(0, (feeder?.forecast.meanMw.length ?? 96) - 1);
  useEffect(() => {
    setStep(0);
    setPlaying(false);
  }, [feeder?.id]);
  useEffect(() => {
    if (!playing) return;
    const ms = Math.max(90, Math.round(420 / speed));
    const id = window.setInterval(() => {
      setStep((s) => (s >= maxStep ? 0 : s + 1));
    }, ms);
    return () => window.clearInterval(id);
  }, [playing, speed, maxStep]);

  const filteredFeeders = useMemo(() => {
    const q = query.trim().toLowerCase();
    return grid.feeders.filter((f) => {
      if (circle !== "ALL" && f.district !== circle) return false;
      if (!q) return true;
      return (
        f.id.toLowerCase().includes(q) ||
        f.name.toLowerCase().includes(q) ||
        f.district.toLowerCase().includes(q) ||
        (f.division ?? "").toLowerCase().includes(q)
      );
    });
  }, [circle, query]);

  if (!feeder) return null;

  const feederAlerts = alerts.filter((a) => a.feederId === feeder.id);
  const level = worstLevel(feederAlerts);
  const peak = forecastPeak(feeder);
  const now = currentLoad(feeder);
  const temps = feeder.history.tempC;
  const health = feeder.health;
  const holidayToday = grid.meta.holidays.find((h) => h.date === grid.meta.now.slice(0, 10));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold sm:text-3xl">Feeders</h1>
        <p className="mt-1 text-muted-foreground">
          Browse the {grid.feeders.length} representative 11 kV feeders across TPCODL circles to inspect forecasts,
          90% conformal ranges, and smart-meter health.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <div className="space-y-3">
          <Input
            placeholder="Search substation, ID, division..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search feeders"
            className="h-9 bg-card text-sm"
          />
          <div className="flex flex-wrap gap-1">
            {["ALL", ...CIRCLES].map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => setCircle(c)}
                className={cn(
                  "rounded border px-2 py-0.5 text-[11px] font-medium transition-colors hover:bg-accent hover:text-foreground",
                  circle === c ? "border-primary/60 bg-accent text-foreground" : "text-muted-foreground",
                )}
              >
                {c === "ALL" ? "All" : c}
              </button>
            ))}
          </div>
          <nav aria-label="Feeders" className="flex gap-2 overflow-x-auto lg:max-h-[42rem] lg:flex-col lg:overflow-y-auto lg:pr-1">
            {filteredFeeders.map((f) => {
              const fLevel = worstLevel(alerts.filter((a) => a.feederId === f.id));
              const active = f.id === feeder.id;
              return (
                <Link
                  key={f.id}
                  to="/feeders"
                  search={{ feeder: f.id }}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "grid min-w-52 shrink-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-2 rounded-lg border bg-card px-3 py-2.5 transition-colors hover:bg-accent/60 lg:min-w-0",
                    active && "border-primary/60 shadow-glow",
                  )}
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{f.name}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      {f.district} · {f.division ?? f.id} · {f.id}
                    </p>
                  </div>
                  <LevelBadge level={fLevel} />
                </Link>
              );
            })}
            {filteredFeeders.length === 0 ? (
              <p className="px-2 py-4 text-sm text-muted-foreground">No feeders match that filter.</p>
            ) : null}
          </nav>
        </div>

        <div className="min-w-0 space-y-6">
          <div className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-3">
            <div className="min-w-0">
              <h2 className="truncate text-xl font-semibold">
                {feeder.district} · {feeder.name}
              </h2>
              <p className="text-sm text-muted-foreground">
                {feeder.id}
                {feeder.meterCode ? ` (${feeder.meterCode})` : ""}
                {feeder.division ? ` · Div. ${feeder.division}` : ""}
                {feeder.multiplyingFactor ? ` · MF ${feeder.multiplyingFactor}×` : ""} ·{" "}
                <span className="capitalize">{feeder.type}</span> pattern (inferred) · est. limit{" "}
                {feeder.capacityMw.toFixed(1)} MW
                {feeder.annualPeakMw ? ` (annual P99.5 ${feeder.annualPeakMw.toFixed(2)} MW)` : ""}
              </p>
            </div>
            <LevelBadge level={level} />
          </div>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Load now"
              value={fmtMw(now)}
              unit="MW"
              note={`${((now / feeder.capacityMw) * 100).toFixed(0)}% of est. limit`}
            />
            <Stat
              label="Forecast peak"
              value={fmtMw(peak.mw)}
              unit="MW"
              tone={level === "critical" ? "critical" : level === "warning" ? "warning" : "primary"}
              note={`${peak.pct.toFixed(0)}% of est. limit at ${fmtDayTime(peak.t)}`}
            />
            <Stat
              label="Likely range"
              value={`±${fmtMw(feeder.metrics.intervalHalfWidthMw)}`}
              unit="MW"
              note={`${grid.meta.coverageTargetPct.toFixed(0)}% conformal (${feeder.metrics.intervalCoveragePct.toFixed(1)}% hit)`}
            />
            <Stat
              label="Meter temp (48 h)"
              value={`${Math.min(...temps).toFixed(0)}–${Math.max(...temps).toFixed(0)}`}
              unit="°C"
              note={`${health ? `PF ${health.medianPf.toFixed(3)}` : "Terminal temp"}${holidayToday ? ` · ${holidayToday.name}` : ""}`}
            />
          </div>

          <div className="grid gap-6 xl:grid-cols-[19rem_minmax(0,1fr)]">
            <Panel
              title="Feeder load meter"
              hint={`90% upper bound shown as ghost arc at ${fmtTime(NOW_MS + step * STEP_MS)} IST.`}
              className="flex flex-col justify-center"
            >
              <LoadGaugeMeter
                size="md"
                valueMw={feeder.forecast.meanMw[step] ?? now}
                upperMw={feeder.forecast.upperMw[step] ?? now}
                capacityMw={feeder.capacityMw}
                thresholdPct={thresholdPct}
                label={feeder.name}
                sublabel={`Range: ${fmtMw(feeder.forecast.lowerMw[step] ?? now)}–${fmtMw(feeder.forecast.upperMw[step] ?? now)} MW`}
              />
            </Panel>

            <Panel
              title="Demand forecast (MW)"
              hint={`Operational limit is ${feeder.capacityMw.toFixed(1)} MW (28-day P99.5 × 1.04); threshold line is ${thresholdPct}% (${fmtMw((feeder.capacityMw * thresholdPct) / 100)} MW).`}
            >
              <ReplayScrubber
                step={step}
                maxStep={maxStep}
                timestampMs={NOW_MS + step * STEP_MS}
                playing={playing}
                speed={speed}
                onStepChange={(s) => {
                  setPlaying(false);
                  setStep(s);
                }}
                onTogglePlay={() => setPlaying((p) => !p)}
                onSpeedChange={setSpeed}
                onReset={() => {
                  setPlaying(false);
                  setStep(0);
                }}
              />
              <div className="mt-3">
                <DemandChart
                  data={feederSeries(feeder)}
                  nowMs={NOW_MS}
                  activeTimeMs={NOW_MS + step * STEP_MS}
                  capacityMw={feeder.capacityMw}
                  thresholdMw={(feeder.capacityMw * thresholdPct) / 100}
                  height={320}
                />
              </div>
              <div className="mt-3">
                <Legend
                  items={[
                    { label: "Actual", color: "var(--chart-1)" },
                    { label: "Forecast", color: "var(--chart-2)", dashed: true },
                    { label: "90% range", color: "var(--chart-2)", band: true },
                    { label: "Threshold", color: "var(--warning)", dashed: true },
                    { label: "Est. peak limit", color: "var(--destructive)", dashed: true },
                  ]}
                />
              </div>
            </Panel>
          </div>

          {health ? (
            <Panel
              title="Smart-meter electrical health (last 30 days)"
              hint="Animated radial gauges from real 11 kV feeder telemetry (no external weather feed provided in Statement 1)."
            >
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <TelemetryRadialMeter
                  label="Power factor"
                  valueLabel={health.medianPf.toFixed(2)}
                  pct={health.medianPf * 100}
                  tone={health.medianPf >= 0.95 ? "success" : health.medianPf >= 0.9 ? "primary" : "warning"}
                  hint={health.medianPf >= 0.95 ? "Healthy efficiency" : "Check reactive load"}
                />
                <TelemetryRadialMeter
                  label="Phase voltage"
                  valueLabel={`${(health.meanVoltageV / 1000).toFixed(2)}k`}
                  pct={Math.min(100, (health.meanVoltageV / 6900) * 100)}
                  tone={health.meanVoltageV >= 5900 && health.meanVoltageV <= 6700 ? "primary" : "warning"}
                  hint={`${health.meanVoltageV.toFixed(0)} V vs 6.35 kV nom.`}
                />
                <TelemetryRadialMeter
                  label="Current THD-I"
                  valueLabel={`${health.meanThdIPct.toFixed(1)}%`}
                  pct={Math.min(100, (health.meanThdIPct / 15) * 100)}
                  tone={health.meanThdIPct <= 5 ? "success" : health.meanThdIPct <= 8 ? "warning" : "destructive"}
                  hint={health.meanThdIPct <= 5 ? "Low harmonic distortion" : "Elevated harmonics"}
                />
                <TelemetryRadialMeter
                  label="Modem CSQ"
                  valueLabel={health.meanCsq.toFixed(0)}
                  pct={Math.min(100, (health.meanCsq / 31) * 100)}
                  tone={health.meanCsq >= 15 ? "success" : health.meanCsq >= 10 ? "warning" : "destructive"}
                  hint={`Signal strength / 31`}
                />
              </div>
              <div className="mt-3 flex flex-wrap gap-2 text-xs text-muted-foreground">
                <span className="rounded-md border bg-background/40 px-2.5 py-1 font-mono">
                  V unbalance: <strong className="text-foreground">{health.voltageUnbalancePct.toFixed(2)}%</strong>
                </span>
                <span className="rounded-md border bg-background/40 px-2.5 py-1 font-mono">
                  Reverse export: <strong className="text-foreground">{health.exportPct.toFixed(2)}%</strong>
                </span>
                <span className="rounded-md border bg-background/40 px-2.5 py-1 font-mono">
                  Mean terminal temp: <strong className="text-foreground">{health.meanTermTempC.toFixed(1)}°C</strong>
                </span>
              </div>
            </Panel>
          ) : null}

          <Panel title="Alerts for this feeder">
            {feederAlerts.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                The forecast range stays below {thresholdPct}% of the operational peak limit for the next 24 hours.
              </p>
            ) : (
              <ul className="space-y-3">
                {feederAlerts.map((a) => (
                  <li
                    key={a.id}
                    className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-3 rounded-lg border bg-background/40 p-3"
                  >
                    <div className="min-w-0">
                      <p className="font-mono text-sm">{fmtRange(a.startMs, a.endMs)}</p>
                      <p className="mt-1 text-sm text-muted-foreground">
                        Peak {fmtMw(a.peakMw)} MW ({a.peakPct.toFixed(0)}%) at {fmtTime(a.peakMs)}.{" "}
                        {ALERT_COPY[a.level].action}
                      </p>
                    </div>
                    <LevelBadge level={a.level} />
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}
