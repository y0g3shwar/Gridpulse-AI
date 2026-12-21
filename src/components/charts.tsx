import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { fmtDay, fmtDayTime, fmtTime, STEP_MS, type MonthlyFleetPoint, type SeriesPoint } from "@/lib/grid-data";

const HOUR_MS = 60 * 60 * 1000;

function sixHourTicks(points: { t: number }[]): number[] {
  const first = points[0]?.t;
  const last = points[points.length - 1]?.t;
  if (first === undefined || last === undefined) return [];
  const ticks: number[] = [];
  const step = 6 * HOUR_MS;
  for (let t = Math.ceil(first / step) * step; t <= last; t += step) ticks.push(t);
  return ticks;
}

function tickLabel(t: number): string {
  return new Date(t).getUTCHours() === 0 ? fmtDay(t) : fmtTime(t);
}

const axisTick = { fill: "var(--muted-foreground)", fontSize: 12 };
const tooltipStyle = {
  backgroundColor: "var(--popover)",
  border: "1px solid var(--border)",
  borderRadius: 10,
  fontSize: 13,
};

function formatValue(value: unknown): string {
  if (Array.isArray(value)) {
    const [lo, hi] = value;
    return `${Number(lo).toFixed(2)} – ${Number(hi).toFixed(2)} MW`;
  }
  return `${Number(value).toFixed(2)} MW`;
}

export function DemandChart({
  data,
  nowMs,
  activeTimeMs,
  capacityMw,
  thresholdMw,
  height = 340,
}: {
  data: SeriesPoint[];
  nowMs: number;
  activeTimeMs?: number;
  capacityMw?: number;
  thresholdMw?: number;
  height?: number;
}) {
  const hasBand = data.some((p) => p.band !== null);
  const values = data.flatMap((p) => [p.actual, p.forecast, p.band?.[0], p.band?.[1]]).filter(
    (v): v is number => typeof v === "number",
  );
  const top = Math.max(...values, capacityMw ?? 0);
  const bottom = Math.min(...values);
  const padding = (top - bottom) * 0.08;

  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 16, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--border)" vertical={false} />
          <XAxis
            dataKey="t"
            type="number"
            scale="time"
            domain={["dataMin", "dataMax"]}
            ticks={sixHourTicks(data)}
            tickFormatter={tickLabel}
            tick={axisTick}
            tickLine={false}
            axisLine={{ stroke: "var(--border)" }}
          />
          <YAxis
            domain={[Math.max(0, Number((bottom - padding).toFixed(1))), Number((top + padding).toFixed(1))]}
            tick={axisTick}
            tickLine={false}
            axisLine={false}
            width={48}
            tickFormatter={(v) => Number(v).toFixed(1)}
          />
          <Tooltip
            contentStyle={tooltipStyle}
            labelStyle={{ color: "var(--muted-foreground)", marginBottom: 4 }}
            itemStyle={{ color: "var(--foreground)" }}
            labelFormatter={(t) => fmtDayTime(Number(t))}
            formatter={(value, name) => [formatValue(value), name]}
          />
          {hasBand ? (
            <Area
              dataKey="band"
              name="90% range"
              stroke="none"
              fill="var(--chart-2)"
              fillOpacity={0.16}
              isAnimationActive={false}
              connectNulls={false}
            />
          ) : null}
          <Line
            dataKey="actual"
            name="Actual"
            stroke="var(--chart-1)"
            strokeWidth={1.8}
            dot={false}
            isAnimationActive={false}
          />
          <Line
            dataKey="forecast"
            name="Forecast"
            stroke="var(--chart-2)"
            strokeWidth={2.2}
            strokeDasharray="6 4"
            dot={false}
            isAnimationActive={false}
          />
          <ReferenceLine
            x={nowMs - STEP_MS}
            stroke="var(--muted-foreground)"
            strokeDasharray="2 4"
            label={{ value: "Origin", position: "insideTopRight", fill: "var(--muted-foreground)", fontSize: 11 }}
          />
          {activeTimeMs !== undefined ? (
            <ReferenceLine
              x={activeTimeMs}
              stroke="var(--primary)"
              strokeWidth={2}
              label={{
                value: fmtTime(activeTimeMs),
                position: "insideTop",
                fill: "var(--primary)",
                fontSize: 11,
              }}
            />
          ) : null}
          {capacityMw !== undefined ? (
            <ReferenceLine
              y={capacityMw}
              stroke="var(--destructive)"
              strokeDasharray="4 4"
              label={{ value: "Capacity", position: "insideTopLeft", fill: "var(--destructive)", fontSize: 11 }}
            />
          ) : null}
          {thresholdMw !== undefined ? (
            <ReferenceLine
              y={thresholdMw}
              stroke="var(--warning)"
              strokeDasharray="4 4"
              label={{ value: "Threshold", position: "insideBottomLeft", fill: "var(--warning)", fontSize: 11 }}
            />
          ) : null}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export interface BacktestPoint {
  t: number;
  actual: number;
  model: number;
  baseline: number;
}

