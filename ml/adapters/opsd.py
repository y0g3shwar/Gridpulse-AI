"""Adapter for Open Power System Data (OPSD) time series (practice/generalisation only)."""

from __future__ import annotations

import pandas as pd

from .base import Provenance, validate_canonical

OPSD_PROVENANCE = Provenance(
    source_dataset="opsd_time_series",
    asset_level="national_grid_practice",
    license_note="CC BY 4.0 (Open Power System Data). Practice/benchmarking ONLY — NOT 11 kV feeder data.",
    source_timezone="UTC (ISO-8601)",
    target_timezone="UTC",
    source_units="MW (15-min or 60-min actual load column)",
    conversion_formula="load_mw = load_actual_mw (no scaling required)",
    interval_minutes=15,
    notes="Do not combine national/regional grid load with TPCODL 11 kV feeder data or official hackathon metrics.",
)


def adapt_opsd(
    df: pd.DataFrame,
    load_col: str,
    timestamp_col: str = "utc_timestamp",
    series_id: str = "OPSD_SERIES",
) -> tuple[pd.DataFrame, Provenance]:
    """Converts one OPSD load column into canonical schema without inventing missing values."""
    req = {timestamp_col, load_col}
    miss = sorted(req - set(df.columns))
    if miss:
        raise ValueError(f"OPSD input missing columns: {miss}")

    load_mw = pd.to_numeric(df[load_col], errors="coerce")
    out = pd.DataFrame({
        "timestamp": pd.to_datetime(df[timestamp_col], utc=True).dt.tz_convert(None),
        "feeder_id": series_id,
        "load_mw": load_mw,
        "source_dataset": OPSD_PROVENANCE.source_dataset,
        "quality_flag": load_mw.isna().map({True: "missing", False: "ok"}),
    })
    return validate_canonical(out), OPSD_PROVENANCE
