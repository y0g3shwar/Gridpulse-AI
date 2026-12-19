import { z } from "zod";

import raw from "@/data/gridpulse.json";

/** Output of ml/pipeline.py. Regenerate it by running the pipeline; do not edit by hand. */
const ErrorMetricsSchema = z.object({
  mae: z.number(),
  rmse: z.number(),
  mape: z.number(),
  wape: z.number().optional(),
  biasMw: z.number().optional(),
});

const EvalSummarySchema = z.object({
  model: ErrorMetricsSchema,
  baseline: ErrorMetricsSchema,
  maeImprovementPct: z.number(),
  rmseImprovementPct: z.number(),
  intervalCoveragePct: z.number(),
  intervalHalfWidthMw: z.number(),
  peakMaeMw: z.number().optional(),
  baselinePeakMaeMw: z.number().optional(),
});

const BaselineRowSchema = z.object({
  key: z.string(),
  label: z.string(),
  mae: z.number(),
  rmse: z.number(),
  mape: z.number(),
  wape: z.number(),
  biasMw: z.number(),
  peakMaeMw: z.number(),
  maeVsLightgbmPct: z.number(),
});

const HorizonMetricRowSchema = z.object({
  window: z.string(),
  steps: z.string(),
  mae: z.number(),
  rmse: z.number(),
  wape: z.number(),
  biasMw: z.number(),
  baselineMae: z.number(),
  maeImprovementPct: z.number(),
  intervalCoveragePct: z.number(),
  intervalHalfWidthMw: z.number(),
});

const SplitInfoSchema = z.object({
  from: z.string(),
  to: z.string(),
  rows: z.number(),
});

const GridDataSchema = z.object({
  meta: z.object({
    source: z.string(),
    dataMode: z.enum(["replay", "live", "simulated", "stale"]).optional(),
    modelVersion: z.string().optional(),
    evaluationLabel: z.string().optional(),
    officialTestStatus: z.string().optional(),
    generatedAt: z.string().optional(),
    dataAsOf: z.string().optional(),
    timezone: z.string().optional(),
    units: z.string().optional(),
    datasetName: z.string().optional(),
    now: z.string(),
    intervalMinutes: z.number(),
    horizonSteps: z.number(),
    dataStart: z.string(),
    dataEnd: z.string(),
    coverageTargetPct: z.number(),
    hasWeather: z.boolean().optional(),
    cohortSize: z.number().optional(),
    featureCount: z.number().optional(),
    model: z.string(),
    trees: z.number(),
    splits: z.object({
      train: SplitInfoSchema,
      tune: SplitInfoSchema,
      calibration: SplitInfoSchema,
      test: SplitInfoSchema,
    }),
    holidays: z.array(z.object({ date: z.string(), name: z.string() })),
  }),
  overall: EvalSummarySchema.extend({
    baselines: z.array(BaselineRowSchema).optional(),
    horizonMetrics: z.array(HorizonMetricRowSchema).optional(),
    featureImportance: z.array(z.object({ feature: z.string(), gainPct: z.number() })),
  }),
  feeders: z.array(
    z.object({
      id: z.string(),
      capacityMw: z.number().positive(),
      forecast: z.object({
        start: z.string(),
        meanMw: z.array(z.number()),
        lowerMw: z.array(z.number()),
        upperMw: z.array(z.number()),
      }),
    }),
  ),
});

export interface ErrorMetrics {
  mae: number;
  rmse: number;
  mape: number;
  wape?: number;
  biasMw?: number;
}

export interface EvalSummary {
  model: ErrorMetrics;
  baseline: ErrorMetrics;
  maeImprovementPct: number;
  rmseImprovementPct: number;
  intervalCoveragePct: number;
  intervalHalfWidthMw: number;
  peakMaeMw?: number;
  baselinePeakMaeMw?: number;
}

export interface BaselineRow {
  key: string;
  label: string;
  mae: number;
  rmse: number;
  mape: number;
  wape: number;
  biasMw: number;
  peakMaeMw: number;
  maeVsLightgbmPct: number;
}

