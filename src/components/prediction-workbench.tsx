import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  Database,
  Layers,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { levelAt } from "@/lib/alerts";
import { fmtDayTime, fmtMw, fmtTime, grid, NOW_MS, STEP_MS } from "@/lib/grid-data";
import { triggerForecastRefresh, type RefreshResult } from "@/lib/runtime-api";
import { useSettings } from "@/lib/settings";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";

const STEPS_META = [
  { key: "input", title: "1. Ingest & Scale", icon: Database },
  { key: "features", title: "2. 45 Lag Features", icon: Layers },
  { key: "lgbm", title: "3. LightGBM (176 Trees)", icon: Cpu },
  { key: "conformal", title: "4. 90% Conformal Band", icon: Sparkles },
  { key: "alert", title: "5. Alert Rule Engine", icon: AlertTriangle },
] as const;

/**
 * Interactive step-by-step ML prediction trace workbench.
 * Walks visually through how GridPulse turns real feeder meter readings into
 * a 96-step LightGBM forecast, 90% uncertainty interval, and overload decision.
 * When ml/api.py is running, "Run Live API" invokes real backend inference.
 */
export function PredictionWorkbench({
  initialFeederId,
  externalStep,
}: {
  initialFeederId?: string;
  externalStep?: number;
}) {
  const { thresholdPct } = useSettings();
  const [feederId, setFeederId] = useState<string>(initialFeederId ?? grid.feeders[0]?.id ?? "");
  const [slot, setSlot] = useState<number>(externalStep ?? 76); // default 19:00 evening peak
  const [activeStage, setActiveStage] = useState<number>(4); // 0..4, starts complete so readable immediately
  const [treeCount, setTreeCount] = useState<number>(grid.meta.trees);
  const [running, setRunning] = useState<boolean>(false);
  const [apiLoading, setApiLoading] = useState<boolean>(false);
  const [apiResult, setApiResult] = useState<RefreshResult | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const timersRef = useRef<number[]>([]);

  useEffect(() => {
    if (externalStep !== undefined && !running) {
      setSlot(externalStep);
    }
  }, [externalStep, running]);

  useEffect(() => {
    return () => {
      timersRef.current.forEach((id) => window.clearTimeout(id));
    };
  }, []);

  const feeder = useMemo(
    () => grid.feeders.find((f) => f.id === feederId) ?? grid.feeders[0],
    [feederId],
  );

  if (!feeder) return null;

  const meanMw = feeder.forecast.meanMw[slot] ?? 0;
  const lowerMw = feeder.forecast.lowerMw[slot] ?? 0;
  const upperMw = feeder.forecast.upperMw[slot] ?? 0;
  const halfWidth = Math.max(0, (upperMw - lowerMw) / 2);
  const targetMs = NOW_MS + slot * STEP_MS;
  const thresholdMw = (feeder.capacityMw * thresholdPct) / 100;
  const level = levelAt(meanMw, upperMw, feeder.capacityMw, thresholdPct);

  // Pull real >= 24 h lag readings from cleaned 48 h history (length 192: last 96 = yesterday, prev 96 = 2 days ago)
  const histLen = feeder.history.loadMw.length;
  const lag1dIdx = Math.max(0, histLen - 96 + slot);
  const lag2dIdx = Math.max(0, histLen - 192 + slot);
  const lag1dMw = feeder.history.loadMw[lag1dIdx] ?? feeder.history.loadMw[histLen - 1] ?? 0;
  const lag2dMw = feeder.history.loadMw[lag2dIdx] ?? lag1dMw;
  const approxRefMw = (lag1dMw + lag2dMw) / 2;
  const impliedRel = approxRefMw > 0.05 ? meanMw / approxRefMw : 1;
  const tempLagMw = feeder.history.tempC[lag1dIdx] ?? 0;
  const topFeatures = grid.overall.featureImportance.slice(0, 5);
  const maxGain = Math.max(...topFeatures.map((f) => f.gainPct), 1);

  const scaleMax = Math.max(feeder.capacityMw * 1.15, upperMw * 1.08, 0.5);
  const pctOf = (v: number) => `${Math.min(100, Math.max(0, (v / scaleMax) * 100))}%`;

  const clearTimers = () => {
    timersRef.current.forEach((id) => window.clearTimeout(id));
    timersRef.current = [];
  };

  const runVisualTrace = () => {
    clearTimers();
    setRunning(true);
    setActiveStage(0);
    setTreeCount(0);

    const schedule = (fn: () => void, ms: number) => {
      const id = window.setTimeout(fn, ms);
      timersRef.current.push(id);
    };

    schedule(() => setActiveStage(1), 550);
    schedule(() => {
      setActiveStage(2);
      const totalTrees = grid.meta.trees;
      const steps = 16;
      for (let i = 1; i <= steps; i++) {
        schedule(() => setTreeCount(Math.round((totalTrees * i) / steps)), i * 55);
      }
    }, 1150);
    schedule(() => setActiveStage(3), 2200);
    schedule(() => {
      setActiveStage(4);
      setRunning(false);
    }, 2800);
  };

  const runBackendInference = async () => {
    setApiLoading(true);
    setApiError(null);
    runVisualTrace();
    try {
      const res = await triggerForecastRefresh();
      setApiResult(res);
    } catch (err) {
      setApiError(err instanceof Error ? err.message : "Prediction API unavailable");
    } finally {
      setApiLoading(false);
    }
  };

  const levelTone =
    level === "critical"
      ? "border-destructive/50 bg-destructive/15 text-destructive"
      : level === "warning"
        ? "border-warning/50 bg-warning/15 text-warning"
        : level === "watch"
          ? "border-watch/50 bg-watch/15 text-watch"
          : "border-success/50 bg-success/15 text-success";

  return (
    <div className="space-y-4">
      {/* Controls Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary/25 bg-background/50 p-3.5">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <label htmlFor="wb-feeder" className="text-xs font-medium text-muted-foreground">
              Feeder
            </label>
            <select
              id="wb-feeder"
              value={feeder.id}
              onChange={(e) => setFeederId(e.target.value)}
              className="h-8 rounded-md border bg-card px-2.5 text-xs font-medium text-foreground outline-none focus:border-primary"
            >
              {grid.feeders.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.district} · {f.name} ({f.id})
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium text-muted-foreground">Predict slot</span>
            <Slider
              aria-label="Prediction workbench time slot"
              className="w-28 sm:w-36"
              min={0}
              max={Math.max(0, feeder.forecast.meanMw.length - 1)}
              step={1}
              value={[slot]}
              onValueChange={(v) => setSlot(v[0] ?? slot)}
            />
            <span className="w-14 font-mono text-xs font-semibold tabular-nums text-primary">
              {fmtTime(targetMs)}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" size="sm" onClick={runVisualTrace} disabled={running} className="h-8 gap-1.5 px-3">
            <Play className="size-3.5" />
            {running ? "Executing..." : "Execute Trace"}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={runBackendInference}
            disabled={apiLoading}
            className="h-8 gap-1.5 border-destructive/40 px-3 font-mono text-xs text-foreground hover:border-destructive hover:bg-destructive/10"
          >
            <RefreshCw className={cn("size-3.5 text-destructive", apiLoading && "animate-spin")} />
            {apiLoading ? "Invoking API..." : "Invoke Live API"}
          </Button>
        </div>
      </div>

      {/* Real backend result banner */}
      {apiResult ? (
        <div className="gp-reveal flex flex-wrap items-center justify-between gap-2 rounded-lg border border-success/40 bg-success/10 px-3.5 py-2 text-xs text-success">
          <span className="flex items-center gap-2 font-medium">
            <CheckCircle2 className="size-3.5" />
            Real Python LightGBM inference completed on ml/api.py (zero retraining)
          </span>
          <span className="font-mono tabular-nums">
            {apiResult.feedersSucceeded ?? 25} feeders · {apiResult.alertsCount ?? 0} alerts ·{" "}
            {apiResult.inferenceMs ?? apiResult.durationMs ?? "—"} ms
          </span>
        </div>
      ) : null}
      {apiError ? (
        <div className="rounded-lg border border-warning/40 bg-warning/10 px-3.5 py-2 text-xs text-warning">
          Backend API note: {apiError}. Visual trace still runs using real exported TPCODL model values.
        </div>
      ) : null}

      {/* Animated step progress rail */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {STEPS_META.map((s, idx) => {
          const Icon = s.icon;
          const reached = idx <= activeStage;
          const isCurrent = idx === activeStage && running;
          return (
            <button
              key={s.key}
              type="button"
              onClick={() => {
                clearTimers();
                setRunning(false);
                setActiveStage(idx);
                setTreeCount(idx >= 2 ? grid.meta.trees : 0);
              }}
              className={cn(
                "flex items-center gap-2 rounded-lg border px-2.5 py-2 text-left text-xs transition-all duration-300",
                reached ? "border-primary/60 bg-primary/10 text-foreground" : "border-border bg-background/40 text-muted-foreground",
                isCurrent && "shadow-glow",
              )}
            >
              <Icon className={cn("size-3.5 shrink-0", reached ? "text-primary" : "text-muted-foreground")} />
              <span className="truncate font-medium">{s.title}</span>
            </button>
          );
        })}
      </div>

      {/* Live trace cards */}
      <div className="grid gap-4 lg:grid-cols-3">
        {/* Stage 1 + 2: Real inputs & features */}
        <div
          className={cn(
            "rounded-xl border bg-background/45 p-4 transition-all duration-300",
            activeStage >= 0 ? "border-primary/30 opacity-100" : "opacity-40",
          )}
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">Telemetry Inputs & Lagged Features</h3>
            <span className="rounded bg-primary/15 px-1.5 py-0.5 font-mono text-[10px] text-primary">≥ 24 h lag</span>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            Target slot <span className="font-mono text-foreground">{fmtDayTime(targetMs)} IST</span> (slot #{slot + 1} / 96)
          </p>

          <dl className="mt-3 grid grid-cols-2 gap-2 font-mono text-xs">
            <div className="rounded-lg border bg-card/60 p-2">
              <dt className="text-[10px] text-muted-foreground">lag_1d (24 h ago)</dt>
              <dd className="mt-0.5 font-semibold tabular-nums text-foreground">{fmtMw(lag1dMw)} MW</dd>
            </div>
            <div className="rounded-lg border bg-card/60 p-2">
              <dt className="text-[10px] text-muted-foreground">lag_2d (48 h ago)</dt>
              <dd className="mt-0.5 font-semibold tabular-nums text-foreground">{fmtMw(lag2dMw)} MW</dd>
            </div>
            <div className="rounded-lg border bg-card/60 p-2">
              <dt className="text-[10px] text-muted-foreground">CT scale (MF)</dt>
              <dd className="mt-0.5 font-semibold tabular-nums text-foreground">{feeder.multiplyingFactor ?? 200}×</dd>
            </div>
            <div className="rounded-lg border bg-card/60 p-2">
              <dt className="text-[10px] text-muted-foreground">temp_lag_1d</dt>
              <dd className="mt-0.5 font-semibold tabular-nums text-foreground">{tempLagMw.toFixed(1)} °C</dd>
            </div>
          </dl>

          <div className="mt-3 border-t pt-3">
            <p className="mb-1.5 text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
              Top gain drivers (45 total features)
            </p>
            <ul className="space-y-1.5">
              {topFeatures.map((f) => (
                <li key={f.feature} className="text-[11px]">
                  <div className="flex justify-between gap-2">
                    <span className="truncate text-muted-foreground">{f.feature}</span>
                    <span className="font-mono tabular-nums text-foreground">{f.gainPct.toFixed(1)}%</span>
                  </div>
                  <div className="mt-0.5 h-1 overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-primary transition-all duration-500"
                      style={{ width: activeStage >= 1 ? `${(f.gainPct / maxGain) * 100}%` : "0%" }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>

        {/* Stage 3: LightGBM inference */}
        <div
          className={cn(
            "rounded-xl border bg-background/45 p-4 transition-all duration-300",
            activeStage >= 2 ? "border-primary/40 opacity-100" : "opacity-45",
          )}
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">L1 GBDT Ensemble Inference</h3>
            <span className="font-mono text-[11px] text-primary">
              {treeCount} / {grid.meta.trees} trees
            </span>
          </div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full bg-primary transition-all duration-150"
              style={{ width: `${(treeCount / Math.max(grid.meta.trees, 1)) * 100}%` }}
            />
          </div>

          <div className="mt-4 rounded-lg border bg-card/70 p-3 font-mono text-xs">
            <p className="text-[10px] uppercase tracking-wider text-muted-foreground">Model math</p>
            <p className="mt-1 text-muted-foreground">
              pred_rel ≈ <span className="text-primary">{impliedRel.toFixed(2)}×</span> recent pattern
            </p>
            <p className="mt-1 text-muted-foreground">
              pred_mw = pred_rel × ref_mw
            </p>
            <div className="mt-2.5 flex items-center gap-2 border-t pt-2.5">
              <span className="text-muted-foreground">{fmtMw(approxRefMw)} MW</span>
              <ArrowRight className="size-3 text-primary" />
              <span className="text-lg font-semibold tabular-nums text-primary">
                {activeStage >= 2 ? `${fmtMw(meanMw)} MW` : "—"}
              </span>
            </div>
          </div>

          <dl className="mt-3 grid grid-cols-2 gap-2 font-mono text-xs">
            <div className="rounded-lg border bg-card/60 p-2">
              <dt className="text-[10px] text-muted-foreground">Objective</dt>
              <dd className="mt-0.5 font-medium text-foreground">L1 (MAE)</dd>
            </div>
            <div className="rounded-lg border bg-card/60 p-2">
              <dt className="text-[10px] text-muted-foreground">Feeder Val MAE</dt>
              <dd className="mt-0.5 font-medium tabular-nums text-foreground">
                {feeder.metrics.model.mae.toFixed(3)} MW
              </dd>
            </div>
          </dl>
          <p className="mt-2 text-[11px] text-muted-foreground">
            Model version <span className="font-mono text-foreground">{grid.meta.modelVersion ?? "tpcodl-final-v1"}</span> ·
            beat 4-wk avg by{" "}
            <span className={feeder.metrics.maeImprovementPct >= 0 ? "text-success" : "text-warning"}>
              {feeder.metrics.maeImprovementPct >= 0 ? "−" : "+"}
              {Math.abs(feeder.metrics.maeImprovementPct).toFixed(1)}%
            </span>{" "}
            on this feeder.
          </p>
        </div>

        {/* Stage 4 + 5: Conformal band & Alert engine */}
        <div
          className={cn(
            "rounded-xl border bg-background/45 p-4 transition-all duration-300",
            activeStage >= 3 ? "border-primary/40 opacity-100" : "opacity-45",
          )}
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">Conformal Interval & Rule Engine</h3>
            <span className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold", levelTone)}>
              <ShieldCheck className="size-3" />
              {activeStage >= 4 ? (level ?? "normal").toUpperCase() : "EVALUATING"}
            </span>
          </div>

          {/* Visual horizontal range bar */}
          <div className="mt-3 rounded-lg border bg-card/70 p-3">
            <div className="flex justify-between font-mono text-[10px] text-muted-foreground">
              <span>0 MW</span>
              <span>Limit {feeder.capacityMw.toFixed(1)} MW</span>
            </div>
            <div className="relative mt-2 h-5 rounded-full bg-muted">
              {/* 90% conformal interval band */}
              {activeStage >= 3 ? (
                <div
                  className="absolute top-1 bottom-1 rounded-full bg-primary/35 transition-all duration-500"
                  style={{
                    left: pctOf(lowerMw),
                    width: `calc(${pctOf(upperMw)} - ${pctOf(lowerMw)})`,
                  }}
                />
              ) : null}
              {/* Threshold marker */}
              <div
                className="absolute -top-1 -bottom-1 w-0.5 bg-warning transition-all duration-200"
                style={{ left: pctOf(thresholdMw) }}
                title={`Threshold ${thresholdPct}%`}
              />
              {/* Capacity marker */}
              <div
                className="absolute -top-1 -bottom-1 w-0.5 bg-destructive shadow-[0_0_8px_var(--destructive)]"
                style={{ left: pctOf(feeder.capacityMw) }}
                title="Estimated peak limit"
              />
              {/* Point prediction dot */}
              {activeStage >= 3 ? (
                <div
                  className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-card bg-primary shadow-glow transition-all duration-500"
                  style={{ left: pctOf(meanMw) }}
                />
              ) : null}
            </div>
            <div className="mt-2 flex items-center justify-between font-mono text-[11px] tabular-nums">
              <span className="text-muted-foreground">Low {fmtMw(lowerMw)}</span>
              <span className="font-semibold text-primary">Pred {fmtMw(meanMw)}</span>
              <span className="text-muted-foreground">High {fmtMw(upperMw)}</span>
            </div>
            <p className="mt-1 text-center font-mono text-[10px] text-muted-foreground">
              Half-width ±{fmtMw(halfWidth)} MW ({feeder.metrics.intervalCoveragePct.toFixed(1)}% Aug hit rate)
            </p>
          </div>

          {/* Live boolean rule checks */}
          <ul className="mt-3 space-y-1.5 font-mono text-[11px]">
            {[
              {
                rule: `mean (${fmtMw(meanMw)}) ≥ limit (${feeder.capacityMw.toFixed(1)})`,
                pass: meanMw >= feeder.capacityMw,
                label: "CRITICAL",
              },
              {
                rule: `mean (${fmtMw(meanMw)}) ≥ ${thresholdPct}% (${fmtMw(thresholdMw)})`,
                pass: meanMw >= thresholdMw,
                label: "WARNING",
              },
              {
                rule: `upper (${fmtMw(upperMw)}) ≥ ${thresholdPct}% (${fmtMw(thresholdMw)})`,
                pass: upperMw >= thresholdMw,
                label: "WATCH",
              },
            ].map((item) => (
              <li
                key={item.label}
                className={cn(
                  "flex items-center justify-between rounded-md border px-2 py-1",
                  item.pass && activeStage >= 4
                    ? "border-warning/40 bg-warning/10 text-foreground"
                    : "border-border bg-card/40 text-muted-foreground",
                )}
              >
                <span className="truncate">{item.rule}</span>
                <span className={cn("ml-2 shrink-0 text-[10px] font-semibold", item.pass && activeStage >= 4 ? "text-warning" : "text-muted-foreground")}>
                  {item.pass ? "TRUE" : "FALSE"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
