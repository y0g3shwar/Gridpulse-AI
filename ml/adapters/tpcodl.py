"""Adapter for the official TPCODL Statement 1 11 kV feeder Parquet dataset."""

from __future__ import annotations

import pandas as pd

from .base import Provenance, validate_canonical

STEP = pd.Timedelta(minutes=15)

TPCODL_PROVENANCE = Provenance(
    source_dataset="tpcodl_statement_1",
    asset_level="11kv_feeder",
    license_note="Odisha Energy Innovation Hackathon 2027 restricted utility dataset. Do not publish raw data.",
    source_timezone="Asia/Kolkata (naive local IST)",
    target_timezone="Asia/Kolkata",
    source_units="Int-kWh-I (secondary 15-min kWh), VR/VY/VB (primary V), IR/IY/IB (secondary A)",
    conversion_formula="MW = Int-kWh-I * multiplying_factor * 4 / 1000",
    interval_minutes=15,
    notes="INTERVAL_END_TIME shifted by -15 min to interval start so 23:45-24:00 stays on its actual calendar day.",
)


def adapt_tpcodl(
    load_df: pd.DataFrame,
    multiplying_factor: float,
    feeder_id: str,
) -> tuple[pd.DataFrame, Provenance]:
    """Converts one TPCODL feeder's raw load survey rows into canonical schema."""
    req = {"INTERVAL_END_TIME", "Int-kWh-I"}
    miss = sorted(req - set(load_df.columns))
    if miss:
        raise ValueError(f"TPCODL input missing columns: {miss}")

    ts = pd.to_datetime(load_df["INTERVAL_END_TIME"]) - STEP
    kwh = pd.to_numeric(load_df["Int-kWh-I"], errors="coerce")
    load_mw = kwh * float(multiplying_factor) * 4.0 / 1000.0

    v_mean = None
    if {"VR", "VY", "VB"}.issubset(load_df.columns):
        v_mean = (load_df["VR"] + load_df["VY"] + load_df["VB"]) / 3.0
    i_mean = None
    if {"IR", "IY", "IB"}.issubset(load_df.columns):
        i_mean = (load_df["IR"] + load_df["IY"] + load_df["IB"]) / 3.0 * float(multiplying_factor)
    pf = None
    if "Int-kVAh-I" in load_df.columns:
        pf = (kwh / load_df["Int-kVAh-I"].replace(0, pd.NA)).clip(0, 1.0)
    thd_i = None
    if {"THD-IR", "THD-IY", "THD-IB"}.issubset(load_df.columns):
        thd_i = (load_df["THD-IR"] + load_df["THD-IY"] + load_df["THD-IB"]) / 3.0

    q_flag = pd.Series("ok", index=load_df.index, dtype="object")
    if v_mean is not None:
        v_sum = load_df["VR"].fillna(0) + load_df["VY"].fillna(0) + load_df["VB"].fillna(0)
        q_flag = q_flag.mask((kwh == 0) & (v_sum < 100), "zero_outage")
        q_flag = q_flag.mask((kwh == 0) & (v_sum >= 100), "zero_noload")
    q_flag = q_flag.mask(kwh < 0, "negative_kwh")
    q_flag = q_flag.mask(kwh.isna(), "missing")

    temp = load_df["TermTemp"].mask(load_df["TermTemp"] <= 0) if "TermTemp" in load_df.columns else pd.NA

    out = pd.DataFrame({
        "timestamp": ts,
        "feeder_id": feeder_id,
        "load_mw": load_mw,
        "source_dataset": TPCODL_PROVENANCE.source_dataset,
        "temperature_c": temp,
        "humidity_pct": pd.NA,
        "rainfall_mm": pd.NA,
        "voltage_v": v_mean if v_mean is not None else pd.NA,
        "current_a": i_mean if i_mean is not None else pd.NA,
        "power_factor": pf if pf is not None else pd.NA,
        "thd_i_pct": thd_i if thd_i is not None else pd.NA,
        "quality_flag": q_flag,
    })
    return validate_canonical(out), TPCODL_PROVENANCE
