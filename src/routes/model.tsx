import { createFileRoute, Link } from "@tanstack/react-router";
import { useState } from "react";

import { BacktestChart, Legend, type BacktestPoint } from "@/components/charts";
import { PipelineFlow } from "@/components/grid-meters";
import { PredictionWorkbench } from "@/components/prediction-workbench";
import { Panel, Stat } from "@/components/panel";
import { CIRCLES, fmtDay, getFeeder, grid, parseTs, STEP_MS, type Feeder, type SplitInfo } from "@/lib/grid-data";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/model")({
  validateSearch: (search: Record<string, unknown>): { feeder?: string } => {
    const feeder = search["feeder"];
    return typeof feeder === "string" ? { feeder } : {};
  },
  head: () => ({
    meta: [
      { title: "Model performance | GridPulse AI" },
      { name: "description", content: "LightGBM evaluated on August 2026 of the real TPCODL 11 kV dataset against a 4-week seasonal-average baseline." },
      { property: "og:title", content: "Model performance | GridPulse AI" },
      { property: "og:description", content: "LightGBM evaluated on August 2026 of the real TPCODL 11 kV dataset against a 4-week seasonal-average baseline." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
  }),
  component: Model,
});

function backtestPoints(feeder: Feeder): BacktestPoint[] {
  const start = parseTs(feeder.backtest.start);
  return feeder.backtest.actualMw.map((actual, i) => ({
    t: start + i * STEP_MS,
    actual,
    model: feeder.backtest.modelMw[i] ?? actual,
    baseline: feeder.backtest.baselineMw[i] ?? actual,
  }));
}

function splitLabel(s: SplitInfo): string {
  return `${fmtDay(parseTs(s.from))} – ${fmtDay(parseTs(s.to))}`;
}

