"""Canonical load-forecasting schema and dataset adapter utilities."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import pandas as pd

CANONICAL_REQUIRED_COLS = ["timestamp", "feeder_id", "load_mw", "source_dataset"]
CANONICAL_OPTIONAL_COLS = [
    "temperature_c",
    "humidity_pct",
    "rainfall_mm",
    "voltage_v",
    "current_a",
    "power_factor",
    "thd_i_pct",
    "quality_flag",
]
CANONICAL_COLS = CANONICAL_REQUIRED_COLS + CANONICAL_OPTIONAL_COLS


@dataclass(frozen=True)
class Provenance:
    source_dataset: str
    asset_level: str  # e.g. "11kv_feeder", "household_practice", "national_grid_practice"
    license_note: str
    source_timezone: str
    target_timezone: str
    source_units: str
    conversion_formula: str
    interval_minutes: int
    notes: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def validate_canonical(df: pd.DataFrame) -> pd.DataFrame:
    """Validates required canonical columns and types without inventing missing telemetry."""
    missing = sorted(set(CANONICAL_REQUIRED_COLS) - set(df.columns))
    if missing:
        raise ValueError(f"Canonical dataframe missing required columns: {missing}")

    out = df.copy()
    out["timestamp"] = pd.to_datetime(out["timestamp"])
    out["feeder_id"] = out["feeder_id"].astype(str)
    out["load_mw"] = pd.to_numeric(out["load_mw"], errors="coerce")
    out["source_dataset"] = out["source_dataset"].astype(str)
    for col in CANONICAL_OPTIONAL_COLS:
        if col not in out.columns:
            out[col] = pd.NA
    return out[CANONICAL_COLS].sort_values(["feeder_id", "timestamp"]).reset_index(drop=True)
