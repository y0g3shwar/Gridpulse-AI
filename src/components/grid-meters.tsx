import { Activity, AlertTriangle, ChevronLeft, ChevronRight, Cpu, Pause, Play, RotateCcw, ShieldCheck, Sparkles, Zap } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { fmtDayTime, fmtMw, fmtTime, type GridData } from "@/lib/grid-data";
import { cn } from "@/lib/utils";

function polar(cx: number, cy: number, r: number, angleDeg: number): [number, number] {
  const rad = ((angleDeg - 180) * Math.PI) / 180;
  return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
}

function arcPath(cx: number, cy: number, r: number, startPct: number, endPct: number): string {
  const s = Math.max(0, Math.min(100, startPct)) * 1.8;
  const e = Math.max(0, Math.min(100, endPct)) * 1.8;
  const [x1, y1] = polar(cx, cy, r, s);
  const [x2, y2] = polar(cx, cy, r, e);
  const large = e - s > 180 ? 1 : 0;
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${large} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}

/**
 * Semi-circular analog-digital MW load gauge with animated needle,
 * threshold marker, and dynamic risk coloring.
 */
export function LoadGaugeMeter({
  valueMw,
  capacityMw,
  thresholdPct = 85,
  upperMw,
  label = "Load Meter",
  sublabel,
  size = "lg",
}: {
  valueMw: number;
  capacityMw: number;
  thresholdPct?: number;
  upperMw?: number;
  label?: string;
  sublabel?: string;
  size?: "md" | "lg";
}) {
  const pct = capacityMw > 0 ? Math.max(0, (valueMw / capacityMw) * 100) : 0;
  const upperPct = upperMw !== undefined && capacityMw > 0 ? Math.max(0, (upperMw / capacityMw) * 100) : undefined;
  const clamped = Math.min(pct, 108);
  const needleDeg = Math.min(clamped, 100) * 1.8 - 90;

  const zone =
    pct >= 100
      ? { name: "CRITICAL", color: "var(--destructive)", textClass: "text-destructive" }
      : pct >= thresholdPct
        ? { name: "WARNING", color: "var(--warning)", textClass: "text-warning" }
        : upperPct !== undefined && upperPct >= thresholdPct
          ? { name: "WATCH", color: "var(--watch)", textClass: "text-watch" }
          : { name: "NORMAL", color: "var(--primary)", textClass: "text-primary" };

  const cx = 120;
  const cy = 112;
  const r = 86;
  const [tx1, ty1] = polar(cx, cy, r - 11, thresholdPct * 1.8);
  const [tx2, ty2] = polar(cx, cy, r + 11, thresholdPct * 1.8);

  const ticks = [0, 25, 50, 75, 100];

  return (
    <div className="flex flex-col items-center">
      <div className={cn("relative w-full", size === "lg" ? "max-w-[270px]" : "max-w-[230px]")}>
        <svg viewBox="0 0 240 124" className="w-full overflow-visible" role="img" aria-label={`${label}: ${pct.toFixed(0)}%`}>
          <defs>
            <filter id={`gp-glow-${label.replace(/\W/g, "")}`} x="-30%" y="-30%" width="160%" height="160%">
              <feGaussianBlur stdDeviation="3.5" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>

          {/* Subtle track */}
          <path
            d={arcPath(cx, cy, r, 0, 100)}
            fill="none"
            stroke="var(--muted)"
            strokeWidth="14"
            strokeLinecap="round"
          />

          {/* Upper uncertainty bound ghost arc */}
          {upperPct !== undefined && upperPct > pct ? (
            <path
              d={arcPath(cx, cy, r, Math.min(pct, 100), Math.min(upperPct, 100))}
              fill="none"
              stroke={zone.color}
              strokeOpacity="0.28"
              strokeWidth="14"
              strokeLinecap="round"
              style={{ transition: "all 320ms cubic-bezier(0.22, 1, 0.36, 1)" }}
            />
          ) : null}

          {/* Active load arc */}
          <path
            d={arcPath(cx, cy, r, 0, Math.min(Math.max(pct, 1), 100))}
            fill="none"
            stroke={zone.color}
            strokeWidth="14"
            strokeLinecap="round"
            filter={`url(#gp-glow-${label.replace(/\W/g, "")})`}
            style={{ transition: "all 320ms cubic-bezier(0.22, 1, 0.36, 1)" }}
          />

          {/* Tick marks */}
          {ticks.map((tick) => {
            const [ox, oy] = polar(cx, cy, r - 18, tick * 1.8);
            const [ix, iy] = polar(cx, cy, r - 23, tick * 1.8);
            const [lx, ly] = polar(cx, cy, r - 34, tick * 1.8);
            return (
              <g key={tick}>
                <line x1={ox} y1={oy} x2={ix} y2={iy} stroke="var(--muted-foreground)" strokeOpacity="0.45" strokeWidth="1.5" />
                <text
                  x={lx}
                  y={ly + 3}
                  textAnchor="middle"
                  fill="var(--muted-foreground)"
                  fontSize="8.5"
                  fontFamily="var(--font-mono)"
                >
                  {tick}
                </text>
              </g>
            );
          })}

          {/* Operator threshold marker */}
          <line
            x1={tx1}
            y1={ty1}
            x2={tx2}
            y2={ty2}
            stroke="var(--warning)"
            strokeWidth="2.5"
            strokeLinecap="round"
            style={{ transition: "all 220ms ease" }}
          />

          {/* Animated needle */}
          <g
            transform={`rotate(${needleDeg} ${cx} ${cy})`}
            style={{ transition: "transform 360ms cubic-bezier(0.22, 1, 0.36, 1)" }}
          >
            <line
              x1={cx}
              y1={cy + 6}
              x2={cx}
              y2={cy - r + 10}
              stroke="var(--foreground)"
              strokeWidth="2.4"
              strokeLinecap="round"
            />
            <circle cx={cx} cy={cy - r + 10} r="2.8" fill={zone.color} />
          </g>
          <circle cx={cx} cy={cy} r="7" fill="var(--card)" stroke={zone.color} strokeWidth="2.5" />
          <circle cx={cx} cy={cy} r="2.2" fill="var(--foreground)" />
        </svg>

        {/* Numeric readout placed cleanly below the gauge arc and pivot */}
        <div className="pointer-events-none mt-2 flex flex-col items-center text-center">
          <div className="flex items-baseline gap-1">
            <span className={cn("font-mono font-semibold tabular-nums leading-none", size === "lg" ? "text-3xl" : "text-2xl", zone.textClass)}>
              {fmtMw(valueMw, valueMw >= 10 ? 1 : 2)}
            </span>
            <span className="font-mono text-xs text-muted-foreground">MW</span>
          </div>
          <div className="mt-1 flex items-center gap-2 text-[11px]">
            <span className="font-mono tabular-nums text-foreground">{pct.toFixed(0)}%</span>
            <span className="text-muted-foreground">of {capacityMw.toFixed(1)} MW</span>
          </div>
          <span
            className={cn(
              "mt-1.5 inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wider",
              pct >= 100
                ? "border-destructive/50 bg-destructive/15 text-destructive"
                : pct >= thresholdPct
                  ? "border-warning/50 bg-warning/15 text-warning"
                  : upperPct !== undefined && upperPct >= thresholdPct
                    ? "border-watch/50 bg-watch/15 text-watch"
                    : "border-primary/40 bg-primary/10 text-primary",
            )}
          >
            <span className="gp-pulse-dot size-1.5 rounded-full bg-current" />
            {zone.name}
          </span>
        </div>
      </div>
      <p className="mt-2 text-xs font-medium text-foreground">{label}</p>
      {sublabel ? <p className="text-[11px] text-muted-foreground">{sublabel}</p> : null}
    </div>
  );
}