export function BacktestChart({ data, height = 320 }: { data: BacktestPoint[]; height?: number }) {
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 16, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--border)" vertical={false} />
          <XAxis
            dataKey="t"
            type="number"
            scale="time"
            domain={["dataMin", "dataMax"]}
            ticks={sixHourTicks(data)}
            tickFormatter={tickLabel}
            tick={axisTick}
            tickLine={false}
            axisLine={{ stroke: "var(--border)" }}
          />
          <YAxis
            domain={["auto", "auto"]}
            tick={axisTick}
            tickLine={false}
            axisLine={false}
            width={48}
          />
          <Tooltip
            contentStyle={tooltipStyle}
            labelStyle={{ color: "var(--muted-foreground)", marginBottom: 4 }}
            itemStyle={{ color: "var(--foreground)" }}
            labelFormatter={(t) => fmtDayTime(Number(t))}
            formatter={(value, name) => [formatValue(value), name]}
          />
          <Line dataKey="actual" name="Actual" stroke="var(--chart-1)" strokeWidth={1.8} dot={false} isAnimationActive={false} />
          <Line dataKey="baseline" name="Seasonal average" stroke="var(--chart-3)" strokeWidth={1.5} dot={false} isAnimationActive={false} />
          <Line dataKey="model" name="LightGBM" stroke="var(--chart-2)" strokeWidth={2} dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function MonthlyFleetChart({ data, height = 260 }: { data: MonthlyFleetPoint[]; height?: number }) {
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 12, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--border)" vertical={false} />
          <XAxis
            dataKey="month"
            tick={axisTick}
            tickLine={false}
            axisLine={{ stroke: "var(--border)" }}
            tickFormatter={(m: string) => m.slice(2)}
          />
          <YAxis
            yAxisId="mw"
            tick={axisTick}
            tickLine={false}
            axisLine={false}
            width={44}
            tickFormatter={(v) => Number(v).toFixed(1)}
          />
          <YAxis
            yAxisId="temp"
            orientation="right"
            domain={["dataMin - 2", "dataMax + 2"]}
            tick={axisTick}
            tickLine={false}
            axisLine={false}
            width={44}
            tickFormatter={(v) => `${Number(v).toFixed(0)}°`}
          />
          <Tooltip
            contentStyle={tooltipStyle}
            labelStyle={{ color: "var(--muted-foreground)", marginBottom: 4 }}
            itemStyle={{ color: "var(--foreground)" }}
            formatter={(value, name) =>
              name === "Avg terminal temp"
                ? [`${Number(value).toFixed(1)} °C`, name]
                : [`${Number(value).toFixed(3)} MW`, name]
            }
          />
          <Bar yAxisId="mw" dataKey="avgMwPerFeeder" name="Avg MW / feeder" fill="var(--chart-2)" fillOpacity={0.65} radius={[4, 4, 0, 0]} isAnimationActive={false} />
          <Line yAxisId="temp" dataKey="avgTempC" name="Avg terminal temp" stroke="var(--chart-4)" strokeWidth={2} dot={{ r: 2.5, fill: "var(--chart-4)" }} isAnimationActive={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string; dashed?: boolean; band?: boolean }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted-foreground">
      {items.map((item) => (
        <li key={item.label} className="flex items-center gap-2">
          <span
            className={item.band ? "h-3 w-5 rounded-sm opacity-30" : "h-0 w-5 border-t-2"}
            style={
              item.band
                ? { backgroundColor: item.color }
                : { borderColor: item.color, borderStyle: item.dashed ? "dashed" : "solid" }
            }
          />
          {item.label}
        </li>
      ))}
    </ul>
  );
}
