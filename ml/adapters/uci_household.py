"""Adapter for UCI Individual Household Electric Power Consumption (practice only)."""

from __future__ import annotations

import pandas as pd

from .base import Provenance, validate_canonical

UCI_PROVENANCE = Provenance(
    source_dataset="uci_household_power",
    asset_level="household_practice",
    license_note="CC BY 4.0 (UCI Machine Learning Repository). Practice/benchmarking ONLY — NOT 11 kV feeder data.",
    source_timezone="Europe/Paris (local clock, naive)",
    target_timezone="Europe/Paris",
    source_units="Global_active_power in kW (1-minute resolution)",
    conversion_formula="load_mw = resample('15min').mean(Global_active_power) / 1000.0",
    interval_minutes=15,
    notes="Do not combine household consumption with TPCODL 11 kV feeder data or official hackathon metrics.",
)


def adapt_uci_household(
    df: pd.DataFrame,
    feeder_id: str = "UCI_HH_001",
) -> tuple[pd.DataFrame, Provenance]:
    """Converts raw semicolon-parsed UCI household DataFrame into 15-min canonical schema."""
    req = {"Date", "Time", "Global_active_power"}
    miss = sorted(req - set(df.columns))
    if miss:
        raise ValueError(f"UCI household input missing columns: {miss}")

    work = df.copy()
    work["timestamp"] = pd.to_datetime(
        work["Date"].astype(str) + " " + work["Time"].astype(str),
        dayfirst=True,
        errors="coerce",
    )
    work["kw"] = pd.to_numeric(work["Global_active_power"], errors="coerce")
    work["v"] = pd.to_numeric(work["Voltage"], errors="coerce") if "Voltage" in work.columns else pd.NA
    work = work.dropna(subset=["timestamp"]).set_index("timestamp").sort_index()

    resampled = pd.DataFrame({
        "load_mw": work["kw"].resample("15min").mean() / 1000.0,
        "voltage_v": work["v"].resample("15min").mean() if "Voltage" in work.columns else pd.NA,
    }).reset_index()

    resampled["feeder_id"] = feeder_id
    resampled["source_dataset"] = UCI_PROVENANCE.source_dataset
    resampled["quality_flag"] = resampled["load_mw"].isna().map({True: "missing", False: "ok"})
    return validate_canonical(resampled), UCI_PROVENANCE