/**
 * Compact circular radial meter for smart-meter electrical health KPIs.
 */
export function TelemetryRadialMeter({
  label,
  valueLabel,
  pct,
  tone = "primary",
  hint,
}: {
  label: string;
  valueLabel: string;
  pct: number;
  tone?: "primary" | "success" | "warning" | "destructive";
  hint?: string;
}) {
  const clamped = Math.max(0, Math.min(100, pct));
  const r = 32;
  const circ = 2 * Math.PI * r;
  const offset = circ * (1 - clamped / 100);
  const strokeColor =
    tone === "success"
      ? "var(--success)"
      : tone === "warning"
        ? "var(--warning)"
        : tone === "destructive"
          ? "var(--destructive)"
          : "var(--primary)";

  return (
    <div className="flex items-center gap-3 rounded-xl border bg-background/40 p-3 transition-colors hover:border-primary/40 hover:bg-accent/30">
      <div className="relative size-[76px] shrink-0">
        <svg viewBox="0 0 76 76" className="size-full -rotate-90">
          <circle cx="38" cy="38" r={r} fill="none" stroke="var(--muted)" strokeWidth="5.5" />
          <circle
            cx="38"
            cy="38"
            r={r}
            fill="none"
            stroke={strokeColor}
            strokeWidth="5.5"
            strokeLinecap="round"
            strokeDasharray={circ}
            strokeDashoffset={offset}
            style={{ transition: "stroke-dashoffset 520ms cubic-bezier(0.22, 1, 0.36, 1)" }}
          />
        </svg>
        <div className="absolute inset-0 flex items-center justify-center px-2">
          <span className="font-mono text-[11px] font-semibold tabular-nums text-foreground">{valueLabel}</span>
        </div>
      </div>
      <div className="min-w-0">
        <p className="truncate text-xs font-medium text-foreground">{label}</p>
        {hint ? <p className="mt-0.5 text-[11px] text-muted-foreground">{hint}</p> : null}
      </div>
    </div>
  );
}

