import type { ReactNode } from "react";

import { ALERT_COPY, type AlertLevel } from "@/lib/alerts";
import { cn } from "@/lib/utils";

export function Panel({
  title,
  hint,
  action,
  children,
  className,
}: {
  title?: string;
  hint?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("rounded-xl border bg-card p-5", className)}>
      {title ? (
        <div className="mb-4 grid grid-cols-[minmax(0,1fr)_auto] items-start gap-3">
          <div className="min-w-0">
            <h2 className="text-base font-semibold">{title}</h2>
            {hint ? <p className="mt-0.5 text-sm text-muted-foreground">{hint}</p> : null}
          </div>
          {action ? <div className="shrink-0">{action}</div> : null}
        </div>
      ) : null}
      {children}
    </section>
  );
}

export function Stat({
  label,
  value,
  unit,
  note,
  tone = "default",
}: {
  label: string;
  value: string;
  unit?: string;
  note?: string;
  tone?: "default" | "primary" | "warning" | "critical" | "success";
}) {
  const toneClass = {
    default: "text-foreground",
    primary: "text-primary",
    warning: "text-warning",
    critical: "text-destructive",
    success: "text-success",
  }[tone];
  return (
    <div className="rounded-xl border bg-card p-4">
      <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className={cn("mt-2 font-mono text-3xl font-medium tabular-nums", toneClass)}>
        {value}
        {unit ? <span className="ml-1 text-base text-muted-foreground">{unit}</span> : null}
      </p>
      {note ? <p className="mt-1 text-sm text-muted-foreground">{note}</p> : null}
    </div>
  );
}

const LEVEL_CLASS: Record<AlertLevel, string> = {
  critical: "border-destructive/40 bg-destructive/15 text-destructive",
  warning: "border-warning/40 bg-warning/15 text-warning",
  watch: "border-watch/40 bg-watch/10 text-watch",
};

export function LevelBadge({ level }: { level: AlertLevel | null }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium",
        level ? LEVEL_CLASS[level] : "border-success/40 bg-success/10 text-success",
      )}
    >
      <span className="size-1.5 rounded-full bg-current" />
      {level ? ALERT_COPY[level].label : "Normal"}
    </span>
  );
}

export function LoadBar({ pct, level }: { pct: number; level: AlertLevel | null }) {
  const fill =
    level === "critical"
      ? "bg-destructive"
      : level === "warning"
        ? "bg-warning"
        : level === "watch"
          ? "bg-watch"
          : "bg-primary";
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
      <div
        className={cn(
          "h-full rounded-full transition-all duration-500 ease-out",
          fill,
          (level === "critical" || level === "warning") && "gp-shimmer-bar",
        )}
        style={{ width: `${Math.min(pct, 100)}%` }}
      />
    </div>
  );
}
