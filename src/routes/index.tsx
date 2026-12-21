import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { DemandChart, Legend, MonthlyFleetChart } from "@/components/charts";
import { CircleMiniCard, LoadGaugeMeter, ReplayScrubber } from "@/components/grid-meters";
import { LevelBadge, LoadBar, Panel, Stat } from "@/components/panel";
import { ALERT_COPY, worstLevel } from "@/lib/alerts";
import {
  CIRCLES,
  currentLoad,
  fmtDayTime,
  fmtMw,
  fmtRange,
  fmtTime,
  forecastPeak,
  grid,
  NOW_MS,
  peakOf,
  STEP_MS,
  SYSTEM_CAPACITY_MW,
  systemSeries,
} from "@/lib/grid-data";
import { useSettings } from "@/lib/settings";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "Overview | GridPulse AI" },
      { name: "description", content: "System demand now, the 24-hour forecast, and the TPCODL 11 kV feeders most at risk of peak stress." },
      { property: "og:title", content: "Overview | GridPulse AI" },
      { property: "og:description", content: "System demand now, the 24-hour forecast, and the TPCODL 11 kV feeders most at risk of peak stress." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
  }),
  component: Overview,
});

const series = systemSeries();
const systemNow = grid.feeders.reduce((sum, f) => sum + currentLoad(f), 0);
const systemForecast = series.filter((p) => p.t >= NOW_MS).map((p) => p.forecast ?? 0);
const systemPeak = peakOf(systemForecast, NOW_MS);