/**
 * Interactive 24-hour replay scrubber driving live gauges and chart cursor.
 */
export function ReplayScrubber({
  step,
  maxStep,
  timestampMs,
  playing,
  speed,
  onStepChange,
  onTogglePlay,
  onSpeedChange,
  onReset,
}: {
  step: number;
  maxStep: number;
  timestampMs: number;
  playing: boolean;
  speed: number;
  onStepChange: (next: number) => void;
  onTogglePlay: () => void;
  onSpeedChange: (speed: number) => void;
  onReset: () => void;
}) {
  return (
    <div className="rounded-xl border border-primary/25 bg-background/50 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-md border border-warning/40 bg-warning/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-warning">
            <span className={cn("size-1.5 rounded-full bg-warning", playing && "gp-pulse-dot")} />
            {playing ? "Replaying" : "Replay Ready"}
          </span>
          <span className="font-mono text-sm font-medium tabular-nums text-foreground">
            {fmtDayTime(timestampMs)} IST
          </span>
          <span className="hidden font-mono text-xs text-muted-foreground sm:inline">
            (step {step + 1} / {maxStep + 1})
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-8"
            aria-label="Step back 15 minutes"
            onClick={() => onStepChange(Math.max(0, step - 1))}
          >
            <ChevronLeft className="size-4" />
          </Button>
          <Button
            type="button"
            variant={playing ? "secondary" : "default"}
            size="sm"
            className="h-8 gap-1.5 px-3 font-medium"
            onClick={onTogglePlay}
          >
            {playing ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
            {playing ? "Pause" : "Play 24h"}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-8"
            aria-label="Step forward 15 minutes"
            onClick={() => onStepChange(Math.min(maxStep, step + 1))}
          >
            <ChevronRight className="size-4" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-8"
            aria-label="Reset replay to 00:00"
            onClick={onReset}
          >
            <RotateCcw className="size-3.5" />
          </Button>
          <div className="ml-1 flex rounded-md border bg-card p-0.5">
            {[1, 2, 4].map((spd) => (
              <button
                key={spd}
                type="button"
                onClick={() => onSpeedChange(spd)}
                className={cn(
                  "rounded px-1.5 py-0.5 font-mono text-[10px] font-medium transition-colors",
                  speed === spd ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {spd}×
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="mt-3 flex items-center gap-3">
        <span className="font-mono text-[11px] text-muted-foreground">{fmtTime(timestampMs - step * 15 * 60_000)}</span>
        <Slider
          aria-label="Replay forecast step"
          className="flex-1"
          min={0}
          max={maxStep}
          step={1}
          value={[step]}
          onValueChange={(v) => onStepChange(v[0] ?? 0)}
        />
        <span className="font-mono text-[11px] text-muted-foreground">23:45</span>
      </div>
    </div>
  );
}

/**
 * Interactive 6-stage animated ML-to-Grid process flow strip.
 * Clicking any stage expands its real metrics and technical details.
 */
export function PipelineFlow({ data }: { data: GridData }) {
  const [selected, setSelected] = useState<number>(3);
  const q = data.overall.quality;
  const fleet = data.fleet;

  const stages = [
    {
      title: "Smart Meters",
      metric: fleet ? `${(fleet.observedRows / 1_000_000).toFixed(2)}M rows` : `${q.rawRows.toLocaleString("en-IN")} rows`,
      subtitle: `${fleet?.activeMeters ?? 1428} active 11 kV feeders`,
      icon: Zap,
      accent: "text-primary",
      detail:
        "Official TPCODL Statement 1 Parquet load survey (Oct 2025 – Sep 2026, IST 15-min intervals). Scaled to primary MW via CT multiplying factor: MW = Int-kWh-I × MF × 4 / 1000.",
    },
    {
      title: "Anomaly Repair",
      metric: `${q.repaired.toLocaleString("en-IN")} fixed`,
      subtitle: `${q.outages ?? 0} outage · ${q.stuck} stuck`,
      icon: ShieldCheck,
      accent: "text-success",
      detail:
        "Separates de-energized zero outages (V < 100 V) from energized zero-load. Detects stuck sensors (≥ 2 h constant) and Hampel spikes; short gaps ≤ 1 h interpolated, longer gaps use trailing 7-day same-slot median.",
    },
    {
      title: "45 Lag-Safe Features",
      metric: `${data.meta.featureCount ?? 45} features`,
      subtitle: "All lags ≥ 24 h old",
      icon: Activity,
      accent: "text-primary",
      detail:
        "Zero-leakage feature engineering: Odisha holidays/festivals, seasonal sin/cos, load lags (1d/2d/3d/7d/14d), relative ratios vs. 7-day & 4-week patterns, and lagged meter telemetry (temp, PF, voltage, THD-I).",
    },
    {
      title: "LightGBM Engine",
      metric: `MAE ${data.overall.model.mae.toFixed(3)} MW`,
      subtitle: `${data.meta.trees} trees · ${data.meta.modelVersion ?? "tpcodl-final-v1"}`,
      icon: Cpu,
      accent: "text-primary",
      detail: `Global L1-loss LightGBM trained on Oct–May, tuned on Jun, evaluated on Aug 2026 validation (−${data.overall.maeImprovementPct.toFixed(1)}% MAE vs. 4-week baseline; beats HistGB, Ridge & naive baselines).`,
    },
    {
      title: "Conformal 90% Band",
      metric: `${data.overall.intervalCoveragePct.toFixed(1)}% hit`,
      subtitle: `±${data.overall.intervalHalfWidthMw.toFixed(2)} MW avg width`,
      icon: Sparkles,
      accent: "text-watch",
      detail:
        "Split-conformal prediction intervals calibrated separately on July 2026 for normal days vs. Odisha holidays, giving operators a reliable upper-bound stress envelope.",
    },
    {
      title: "Overload Alerts",
      metric: "3 risk tiers",
      subtitle: "Watch · Warning · Critical",
      icon: AlertTriangle,
      accent: "text-warning",
      detail:
        "Merges consecutive at-risk 15-minute slots into operator windows comparing the forecast mean and 90% upper bound against the configurable threshold slider and estimated peak limit.",
    },
  ];

  const active = stages[selected] ?? stages[0];

  return (
    <div className="space-y-4">
      <div className="grid gap-2 md:grid-cols-6">
        {stages.map((stage, i) => {
          const Icon = stage.icon;
          const isSelected = i === selected;
          return (
            <div key={stage.title} className="relative flex items-stretch">
              <button
                type="button"
                onClick={() => setSelected(i)}
                className={cn(
                  "group relative flex w-full flex-col items-start rounded-xl border bg-background/45 p-3 text-left transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/50 hover:bg-accent/40",
                  isSelected && "border-primary/70 bg-primary/10 shadow-glow",
                )}
              >
                <div className="flex w-full items-center justify-between gap-2">
                  <span
                    className={cn(
                      "flex size-7 items-center justify-center rounded-lg border bg-card",
                      isSelected ? "border-primary/50" : "border-border",
                    )}
                  >
                    <Icon className={cn("size-3.5", stage.accent)} />
                  </span>
                  <span className="font-mono text-[10px] text-muted-foreground">0{i + 1}</span>
                </div>
                <p className="mt-2.5 text-xs font-semibold leading-tight text-foreground">{stage.title}</p>
                <p className={cn("mt-1 font-mono text-xs font-medium tabular-nums", stage.accent)}>{stage.metric}</p>
                <p className="mt-0.5 truncate text-[10px] text-muted-foreground">{stage.subtitle}</p>
              </button>

              {i < stages.length - 1 ? (
                <div className="pointer-events-none -right-2.5 top-1/2 z-10 hidden -translate-y-1/2 md:absolute md:flex" aria-hidden="true">
                  <svg width="16" height="10" viewBox="0 0 16 10">
                    <line
                      x1="0"
                      y1="5"
                      x2="16"
                      y2="5"
                      stroke="var(--primary)"
                      strokeWidth="1.8"
                      className="gp-flow-line"
                    />
                  </svg>
                </div>
              ) : null}
            </div>
          );
        })}
      </div>

      {active ? (
        <div
          key={selected}
          className="gp-reveal flex flex-wrap items-start justify-between gap-3 rounded-lg border border-primary/25 bg-primary/5 px-4 py-3 text-sm"
        >
          <div className="max-w-3xl">
            <p className="font-medium text-foreground">
              Stage 0{selected + 1} · {active.title}{" "}
              <span className={cn("ml-1 font-mono text-xs", active.accent)}>{active.metric}</span>
            </p>
            <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{active.detail}</p>
          </div>
          <span className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
            Click any stage to inspect
          </span>
        </div>
      ) : null}
    </div>
  );
}

/**
 * Compact interactive circle card showing Aug/Sep activity and median PF.
 */
export function CircleMiniCard({
  circle,
  active,
  augFeeders,
  sepFeeders,
  p99SumMw,
  medianPf,
  avgTempC,
  onClick,
}: {
  circle: string;
  active: boolean;
  augFeeders: number;
  sepFeeders: number;
  p99SumMw: number;
  medianPf: number;
  avgTempC: number;
  onClick: () => void;
}) {
  const sepRatio = augFeeders > 0 ? Math.min(100, (sepFeeders / augFeeders) * 100) : 0;
  const hasGap = sepRatio < 85;
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "group flex flex-col rounded-xl border bg-background/45 p-3 text-left transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/50 hover:bg-accent/40",
        active && "border-primary/70 bg-primary/10 shadow-glow",
      )}
    >
      <div className="flex w-full items-center justify-between gap-2">
        <span className="font-display text-xs font-semibold tracking-wide text-foreground">{circle}</span>
        <span
          className={cn(
            "rounded px-1.5 py-0.5 font-mono text-[10px] tabular-nums",
            hasGap ? "bg-warning/15 text-warning" : "bg-success/15 text-success",
          )}
        >
          {p99SumMw.toFixed(0)} MW
        </span>
      </div>
      <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-muted">
        <div
          className={cn("h-full rounded-full transition-all duration-500", hasGap ? "bg-warning" : "bg-primary")}
          style={{ width: `${Math.max(sepRatio, hasGap ? 3 : 8)}%` }}
        />
      </div>
      <div className="mt-2 flex w-full items-center justify-between font-mono text-[10px] text-muted-foreground tabular-nums">
        <span>
          {augFeeders}→{sepFeeders} mtr
        </span>
        <span>
          PF {medianPf.toFixed(2)} · {avgTempC.toFixed(0)}°C
        </span>
      </div>
    </button>
  );
}
