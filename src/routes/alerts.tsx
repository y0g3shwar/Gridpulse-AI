import { createFileRoute, Link } from "@tanstack/react-router";

import { LevelBadge, Panel, Stat } from "@/components/panel";
import { Button } from "@/components/ui/button";
import { ALERT_COPY } from "@/lib/alerts";
import { fmtMw, fmtRange, fmtTime } from "@/lib/grid-data";
import { useSettings } from "@/lib/settings";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/alerts")({
  head: () => ({
    meta: [
      { title: "Alerts | GridPulse AI" },
      { name: "description", content: "Upcoming peak-demand and supply-demand imbalance warnings for every feeder, with a configurable threshold." },
      { property: "og:title", content: "Alerts | GridPulse AI" },
      { property: "og:description", content: "Upcoming peak-demand and supply-demand imbalance warnings for every feeder, with a configurable threshold." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
  }),
  component: Alerts,
});

function Alerts() {
  const { alerts, thresholdPct, acknowledged, toggleAcknowledged } = useSettings();
  const count = (level: string) => alerts.filter((a) => a.level === level).length;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold sm:text-3xl">Alerts</h1>
        <p className="mt-1 text-muted-foreground">
          Windows in the next 24 hours where a feeder is forecast to reach {thresholdPct}% of its estimated
          operational peak limit (28-day P99.5 × 1.04). Move the threshold in the top bar to see how the list changes.
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Critical" value={String(count("critical"))} tone="critical" note="Forecast reaches rated capacity" />
        <Stat label="Warning" value={String(count("warning"))} tone="warning" note={`Forecast reaches ${thresholdPct}% of capacity`} />
        <Stat label="Watch" value={String(count("watch"))} note="Only the upper bound of the range reaches the threshold" />
      </div>

      <Panel title="Alert windows" hint="Most severe first, then by start time.">
        {alerts.length === 0 ? (
          <p className="text-sm text-muted-foreground">No alerts at this threshold.</p>
        ) : (
          <ul className="space-y-3" data-testid="alert-list">
            {alerts.map((a) => {
              const done = acknowledged.has(a.id);
              return (
                <li
                  key={a.id}
                  className={cn(
                    "grid gap-3 rounded-lg border bg-background/40 p-4 md:grid-cols-[minmax(0,1fr)_auto] md:items-center",
                    done && "opacity-55",
                  )}
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <LevelBadge level={a.level} />
                      <Link
                        to="/feeders"
                        search={{ feeder: a.feederId }}
                        className="font-medium hover:text-primary hover:underline"
                      >
                        {a.district} · {a.feederName}
                      </Link>
                      <span className="font-mono text-sm text-muted-foreground">
                        {fmtRange(a.startMs, a.endMs)}
                      </span>
                    </div>
                    <p className="mt-2 text-sm text-muted-foreground">
                      Peak {fmtMw(a.peakMw)} MW at {fmtTime(a.peakMs)}, {a.peakPct.toFixed(0)}% of{" "}
                      {a.capacityMw.toFixed(0)} MW. {ALERT_COPY[a.level].action}
                    </p>
                  </div>
                  <Button variant={done ? "ghost" : "secondary"} size="sm" onClick={() => toggleAcknowledged(a.id)}>
                    {done ? "Acknowledged" : "Acknowledge"}
                  </Button>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
    </div>
  );
}
