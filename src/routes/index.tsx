import { createFileRoute, Link } from "@tanstack/react-router";
import { useState } from "react";

import { DemandChart, Legend, MonthlyFleetChart } from "@/components/charts";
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
  const atRisk = new Set(alerts.filter((a) => a.level !== "watch").map((a) => a.feederId));
  const visibleFeeders = circle === "ALL" ? grid.feeders : grid.feeders.filter((f) => f.district === circle);
  const topAlerts = alerts.slice(0, 5);
  const fleet = grid.fleet;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold sm:text-3xl">Grid overview</h1>
        <p className="mt-1 text-muted-foreground">
          {grid.feeders.length} representative 11 kV feeders across all {CIRCLES.length} TPCODL circles
          {fleet ? ` (from ${fleet.activeMeters.toLocaleString("en-IN")} active / ${fleet.masterFeeders.toLocaleString("en-IN")} master feeders)` : ""}
          , forecast for the next 24 hours.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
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

      <Panel
        title="Cohort demand (MW)"
        hint="Last 48 hours of cleaned 15-minute readings and the 24-hour forecast, all 25 representative feeders combined (scaled by CT multiplying factor)."
      >
        <DemandChart data={series} nowMs={NOW_MS} />
        <div className="mt-3">
          <Legend
            items={[
              { label: "Actual", color: "var(--chart-1)" },
              { label: "Forecast", color: "var(--chart-2)", dashed: true },
            ]}
          />
        </div>
      </Panel>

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