export interface HorizonMetricRow {
  window: string;
  steps: string;
  mae: number;
  rmse: number;
  wape: number;
  biasMw: number;
  baselineMae: number;
  maeImprovementPct: number;
  intervalCoveragePct: number;
  intervalHalfWidthMw: number;
}

export interface QualityReport {
  rawRows: number;
  duplicates: number;
  missing: number;
  outages?: number;
  noLoad?: number;
  stuck: number;
  anomalies: number;
  repaired: number;
  cleanRows: number;
}

export interface FeederHealth {
  medianPf: number;
  meanVoltageV: number;
  voltageUnbalancePct: number;
  meanThdIPct: number;
  exportPct: number;
  meanTermTempC: number;
  meanCsq: number;
}

export interface Feeder {
  id: string;
  meterCode?: string;
  name: string;
  district: string;
  division?: string;
  substation?: string;
  multiplyingFactor?: number;
  type: string;
  capacityMw: number;
  annualPeakMw?: number;
  capacityEstimated?: boolean;
  health?: FeederHealth;
  history: { start: string; loadMw: number[]; tempC: number[]; rainMm: number[] };
  forecast: {
    start: string;
    meanMw: number[];
    lowerMw: number[];
    upperMw: number[];
    tempC: number[];
    rainMm: number[];
  };
  backtest: { start: string; actualMw: number[]; modelMw: number[]; baselineMw: number[] };
  metrics: EvalSummary;
  quality: QualityReport;
}

export interface CircleSummary {
  circle: string;
  masterFeeders: number;
  divisions: number;
  substations: number;
  augActiveFeeders: number;
  sepActiveFeeders: number;
  meanTotalMw: number;
  p99SumMw: number;
  medianFeederMw: number;
  zeroPct: number;
  exportPct: number;
  medianPf: number;
  avgTempC: number;
}

export interface MonthlyFleetPoint {
  month: string;
  rows: number;
  activeMeters: number;
  avgMwPerFeeder: number;
  avgTempC: number;
  zeroPct: number;
  exportPct: number;
}

export interface MfProofRow {
  mf: number;
  meters: number;
  medRawKwh: number;
  medScaledMw: number;
  medISec: number;
  medIPri: number;
}

export interface FleetSummary {
  masterFeeders: number;
  circlesCount: number;
  divisionsCount: number;
  substationsCount: number;
  observedRows: number;
  activeMeters: number;
  duplicates: number;
  negativeKwh: number;
  zeroOutageRows: number;
  zeroNoLoadRows: number;
  reverseExportRows: number;
  testWindow: { rows: number; meters: number; from: string; to: string };
  circles: CircleSummary[];
  monthly: MonthlyFleetPoint[];
  mfScalingProof: MfProofRow[];
  scalingNote: string;
}

export interface SplitInfo {
  from: string;
  to: string;
  rows: number;
}

export interface GridData {
  meta: {
    source: string;
    dataMode?: "replay" | "live" | "simulated" | "stale";
    modelVersion?: string;
    evaluationLabel?: string;
    officialTestStatus?: string;
    generatedAt?: string;
    dataAsOf?: string;
    timezone?: string;
    units?: string;
    datasetName?: string;
    now: string;
    intervalMinutes: number;
    horizonSteps: number;
    dataStart: string;
    dataEnd: string;
    coverageTargetPct: number;
    hasWeather?: boolean;
    cohortSize?: number;
    featureCount?: number;
    model: string;
    trees: number;
    splits: { train: SplitInfo; tune: SplitInfo; calibration: SplitInfo; test: SplitInfo };
    holidays: { date: string; name: string }[];
  };
  fleet?: FleetSummary;
  overall: EvalSummary & {
    baselines?: BaselineRow[];
    horizonMetrics?: HorizonMetricRow[];
    featureImportance: { feature: string; gainPct: number }[];
    quality: QualityReport;
    anomalyDetection: { precision: number; recall: number; injected: number } | null;
  };
  feeders: Feeder[];
}

// Validate shared JSON contract before rendering so malformed exports fail fast.
GridDataSchema.parse(raw);

export const grid: GridData = raw as GridData;

