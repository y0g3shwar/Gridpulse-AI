import { describe, expect, it } from "vitest";

import { findAlerts, levelAt, type AlertInput } from "@/lib/alerts";

const base: Omit<AlertInput, "meanMw" | "upperMw"> = {
  id: "F01",
  name: "Test feeder",
  district: "Test",
  capacityMw: 100,
  startMs: 0,
  stepMs: 900_000,
};

describe("alert levels", () => {
  it("is critical when the forecast reaches rated capacity", () => {
    expect(levelAt(100, 105, 100, 85)).toBe("critical");
  });

  it("is a warning when the forecast reaches the threshold but not capacity", () => {
    expect(levelAt(85, 90, 100, 85)).toBe("warning");
    expect(levelAt(99.9, 104, 100, 85)).toBe("warning");
  });

  it("is a watch when only the upper bound reaches the threshold", () => {
    expect(levelAt(80, 86, 100, 85)).toBe("watch");
  });

  it("raises nothing when the whole forecast range stays below the threshold", () => {
    expect(levelAt(70, 84.9, 100, 85)).toBeNull();
  });
});

describe("alert windows", () => {
  it("merges consecutive intervals and reports the most severe level and the peak", () => {
    const alerts = findAlerts(
      { ...base, meanMw: [50, 82, 90, 101, 88, 50, 50, 86], upperMw: [55, 87, 95, 106, 93, 55, 55, 91] },
      85,
    );
    expect(alerts).toHaveLength(2);
    expect(alerts[0]).toMatchObject({
      level: "critical",
      startMs: 900_000,
      endMs: 5 * 900_000,
      peakMw: 101,
      peakMs: 3 * 900_000,
    });
    expect(alerts[1]).toMatchObject({ level: "warning", startMs: 7 * 900_000, endMs: 8 * 900_000 });
  });

  it("raises more alerts when the operator lowers the threshold", () => {
    const series = { ...base, meanMw: [60, 72, 60], upperMw: [64, 76, 64] };
    expect(findAlerts(series, 85)).toHaveLength(0);
    expect(findAlerts(series, 70)).toHaveLength(1);
  });
});