function Model() {
  const search = Route.useSearch();
  const [circle, setCircle] = useState<string>("ALL");
  const feeder = getFeeder(search.feeder) ?? grid.feeders[0];
  const { overall, meta, fleet } = grid;
  const q = overall.quality;
  const topFeatures = overall.featureImportance.slice(0, 12);
  const maxGain = Math.max(...topFeatures.map((f) => f.gainPct));
  const splits = [
    { name: "Train (official train/)", info: meta.splits.train },
    { name: "Tune (official train/)", info: meta.splits.tune },
    { name: "Calibrate (official train/)", info: meta.splits.calibration },
    { name: "Validation (Aug val/, NOT final test)", info: meta.splits.test },
  ];
  const totalRows = splits.reduce((sum, s) => sum + s.info.rows, 0);
  const tableFeeders = circle === "ALL" ? grid.feeders : grid.feeders.filter((f) => f.district === circle);
  if (!feeder) return null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold sm:text-3xl">Model performance</h1>
          <p className="mt-1 text-muted-foreground">
            {meta.model}, {meta.trees} trees across {grid.feeders.length} real TPCODL 11 kV feeders. Validation/backtest
            scored on {splitLabel(meta.splits.test)} (official <span className="font-mono">val/</span> month,{" "}
            <strong className="text-foreground">not</strong> the withheld October 2026 official test set) against a 4-week
            same-weekday historical average.
          </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat
          label="MAE"
          value={overall.model.mae.toFixed(3)}
          unit="MW"
          tone="primary"
          note={`Baseline ${overall.baseline.mae.toFixed(3)} MW · ${overall.maeImprovementPct >= 0 ? `${overall.maeImprovementPct.toFixed(1)}% lower` : `${Math.abs(overall.maeImprovementPct).toFixed(1)}% higher`}`}
        />
        <Stat
          label="RMSE"
          value={overall.model.rmse.toFixed(3)}
          unit="MW"
          note={`Baseline ${overall.baseline.rmse.toFixed(3)} MW · ${overall.rmseImprovementPct.toFixed(1)}% lower`}
        />
        <Stat
          label="MAPE"
          value={overall.model.mape.toFixed(1)}
          unit="%"
          note={
            overall.model.wape !== undefined
              ? `WAPE ${overall.model.wape.toFixed(1)}% · Bias ${overall.model.biasMw !== undefined ? `${overall.model.biasMw >= 0 ? "+" : ""}${overall.model.biasMw.toFixed(3)}` : "0.000"} MW`
              : `Baseline ${overall.baseline.mape.toFixed(1)}% (>0.05 MW intervals)`
          }
        />
        <Stat
          label="Interval coverage"
          value={overall.intervalCoveragePct.toFixed(1)}
          unit="%"
          note={`Target ${meta.coverageTargetPct.toFixed(0)}% · ±${overall.intervalHalfWidthMw.toFixed(2)} MW avg half-width`}
        />
      </div>

      <Panel
        title="Forecasting Pipeline Architecture"
        hint="Six-stage ingestion, cleaning, zero-leakage feature engineering, LightGBM inference, conformal calibration, and risk classification."
        className="gp-reveal border-primary/20"
      >
        <PipelineFlow data={grid} />
      </Panel>

      <Panel
        title="Single-Interval Inference & Decision Trace"
        hint="Deterministic step-by-step audit of lagged telemetry inputs, GBDT ensemble evaluation, split-conformal bounds, and threshold rule logic."
        className="gp-reveal border-destructive/20"
      >
        <PredictionWorkbench initialFeederId={feeder.id} />
      </Panel>

      {overall.baselines && overall.baselines.length > 0 ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <Panel
            title="Baseline comparison (August 2026)"
            hint="All models scored on the exact same untouched August 2026 test rows and timestamps."
          >
            <div className="overflow-x-auto">
              <table className="w-full min-w-[28rem] text-sm">
                <thead className="text-left text-xs uppercase tracking-wider text-muted-foreground">
                  <tr>
                    <th className="pb-2 font-medium">Model / Baseline</th>
                    <th className="pb-2 text-right font-medium">MAE</th>
                    <th className="pb-2 text-right font-medium">RMSE</th>
                    <th className="pb-2 text-right font-medium">WAPE</th>
                    <th className="pb-2 text-right font-medium">Peak MAE</th>
                    <th className="pb-2 text-right font-medium">Bias</th>
                  </tr>
                </thead>
                <tbody className="divide-y font-mono tabular-nums">
                  {overall.baselines.map((b) => (
                    <tr key={b.key} className={b.key === "lightgbm" ? "bg-primary/5 font-medium" : ""}>
                      <td className="py-2 font-sans">{b.label}</td>
                      <td className="py-2 text-right">{b.mae.toFixed(3)}</td>
                      <td className="py-2 text-right text-muted-foreground">{b.rmse.toFixed(3)}</td>
                      <td className="py-2 text-right text-muted-foreground">{b.wape.toFixed(1)}%</td>
                      <td className="py-2 text-right text-muted-foreground">{b.peakMaeMw.toFixed(3)}</td>
                      <td className="py-2 text-right text-muted-foreground">
                        {b.biasMw >= 0 ? "+" : ""}
                        {b.biasMw.toFixed(3)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>

          {overall.horizonMetrics && overall.horizonMetrics.length > 0 ? (
            <Panel
              title="Accuracy by forecast horizon"
              hint="Error and 90% conformal interval coverage from 15 minutes ahead through 24 hours ahead."
            >
              <div className="overflow-x-auto">
                <table className="w-full min-w-[26rem] text-sm">
                  <thead className="text-left text-xs uppercase tracking-wider text-muted-foreground">
                    <tr>
                      <th className="pb-2 font-medium">Horizon</th>
                      <th className="pb-2 text-right font-medium">MAE</th>
                      <th className="pb-2 text-right font-medium">vs. Base</th>
                      <th className="pb-2 text-right font-medium">Coverage</th>
                      <th className="pb-2 text-right font-medium">Half-width</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y font-mono tabular-nums">
                    {overall.horizonMetrics.map((h) => (
                      <tr key={h.steps}>
                        <td className="py-2 font-sans">{h.window}</td>
                        <td className="py-2 text-right">{h.mae.toFixed(3)}</td>
                        <td className={cn("py-2 text-right", h.maeImprovementPct >= 0 ? "text-success" : "text-warning")}>
                          {h.maeImprovementPct >= 0 ? "−" : "+"}
                          {Math.abs(h.maeImprovementPct).toFixed(1)}%
                        </td>
                        <td className="py-2 text-right">{h.intervalCoveragePct.toFixed(1)}%</td>
                        <td className="py-2 text-right text-muted-foreground">±{h.intervalHalfWidthMw.toFixed(2)} MW</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>
          ) : null}
        </div>
      ) : null}

      <Panel
        title="Chronological split"
        hint="No shuffling and zero future leakage: every lag feature and meter telemetry input is strictly ≥ 24 h old (compatible with withheld Oct 2026 test targets)."
      >
        <div className="flex h-3 overflow-hidden rounded-full">
          {splits.map((s, i) => (
            <div
              key={s.name}
              className={cn(["bg-chart-1/60", "bg-chart-3", "bg-chart-4", "bg-chart-2"][i])}
              style={{ width: `${(s.info.rows / totalRows) * 100}%` }}
            />
          ))}
        </div>
        <dl className="mt-4 grid gap-4 sm:grid-cols-4">
          {splits.map((s, i) => (
            <div key={s.name}>
              <dt className="flex items-center gap-2 text-sm font-medium">
                <span className={cn("size-2.5 rounded-full", ["bg-chart-1/60", "bg-chart-3", "bg-chart-4", "bg-chart-2"][i])} />
                {s.name}
              </dt>
              <dd className="mt-1 text-sm text-muted-foreground">
                {splitLabel(s.info)}
                <br />
                <span className="font-mono">{s.info.rows.toLocaleString("en-IN")}</span> rows
              </dd>
            </div>
          ))}
        </dl>
        {fleet ? (
          <p className="mt-4 rounded-lg border bg-background/40 px-3 py-2 text-xs text-muted-foreground">
            <strong className="text-foreground">Why August 2026 is the primary cutoff:</strong> September 2026 in the
            source dataset is missing one delivery batch (Paradeep drops from 180 active meters to 0; Dhenkanal drops
            from 227 to 100; Sep 10 &amp; 18 have major gaps). The official October 2026 test file (
            {fleet.testWindow.rows.toLocaleString("en-IN")} rows, {fleet.testWindow.meters.toLocaleString("en-IN")}{" "}
            meters) has all target readings withheld by the organisers.
          </p>
        ) : null}
      </Panel>

      <Panel
        title={`Backtest: ${feeder.district} · ${feeder.name}`}
        hint="Last 3 days of August 2026, in MW. Every 15-minute point was forecast a full day ahead."
      >
        <div className="mb-4 flex gap-2 overflow-x-auto pb-1" role="group" aria-label="Feeder for backtest">
          {grid.feeders.map((f) => (
            <Link
              key={f.id}
              to="/model"
              search={{ feeder: f.id }}
              resetScroll={false}
              aria-current={f.id === feeder.id ? "true" : undefined}
              className={cn(
                "shrink-0 rounded-md border px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-foreground",
                f.id === feeder.id && "border-primary/60 bg-accent text-foreground",
              )}
            >
              {f.district} · {f.id}
            </Link>
          ))}
        </div>
        <BacktestChart data={backtestPoints(feeder)} />
        <div className="mt-3">
          <Legend
            items={[
              { label: "Actual", color: "var(--chart-1)" },
              { label: "LightGBM", color: "var(--chart-2)" },
              { label: "Seasonal average", color: "var(--chart-3)" },
            ]}
          />
        </div>
      </Panel>

      <div className="grid gap-6 lg:grid-cols-5">
        <Panel className="lg:col-span-3" title="Accuracy by feeder" hint="Mean absolute error on August 2026.">
          <div className="mb-3 flex flex-wrap gap-1.5">
            {["ALL", ...CIRCLES].map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => setCircle(c)}
                className={cn(
                  "rounded border px-2 py-0.5 text-xs font-medium transition-colors hover:bg-accent hover:text-foreground",
                  circle === c ? "border-primary/60 bg-accent text-foreground" : "text-muted-foreground",
                )}
              >
                {c === "ALL" ? `All (${grid.feeders.length})` : c}
              </button>
            ))}
          </div>
          <div className="max-h-[28rem] overflow-auto">
            <table className="w-full min-w-[36rem] text-sm">
              <thead className="sticky top-0 bg-card text-left text-xs uppercase tracking-wider text-muted-foreground">
                <tr>
                  <th className="pb-2 font-medium">Feeder</th>
                  <th className="pb-2 text-right font-medium">LightGBM</th>
                  <th className="pb-2 text-right font-medium">Baseline</th>
                  <th className="pb-2 text-right font-medium">Change</th>
                  <th className="pb-2 text-right font-medium">Coverage</th>
                </tr>
              </thead>
              <tbody className="divide-y font-mono tabular-nums">
                {tableFeeders.map((f) => {
                  const better = f.metrics.maeImprovementPct > 0;
                  return (
                    <tr key={f.id}>
                      <td className="py-2 font-sans">
                        <Link
                          to="/model"
                          search={{ feeder: f.id }}
                          resetScroll={false}
                          className="hover:text-primary hover:underline"
                        >
                          {f.name}
                        </Link>{" "}
                        <span className="text-xs capitalize text-muted-foreground">
                          · {f.district} · {f.type}
                        </span>
                      </td>
                      <td className="py-2 text-right">{f.metrics.model.mae.toFixed(3)} MW</td>
                      <td className="py-2 text-right text-muted-foreground">{f.metrics.baseline.mae.toFixed(3)} MW</td>
                      <td className={cn("py-2 text-right", better ? "text-success" : "text-warning")}>
                        {better ? "−" : "+"}
                        {Math.abs(f.metrics.maeImprovementPct).toFixed(1)}%
                      </td>
                      <td className="py-2 text-right">{f.metrics.intervalCoveragePct.toFixed(1)}%</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel className="lg:col-span-2" title="What drives the forecast" hint="Share of model gain, top 12 inputs.">
          <ul className="space-y-2.5">
            {topFeatures.map((f) => (
              <li key={f.feature}>
                <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-3 text-sm">
                  <span className="truncate">{f.feature}</span>
                  <span className="font-mono tabular-nums text-muted-foreground">{f.gainPct.toFixed(1)}%</span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted">
                  <div className="h-full rounded-full bg-primary" style={{ width: `${(f.gainPct / maxGain) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </Panel>
      </div>

      <Panel
        title="Data quality & cleaning (25-feeder cohort)"
        hint={`${q.rawRows.toLocaleString("en-IN")} raw readings checked before training. ${q.repaired.toLocaleString("en-IN")} intervals repaired (${((q.repaired / q.cleanRows) * 100).toFixed(1)}% of cleaned grid).`}
      >
        <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {[
            { label: "Missing intervals filled", value: q.missing },
            { label: "De-energized zero outages (V≈0)", value: q.outages ?? 0 },
            { label: "Energized zero-load (V>100 V)", value: q.noLoad ?? 0 },
            { label: "Spikes / dropouts repaired", value: q.anomalies },
            { label: "Stuck-sensor readings repaired", value: q.stuck },
          ].map((item) => (
            <div key={item.label} className="rounded-lg border bg-background/40 p-3">
              <dd className="font-mono text-2xl tabular-nums">{item.value.toLocaleString("en-IN")}</dd>
              <dt className="mt-1 text-xs text-muted-foreground">{item.label}</dt>
            </div>
          ))}
        </dl>
      </Panel>

      {fleet ? (
        <Panel
          title="CT multiplying-factor verification (June 2026)"
          hint={fleet.scalingNote}
        >
          <div className="overflow-x-auto">
            <table className="w-full min-w-[32rem] text-sm">
              <thead className="text-left text-xs uppercase tracking-wider text-muted-foreground">
                <tr>
                  <th className="pb-2 font-medium">CT MF</th>
                  <th className="pb-2 text-right font-medium">Meters</th>
                  <th className="pb-2 text-right font-medium">Med. raw kWh</th>
                  <th className="pb-2 text-right font-medium">Med. scaled MW</th>
                  <th className="pb-2 text-right font-medium">Med. I sec (A)</th>
                  <th className="pb-2 text-right font-medium">Med. I pri (A)</th>
                </tr>
              </thead>
              <tbody className="divide-y font-mono tabular-nums">
                {fleet.mfScalingProof.map((row) => (
                  <tr key={row.mf}>
                    <td className="py-2">{row.mf}×</td>
                    <td className="py-2 text-right">{row.meters}</td>
                    <td className="py-2 text-right text-muted-foreground">{row.medRawKwh.toFixed(2)}</td>
                    <td className="py-2 text-right text-primary">{row.medScaledMw.toFixed(2)} MW</td>
                    <td className="py-2 text-right text-muted-foreground">{row.medISec.toFixed(2)}</td>
                    <td className="py-2 text-right">{row.medIPri.toFixed(1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      ) : null}
    </div>
  );
}