export const STEP_MS = 15 * 60 * 1000;

/** Timestamps in the export are local grid time (IST) without an offset; treat them as wall-clock. */
export function parseTs(iso: string): number {
  return Date.parse(`${iso}Z`);
}

export const NOW_MS = parseTs(grid.meta.now);

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const pad = (n: number) => String(n).padStart(2, "0");

export function fmtTime(ms: number): string {
  const d = new Date(ms);
  return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
}

export function fmtDay(ms: number): string {
  const d = new Date(ms);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()] ?? ""}`;
}

export function fmtDayTime(ms: number): string {
  return `${fmtDay(ms)}, ${fmtTime(ms)}`;
}

/** "30 Jun, 19:00 – 22:30", or with the end date when the window crosses midnight. */
export function fmtRange(startMs: number, endMs: number): string {
  const sameDay = fmtDay(startMs) === fmtDay(endMs);
  return `${fmtDayTime(startMs)} – ${sameDay ? fmtTime(endMs) : fmtDayTime(endMs)}`;
}

export function fmtMw(value: number, digits = 2): string {
  return value.toFixed(digits);
}

export const CIRCLES: string[] = Array.from(new Set(grid.feeders.map((f) => f.district))).sort();

export function getFeeder(id: string | undefined): Feeder | undefined {
  return grid.feeders.find((f) => f.id === id);
}

export interface SeriesPoint {
  t: number;
  actual: number | null;
  forecast: number | null;
  band: [number, number] | null;
}

/** Last 48 h of cleaned readings followed by the 24 h forecast, joined at "now". */
export function feederSeries(feeder: Feeder): SeriesPoint[] {
  const histStart = parseTs(feeder.history.start);
  const fcStart = parseTs(feeder.forecast.start);
  const points: SeriesPoint[] = feeder.history.loadMw.map((mw, i) => ({
    t: histStart + i * STEP_MS,
    actual: mw,
    forecast: null,
    band: null,
  }));
  const last = points[points.length - 1];
  if (last && last.actual !== null) {
    last.forecast = last.actual;
    last.band = [last.actual, last.actual];
  }
  feeder.forecast.meanMw.forEach((mw, i) => {
    points.push({
      t: fcStart + i * STEP_MS,
      actual: null,
      forecast: mw,
      band: [feeder.forecast.lowerMw[i] ?? mw, feeder.forecast.upperMw[i] ?? mw],
    });
  });
  return points;
}

/** Sum of all feeders. No interval band: feeder intervals cannot simply be added up. */
export function systemSeries(): SeriesPoint[] {
  const all = grid.feeders.map(feederSeries);
  const first = all[0] ?? [];
  return first.map((p, i) => {
    let actual = 0;
    let forecast = 0;
    let hasActual = false;
    let hasForecast = false;
    for (const series of all) {
      const q = series[i];
      if (!q) continue;
      if (q.actual !== null) {
        actual += q.actual;
        hasActual = true;
      }
      if (q.forecast !== null) {
        forecast += q.forecast;
        hasForecast = true;
      }
    }
    return {
      t: p.t,
      actual: hasActual ? actual : null,
      forecast: hasForecast ? forecast : null,
      band: null,
    };
  });
}

export interface Peak {
  mw: number;
  t: number;
}

export function peakOf(values: number[], startMs: number): Peak {
  let best = 0;
  values.forEach((v, i) => {
    if (v > (values[best] ?? -Infinity)) best = i;
  });
  return { mw: values[best] ?? 0, t: startMs + best * STEP_MS };
}

export function forecastPeak(feeder: Feeder): Peak & { pct: number } {
  const peak = peakOf(feeder.forecast.meanMw, parseTs(feeder.forecast.start));
  return { ...peak, pct: (peak.mw / feeder.capacityMw) * 100 };
}

export function currentLoad(feeder: Feeder): number {
  return feeder.history.loadMw[feeder.history.loadMw.length - 1] ?? 0;
}

export const SYSTEM_CAPACITY_MW = grid.feeders.reduce((sum, f) => sum + f.capacityMw, 0);