function Overview() {
  const { alerts, thresholdPct } = useSettings();
  const [circle, setCircle] = useState<string>("ALL");
  const [step, setStep] = useState<number>(0);
  const [playing, setPlaying] = useState<boolean>(false);
  const [speed, setSpeed] = useState<number>(2);

  const maxStep = Math.max(0, systemForecast.length - 1);
  useEffect(() => {
    if (!playing) return;
    const ms = Math.max(90, Math.round(420 / speed));
    const id = window.setInterval(() => {
      setStep((s) => (s >= maxStep ? 0 : s + 1));
    }, ms);
    return () => window.clearInterval(id);
  }, [playing, speed, maxStep]);

  const activeMw = systemForecast[step] ?? systemNow;
  const activeTimeMs = NOW_MS + step * STEP_MS;
  const atRisk = new Set(alerts.filter((a) => a.level !== "watch").map((a) => a.feederId));
  const visibleFeeders = circle === "ALL" ? grid.feeders : grid.feeders.filter((f) => f.district === circle);
  const topAlerts = alerts.slice(0, 5);
  const fleet = grid.fleet;

  return (
    <div className="space-y-6">
      <div className="gp-reveal">
        <h1 className="text-2xl font-semibold sm:text-3xl">Grid overview</h1>
        <p className="mt-1 text-muted-foreground">
          {grid.feeders.length} representative 11 kV feeders across all {CIRCLES.length} TPCODL circles
          {fleet ? ` (${fleet.activeMeters.toLocaleString("en-IN")} active / ${fleet.masterFeeders.toLocaleString("en-IN")} master meters)` : ""}
          — 96-step day-ahead load forecast and operational headroom monitoring.
        </p>
      </div>

      <div className="gp-reveal grid gap-4 sm:grid-cols-2 lg:grid-cols-4" style={{ animationDelay: "60ms" }}>
        <Stat
          label="Cohort demand now"
          value={fmtMw(systemNow, 1)}
          unit="MW"
          note={`${((systemNow / SYSTEM_CAPACITY_MW) * 100).toFixed(0)}% of ${SYSTEM_CAPACITY_MW.toFixed(1)} MW est. limit`}
        />
        <Stat
          label="Forecast peak, next 24 h"
          value={fmtMw(systemPeak.mw, 1)}
          unit="MW"
          tone="primary"
          note={`Expected at ${fmtDayTime(systemPeak.t)}`}
        />
        <Stat
          label="Feeders at risk"
          value={`${atRisk.size} / ${grid.feeders.length}`}
          tone={atRisk.size > 0 ? "warning" : "success"}
          note={`Forecast ≥ ${thresholdPct}% of operational peak limit`}
        />
        <Stat
          label="Forecast error vs. baseline"
          value={`${grid.overall.maeImprovementPct >= 0 ? "−" : "+"}${Math.abs(grid.overall.maeImprovementPct).toFixed(1)}%`}
          tone={grid.overall.maeImprovementPct > 0 ? "success" : "warning"}
          note={`MAE ${grid.overall.model.mae.toFixed(3)} vs. ${grid.overall.baseline.mae.toFixed(3)} MW`}
        />
      </div>

      <div className="gp-reveal grid gap-6 lg:grid-cols-[21rem_minmax(0,1fr)]" style={{ animationDelay: "120ms" }}>
        <Panel
          title="Aggregate Load Meter"
          hint={`Synchronized to ${fmtTime(activeTimeMs)} IST forecast interval.`}
          className="flex flex-col justify-between border-primary/20"
        >
          <div className="my-auto py-2">
            <LoadGaugeMeter
              valueMw={activeMw}
              capacityMw={SYSTEM_CAPACITY_MW}
              thresholdPct={thresholdPct}
              label="25-Feeder Aggregate Demand"
              sublabel={`Headroom: ${fmtMw(Math.max(0, SYSTEM_CAPACITY_MW - activeMw), 1)} MW`}
            />
          </div>
          <div className="mt-4 grid grid-cols-2 gap-2 border-t pt-3 font-mono text-xs">
            <div>
              <p className="text-[10px] uppercase text-muted-foreground">Peak 24 h</p>
              <p className="tabular-nums text-foreground">{fmtMw(systemPeak.mw, 1)} MW</p>
            </div>
            <div className="text-right">
              <p className="text-[10px] uppercase text-muted-foreground">Threshold</p>
              <p className="tabular-nums text-warning">{fmtMw((SYSTEM_CAPACITY_MW * thresholdPct) / 100, 1)} MW</p>
            </div>
          </div>
        </Panel>

        <Panel
          title="Cohort Demand Forecast & Replay (MW)"
          hint="48 h cleaned telemetry and 96-step (24 h) LightGBM forecast trajectory."
        >
          <ReplayScrubber
            step={step}
            maxStep={maxStep}
            timestampMs={activeTimeMs}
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
            <DemandChart data={series} nowMs={NOW_MS} activeTimeMs={activeTimeMs} height={290} />
          </div>
          <div className="mt-3">
            <Legend
              items={[
                { label: "Actual", color: "var(--chart-1)" },
                { label: "Forecast", color: "var(--chart-2)", dashed: true },
                { label: "Replay cursor", color: "var(--primary)" },
              ]}
            />
          </div>
        </Panel>
      </div>

      {fleet ? (
        <Panel
          title="Circle Telemetry Summary"
          hint="Click a circle to filter the feeder loading matrix below. Amber indicates the documented Sep 2026 missing batch."
        >
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {fleet.circles.map((c) => (
              <CircleMiniCard
                key={c.circle}
                circle={c.circle}
                active={circle === c.circle}
                augFeeders={c.augActiveFeeders}
                sepFeeders={c.sepActiveFeeders}
                p99SumMw={c.p99SumMw}
                medianPf={c.medianPf}
                avgTempC={c.avgTempC}
                onClick={() => setCircle((prev) => (prev === c.circle ? "ALL" : c.circle))}
              />
            ))}
          </div>
        </Panel>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-5">
        <Panel
          className="lg:col-span-3"
          title="Feeder loading"
          hint="Forecast peak in the next 24 hours vs. operational peak limit (28-day P99.5 × 1.04)."
        >
          <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="Filter by circle">
            {["ALL", ...CIRCLES].map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => setCircle(c)}
                className={cn(
                  "rounded-md border px-2.5 py-1 text-xs font-medium transition-colors hover:bg-accent hover:text-foreground",
                  circle === c ? "border-primary/60 bg-accent text-foreground" : "text-muted-foreground",
                )}
              >
                {c === "ALL" ? `All circles (${grid.feeders.length})` : c}
              </button>
            ))}
          </div>
          <ul className="max-h-[30rem] divide-y overflow-y-auto pr-1">
            {visibleFeeders.map((f) => {
              const peak = forecastPeak(f);
              const level = worstLevel(alerts.filter((a) => a.feederId === f.id));
              return (
                <li key={f.id}>
                  <Link
                    to="/feeders"
                    search={{ feeder: f.id }}
                    className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 rounded-md px-2 py-3 transition-colors hover:bg-accent/60"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium">
                        {f.district} <span className="text-muted-foreground">· {f.name}</span>
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {f.id} · {f.division ?? "—"} · Peak {fmtMw(peak.mw)} MW at {fmtTime(peak.t)} · est. limit{" "}
                        {f.capacityMw.toFixed(1)} MW
                      </p>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="font-mono text-sm tabular-nums">{peak.pct.toFixed(0)}%</span>
                      <LevelBadge level={level} />
                    </div>
                    <div className="col-span-2">
                      <LoadBar pct={peak.pct} level={level} />
                    </div>
                  </Link>
                </li>
              );
            })}
          </ul>
        </Panel>

        <Panel
          className="lg:col-span-2"
          title="Upcoming alerts"
          hint="Most severe first."
          action={
            <Link to="/alerts" className="text-sm font-medium text-primary hover:underline">
              View all
            </Link>
          }
        >
          {topAlerts.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No feeder is forecast to reach {thresholdPct}% of its operational peak limit in the next 24 hours. Lower
              the threshold in the top bar to inspect tighter headroom windows.
            </p>
          ) : (
            <ul className="space-y-3">
              {topAlerts.map((a) => (
                <li key={a.id} className="rounded-lg border bg-background/40 p-3">
                  <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3">
                    <p className="truncate font-medium">
                      {a.district} · {a.feederName}
                    </p>
                    <LevelBadge level={a.level} />
                  </div>
                  <p className="mt-1 font-mono text-xs text-muted-foreground">
                    {fmtRange(a.startMs, a.endMs)} · peak {a.peakPct.toFixed(0)}%
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">{ALERT_COPY[a.level].action}</p>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      {fleet ? (
        <div className="grid gap-6 lg:grid-cols-5">
          <Panel
            className="lg:col-span-3"
            title="Full TPCODL fleet by circle"
            hint={`Computed across all ${fleet.observedRows.toLocaleString("en-IN")} rows (${fleet.masterFeeders.toLocaleString("en-IN")} master feeders, ${fleet.divisionsCount} divisions, ${fleet.substationsCount} substations). Aug vs. Sep shows the documented Sep 2026 missing batch.`}
          >
            <div className="overflow-x-auto">
              <table className="w-full min-w-[34rem] text-sm">
                <thead className="text-left text-xs uppercase tracking-wider text-muted-foreground">
                  <tr>
                    <th className="pb-2 font-medium">Circle</th>
                    <th className="pb-2 text-right font-medium">Aug active</th>
                    <th className="pb-2 text-right font-medium">Sep active</th>
                    <th className="pb-2 text-right font-medium">P99 sum</th>
                    <th className="pb-2 text-right font-medium">Med. MW</th>
                    <th className="pb-2 text-right font-medium">PF</th>
                  </tr>
                </thead>
                <tbody className="divide-y font-mono tabular-nums">
                  {fleet.circles.map((c) => {
                    const drop = c.sepActiveFeeders < c.augActiveFeeders * 0.85;
                    return (
                      <tr key={c.circle}>
                        <td className="py-2.5 font-sans font-medium">
                          {c.circle}{" "}
                          <span className="font-normal text-muted-foreground">· {c.substations} PSS</span>
                        </td>
                        <td className="py-2.5 text-right">{c.augActiveFeeders}</td>
                        <td className={cn("py-2.5 text-right", drop && "text-warning")}>{c.sepActiveFeeders}</td>
                        <td className="py-2.5 text-right">{c.p99SumMw.toFixed(0)} MW</td>
                        <td className="py-2.5 text-right text-muted-foreground">{c.medianFeederMw.toFixed(2)}</td>
                        <td className="py-2.5 text-right text-muted-foreground">{c.medianPf.toFixed(3)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Panel>

          <Panel
            className="lg:col-span-2"
            title="Seasonal fleet curve"
            hint="Average feeder load (MW) vs. meter terminal temperature (°C), Oct 2025 – Sep 2026."
          >
            <MonthlyFleetChart data={fleet.monthly} />
            <div className="mt-2">
              <Legend
                items={[
                  { label: "Avg MW / feeder", color: "var(--chart-2)" },
                  { label: "Terminal temp (°C)", color: "var(--chart-4)" },
                ]}
              />
            </div>
          </Panel>
        </div>
      ) : null}
    </div>
  );
}
