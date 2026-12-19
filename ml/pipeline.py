"""
GridPulse AI - forecasting pipeline for the TPCODL Statement 1 dataset.

  1. Fleet profiling         DuckDB pass over all 41.25M rows (train + val) and feeder master
  2. Cohort selection        Balanced, high-coverage 11 kV feeders across all 5 TPCODL circles
  3. Data processing         Duplicates, gaps, outage/no-load taxonomy, stuck & Hampel repair
  4. Feature engineering     Calendar, Odisha holidays, >=24h load lags, >=24h meter telemetry
  5. LightGBM engine         Chronological split matching official train/val boundaries
  6. Evaluation              MAE / RMSE / MAPE vs. 4-week same-weekday-and-slot baseline
  7. Uncertainty             Per-feeder split-conformal 90% prediction intervals
  8. Export                  Compact JSON for the DISCOM operator dashboard

Physical scaling note:
  The utility README notes that multiplying_factor (CT/PT ratio) application was
  not confirmed. Profiling across all 1,224 active meters in June 2026 proves that
  Int-kWh-I and phase currents (IR/IY/IB) are secondary values while voltages
  (VR/VY/VB) are ~6,000-6,350 V primary phase voltages:
      MW = Int-kWh-I * multiplying_factor * 4 / 1000
  This yields physically consistent 0.3-12 MW 11 kV feeders across all MF tiers
  (40 -> 0.73 MW median, 200 -> 0.71 MW, 400 -> 1.39 MW, 600 -> 1.39 MW).

Usage:
    .venv/Scripts/python.exe ml/pipeline.py --root ml/.work/dataset/statement_1 --out src/data/gridpulse.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow as pa
import sklearn

MODEL_VERSION = "tpcodl-final-v1"
TIMEZONE = "Asia/Kolkata"
UNITS = "MW"
SCALING_FORMULA = "MW = Int-kWh-I * multiplying_factor * 4 / 1000"
OFFICIAL_SPLIT_PROTOCOL = {
    "officialTrainFolder": "train/feeder_load_survey (Sep 2025 boundary + Oct 2025 - Jul 2026)",
    "officialValFolder": "val/feeder_load_survey (Aug - Sep 2026; Sep 2026 has a documented missing batch)",
    "officialTestFolder": "test/feeder_load_survey/2026-10.parquet (Oct 2026; targets withheld by organisers)",
    "internalChronologicalSplits": {
        "train": "2025-10-15 to 2026-05-31 (fit model, inside official train/)",
        "tune": "2026-06-01 to 2026-06-30 (early stopping & hyperparameter selection, inside official train/)",
        "calibration": "2026-07-01 to 2026-07-31 (split-conformal 90% interval calibration, inside official train/)",
        "validation": "2026-08-01 to 2026-08-31 (August 2026 validation/backtest, inside official val/ — NOT final official test)",
    },
    "officialTestUsedInTraining": False,
    "officialTestStatus": "withheld_targets_oct_2026",
}
REQUIRED_MASTER_COLS = ["METER_CODE", "feeder_mask_id", "circle", "division", "substation", "multiplying_factor"]
REQUIRED_LOAD_COLS = [
    "METER_CODE", "INTERVAL_END_TIME", "Int-kWh-I", "Int-kWh-E", "Int-kVAh-I",
    "VR", "VY", "VB", "THD-IR", "THD-IY", "THD-IB", "TermTemp", "CSQ",
]

STEP = pd.Timedelta(minutes=15)
DAY = 96
HORIZON = 96
COVERAGE_TARGET = 0.90
HISTORY_STEPS = 192  # 48 h of history shown on the dashboard
BACKTEST_STEPS = 288  # 3 days of backtest shown on the dashboard

# Public holidays & major Odisha festivals across Oct 2025 - Oct 2026
ODISHA_HOLIDAYS = [
    {"date": "2025-10-02", "name": "Gandhi Jayanti / Dussehra"},
    {"date": "2025-10-20", "name": "Diwali / Kali Puja"},
    {"date": "2025-11-05", "name": "Kartika Purnima"},
    {"date": "2025-12-25", "name": "Christmas Day"},
    {"date": "2026-01-01", "name": "New Year's Day"},
    {"date": "2026-01-14", "name": "Makar Sankranti"},
    {"date": "2026-01-23", "name": "Basant Panchami / Netaji Jayanti"},
    {"date": "2026-01-26", "name": "Republic Day"},
    {"date": "2026-02-15", "name": "Maha Shivaratri"},
    {"date": "2026-03-04", "name": "Holi / Dola Purnima"},
    {"date": "2026-03-21", "name": "Id-ul-Fitr"},
    {"date": "2026-03-27", "name": "Ram Navami"},
    {"date": "2026-04-01", "name": "Utkal Divas"},
    {"date": "2026-04-03", "name": "Good Friday"},
    {"date": "2026-04-14", "name": "Maha Vishuba Sankranti"},
    {"date": "2026-05-01", "name": "May Day"},
    {"date": "2026-06-14", "name": "Raja Parba"},
    {"date": "2026-06-15", "name": "Raja Parba"},
    {"date": "2026-06-16", "name": "Raja Parba"},
    {"date": "2026-07-16", "name": "Rath Yatra"},
    {"date": "2026-08-15", "name": "Independence Day"},
    {"date": "2026-08-28", "name": "Raksha Bandhan"},
    {"date": "2026-09-14", "name": "Ganesh Chaturthi"},
    {"date": "2026-09-15", "name": "Nuakhai"},
    {"date": "2026-10-02", "name": "Gandhi Jayanti"},
    {"date": "2026-10-20", "name": "Dussehra"},
]

FEATURES = [
    "feeder_code", "circle_code", "division_code", "multiplying_factor", "log_slot_mean_7d",
    "slot", "hour", "dow", "is_weekend", "is_holiday", "month", "doy_sin", "doy_cos",
    "lag_1d", "lag_2d", "lag_3d", "lag_7d", "lag_14d",
    "prev_day_mean", "prev_day_max", "prev_day_min",
    "slot_mean_7d", "slot_med_7d", "slot_std_7d", "slot_ewm_3d",
    "seasonal_avg_4w", "seasonal_med_4w", "same_slot_trend_7d",
    "lag_1d_rel", "lag_2d_rel", "lag_7d_rel", "seasonal_rel", "seasonal_med_rel", "prev_day_rel",
    "lag_1d_vs_base", "lag_7d_vs_base",
    "holiday_lag_1d", "holiday_lag_7d",
    "temp_lag_1d", "temp_mean_prev_day", "temp_max_prev_day", "temp_anom_7d",
    "pf_lag_1d", "v_mean_lag_1d", "thd_i_lag_1d",
]
TARGET = "load_rel"

FEATURE_LABELS = {
    "feeder_code": "Feeder",
    "circle_code": "Circle",
    "division_code": "Division",
    "multiplying_factor": "Meter MF (CT ratio)",
    "log_slot_mean_7d": "Feeder scale (log 7-day mean)",
    "slot": "Time of day (15-min slot)",
    "hour": "Hour",
    "dow": "Day of week",
    "is_weekend": "Weekend",
    "is_holiday": "Odisha holiday / festival",
    "month": "Month",
    "doy_sin": "Season (sin)",
    "doy_cos": "Season (cos)",
    "lag_1d": "Load 1 day ago",
    "lag_2d": "Load 2 days ago",
    "lag_3d": "Load 3 days ago",
    "lag_7d": "Load 7 days ago",
    "lag_14d": "Load 14 days ago",
    "prev_day_mean": "Mean load, previous day",
    "prev_day_max": "Peak load, previous day",
    "prev_day_min": "Minimum load, previous day",
    "slot_mean_7d": "Same-slot mean, last 7 days",
    "slot_med_7d": "Same-slot median, last 7 days",
    "slot_std_7d": "Same-slot spread, last 7 days",
    "slot_ewm_3d": "Same-slot recent weighted avg",
    "seasonal_avg_4w": "Same weekday & slot, last 4 weeks",
    "seasonal_med_4w": "Same weekday & slot median, 4 weeks",
    "same_slot_trend_7d": "Recent vs. 4-week same-slot trend",
    "lag_1d_rel": "Yesterday vs. weekly pattern",
    "lag_2d_rel": "2 days ago vs. weekly pattern",
    "lag_7d_rel": "Last week vs. weekly pattern",
    "seasonal_rel": "4-week average vs. weekly pattern",
    "seasonal_med_rel": "4-week median vs. weekly pattern",
    "prev_day_rel": "Previous-day level vs. last week",
    "lag_1d_vs_base": "Yesterday vs. 4-week baseline",
    "lag_7d_vs_base": "Last week vs. 4-week baseline",
    "holiday_lag_1d": "Yesterday was a holiday",
    "holiday_lag_7d": "Same day last week was a holiday",
    "temp_lag_1d": "Terminal temp 1 day ago",
    "temp_mean_prev_day": "Mean terminal temp, prev. day",
    "temp_max_prev_day": "Max terminal temp, prev. day",
    "temp_anom_7d": "Terminal temp vs. last 7 days",
    "pf_lag_1d": "Power factor 1 day ago",
    "v_mean_lag_1d": "Mean phase voltage 1 day ago",
    "thd_i_lag_1d": "Current THD 1 day ago",
}


# --------------------------------------------------------------------------- #
# 1. Fleet-wide DuckDB summary (all 41.25M rows)
# --------------------------------------------------------------------------- #
def profile_fleet(con: duckdb.DuckDBPyConnection, master_p: str, train_glob: str, val_glob: str, test_p: str) -> dict:
    master_totals = con.sql(f"""
        SELECT COUNT(*) AS feeders, COUNT(DISTINCT circle) AS circles,
               COUNT(DISTINCT division) AS divisions, COUNT(DISTINCT substation) AS substations
        FROM '{master_p}'
    """).limit(1).fetchall()[0]

    obs_totals = con.sql(f"""
        SELECT COUNT(*) AS rows,
               COUNT(DISTINCT METER_CODE) AS active_meters,
               COUNT(*) - COUNT(DISTINCT (METER_CODE, INTERVAL_END_TIME)) AS duplicates,
               COUNT(*) FILTER (WHERE "Int-kWh-I" < 0) AS negative_kwh,
               COUNT(*) FILTER (WHERE "Int-kWh-I" = 0 AND (VR + VY + VB) < 100) AS zero_outage,
               COUNT(*) FILTER (WHERE "Int-kWh-I" = 0 AND (VR + VY + VB) >= 100) AS zero_noload,
               COUNT(*) FILTER (WHERE "Int-kWh-E" > 0) AS reverse_export_rows
        FROM read_parquet(['{train_glob}', '{val_glob}'])
    """).limit(1).fetchall()[0]

    test_totals = con.sql(f"""
        SELECT COUNT(*) AS rows, COUNT(DISTINCT METER_CODE) AS meters,
               MIN(INTERVAL_END_TIME) AS min_ts, MAX(INTERVAL_END_TIME) AS max_ts
        FROM '{test_p}'
    """).limit(1).fetchall()[0]

    # Circle breakdown using August 2026 (clean month across all 5 circles) + Sep 2026 gap count
    circle_df = con.sql(f"""
        WITH aug AS (
            SELECT l.METER_CODE,
                   AVG(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0) AS mean_mw,
                   QUANTILE_CONT(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0, 0.99) AS p99_mw,
                   AVG(CASE WHEN l."Int-kWh-I" = 0 THEN 1.0 ELSE 0.0 END) * 100 AS zero_pct,
                   AVG(CASE WHEN l."Int-kWh-E" > 0 THEN 1.0 ELSE 0.0 END) * 100 AS export_pct,
                   MEDIAN(CASE WHEN l."Int-kVAh-I" > 0.05 THEN LEAST(l."Int-kWh-I" / l."Int-kVAh-I", 1.0) END) AS pf,
                   AVG(CASE WHEN l.TermTemp > 0 THEN l.TermTemp END) AS avg_temp
            FROM '{val_glob}' l
            JOIN '{master_p}' m USING (METER_CODE)
            WHERE l.INTERVAL_END_TIME >= TIMESTAMP '2026-08-01 00:15:00'
              AND l.INTERVAL_END_TIME <= TIMESTAMP '2026-09-01 00:00:00'
            GROUP BY 1
        ),
        sep AS (
            SELECT m.circle, COUNT(DISTINCT l.METER_CODE) AS sep_meters
            FROM '{val_glob}' l
            JOIN '{master_p}' m USING (METER_CODE)
            WHERE l.INTERVAL_END_TIME >= TIMESTAMP '2026-09-01 00:15:00'
              AND l.INTERVAL_END_TIME < TIMESTAMP '2026-09-30 00:00:00'
            GROUP BY 1
        ),
        mast AS (
            SELECT circle, COUNT(*) AS master_feeders,
                   COUNT(DISTINCT division) AS divisions,
                   COUNT(DISTINCT substation) AS substations
            FROM '{master_p}'
            GROUP BY 1
        )
        SELECT mast.circle, mast.master_feeders, mast.divisions, mast.substations,
               COUNT(aug.METER_CODE) AS aug_active_feeders,
               COALESCE(sep.sep_meters, 0) AS sep_active_feeders,
               ROUND(SUM(aug.mean_mw), 1) AS mean_total_mw,
               ROUND(SUM(aug.p99_mw), 1) AS p99_sum_mw,
               ROUND(MEDIAN(aug.mean_mw), 2) AS median_feeder_mw,
               ROUND(AVG(aug.zero_pct), 1) AS zero_pct,
               ROUND(AVG(aug.export_pct), 2) AS export_pct,
               ROUND(MEDIAN(aug.pf), 3) AS median_pf,
               ROUND(AVG(aug.avg_temp), 1) AS avg_temp_c
        FROM mast
        LEFT JOIN '{master_p}' m ON m.circle = mast.circle
        LEFT JOIN aug ON aug.METER_CODE = m.METER_CODE
        LEFT JOIN sep ON sep.circle = mast.circle
        GROUP BY 1, 2, 3, 4, sep.sep_meters
        ORDER BY aug_active_feeders DESC
    """).df()

    monthly_df = con.sql(f"""
        SELECT strftime(l.INTERVAL_END_TIME - INTERVAL 15 MINUTE, '%Y-%m') AS month,
               COUNT(*) AS rows,
               COUNT(DISTINCT l.METER_CODE) AS active_meters,
               ROUND(AVG(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0), 3) AS avg_mw_per_feeder,
               ROUND(AVG(CASE WHEN l.TermTemp > 0 THEN l.TermTemp END), 1) AS avg_temp_c,
               ROUND(AVG(CASE WHEN l."Int-kWh-I" = 0 THEN 1.0 ELSE 0.0 END) * 100, 1) AS zero_pct,
               ROUND(AVG(CASE WHEN l."Int-kWh-E" > 0 THEN 1.0 ELSE 0.0 END) * 100, 2) AS export_pct
        FROM read_parquet(['{train_glob}', '{val_glob}']) l
        JOIN '{master_p}' m USING (METER_CODE)
        WHERE strftime(l.INTERVAL_END_TIME - INTERVAL 15 MINUTE, '%Y-%m') >= '2025-10'
        GROUP BY 1
        ORDER BY 1
    """).df()

    june_p = str(Path(train_glob).parent / "2026-06.parquet").replace("\\", "/")
    mf_proof_df = con.sql(f"""
        SELECT m.multiplying_factor AS mf,
               COUNT(DISTINCT l.METER_CODE) AS meters,
               ROUND(MEDIAN(l."Int-kWh-I"), 2) AS med_raw_kwh,
               ROUND(MEDIAN(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0), 2) AS med_scaled_mw,
               ROUND(MEDIAN((l.IR + l.IY + l.IB) / 3.0), 2) AS med_i_sec,
               ROUND(MEDIAN((l.IR + l.IY + l.IB) / 3.0 * m.multiplying_factor), 1) AS med_i_pri
        FROM '{june_p}' l
        JOIN '{master_p}' m USING (METER_CODE)
        WHERE l."Int-kWh-I" > 0 AND l.VR > 1000
        GROUP BY 1
        HAVING COUNT(DISTINCT l.METER_CODE) >= 20
        ORDER BY 1
    """).df()

    return {
        "masterFeeders": int(master_totals[0]),
        "circlesCount": int(master_totals[1]),
        "divisionsCount": int(master_totals[2]),
        "substationsCount": int(master_totals[3]),
        "observedRows": int(obs_totals[0]),
        "activeMeters": int(obs_totals[1]),
        "duplicates": int(obs_totals[2]),
        "negativeKwh": int(obs_totals[3]),
        "zeroOutageRows": int(obs_totals[4]),
        "zeroNoLoadRows": int(obs_totals[5]),
        "reverseExportRows": int(obs_totals[6]),
        "testWindow": {
            "rows": int(test_totals[0]),
            "meters": int(test_totals[1]),
            "from": pd.Timestamp(test_totals[2]).isoformat(),
            "to": pd.Timestamp(test_totals[3]).isoformat(),
        },
        "circles": [
            {
                "circle": str(r.circle),
                "masterFeeders": int(r.master_feeders),
                "divisions": int(r.divisions),
                "substations": int(r.substations),
                "augActiveFeeders": int(r.aug_active_feeders),
                "sepActiveFeeders": int(r.sep_active_feeders),
                "meanTotalMw": float(r.mean_total_mw),
                "p99SumMw": float(r.p99_sum_mw),
                "medianFeederMw": float(r.median_feeder_mw),
                "zeroPct": float(r.zero_pct),
                "exportPct": float(r.export_pct),
                "medianPf": float(r.median_pf),
                "avgTempC": float(r.avg_temp_c),
            }
            for r in circle_df.itertuples()
        ],
        "monthly": [
            {
                "month": str(r.month),
                "rows": int(r.rows),
                "activeMeters": int(r.active_meters),
                "avgMwPerFeeder": float(r.avg_mw_per_feeder),
                "avgTempC": float(r.avg_temp_c),
                "zeroPct": float(r.zero_pct),
                "exportPct": float(r.export_pct),
            }
            for r in monthly_df.itertuples()
        ],
        "mfScalingProof": [
            {
                "mf": int(r.mf),
                "meters": int(r.meters),
                "medRawKwh": float(r.med_raw_kwh),
                "medScaledMw": float(r.med_scaled_mw),
                "medISec": float(r.med_i_sec),
                "medIPri": float(r.med_i_pri),
            }
            for r in mf_proof_df.itertuples()
        ],
        "scalingNote": "Int-kWh-I and phase currents (IR/IY/IB) are multiplied by multiplying_factor (CT ratio) to obtain primary MW and A; voltages (~6.0-6.35 kV phase-neutral) are already primary.",
    }


# --------------------------------------------------------------------------- #
# 2. Cohort selection: 5 balanced high-coverage feeders per circle
# --------------------------------------------------------------------------- #
def select_cohort(
    con: duckdb.DuckDBPyConnection,
    master_p: str,
    train_glob: str,
    val_glob: str,
    now_ts: pd.Timestamp,
    per_circle: int,
) -> pd.DataFrame:
    tail_start = (now_ts - pd.Timedelta(days=3) + STEP).strftime("%Y-%m-%d %H:%M:%S")
    end_str = now_ts.strftime("%Y-%m-%d %H:%M:%S")
    candidates = con.sql(f"""
        WITH stats AS (
            SELECT l.METER_CODE,
                   COUNT(*) AS total_rows,
                   COUNT(*) FILTER (WHERE l.INTERVAL_END_TIME >= TIMESTAMP '{tail_start}' AND l.INTERVAL_END_TIME <= TIMESTAMP '{end_str}') AS tail_rows,
                   AVG(CASE WHEN l."Int-kWh-I" = 0 THEN 1.0 ELSE 0.0 END) AS zero_frac,
                   MEDIAN(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0) AS med_mw,
                   QUANTILE_CONT(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0, 0.995) AS p995_mw
            FROM read_parquet(['{train_glob}', '{val_glob}']) l
            JOIN '{master_p}' m USING (METER_CODE)
            WHERE l.INTERVAL_END_TIME <= TIMESTAMP '{end_str}'
            GROUP BY 1
            HAVING total_rows >= 29500
               AND tail_rows >= 285
               AND zero_frac < 0.04
               AND med_mw >= 0.35
               AND p995_mw <= 15.0
               AND p995_mw >= 0.8
        )
        SELECT m.METER_CODE, m.feeder_mask_id, m.circle, m.division, m.substation, m.multiplying_factor,
               s.total_rows, s.zero_frac, s.med_mw, s.p995_mw
        FROM stats s
        JOIN '{master_p}' m USING (METER_CODE)
        ORDER BY m.circle, s.med_mw
    """).df()

    chosen_rows = []
    for circle, grp in candidates.groupby("circle", sort=True):
        grp = grp.sort_values("med_mw").reset_index(drop=True)
        n = len(grp)
        if n <= per_circle:
            chosen_rows.append(grp)
            continue
        # Target size quantiles while preferring distinct divisions and substations
        targets = np.linspace(0.15, 0.92, per_circle)
        picked_idx: list[int] = []
        used_subs: set[str] = set()
        used_divs: set[str] = set()
        for q in targets:
            target_pos = int(round(q * (n - 1)))
            order = sorted(range(n), key=lambda i: abs(i - target_pos))
            chosen = None
            # Prefer unused division AND unused substation first
            for i in order:
                if i in picked_idx:
                    continue
                row = grp.iloc[i]
                if row["division"] not in used_divs and row["substation"] not in used_subs:
                    chosen = i
                    break
            if chosen is None:
                for i in order:
                    if i in picked_idx:
                        continue
                    if grp.iloc[i]["substation"] not in used_subs:
                        chosen = i
                        break
            if chosen is None:
                for i in order:
                    if i not in picked_idx:
                        chosen = i
                        break
            if chosen is not None:
                picked_idx.append(chosen)
                used_subs.add(str(grp.iloc[chosen]["substation"]))
                used_divs.add(str(grp.iloc[chosen]["division"]))
        chosen_rows.append(grp.iloc[sorted(picked_idx)])
    cohort = pd.concat(chosen_rows, ignore_index=True).sort_values(["circle", "division", "feeder_mask_id"]).reset_index(drop=True)
    return cohort


# --------------------------------------------------------------------------- #
# 3. Data processing & cleaning
# --------------------------------------------------------------------------- #
def infer_archetype(clean_load: pd.Series) -> str:
    """Infers a descriptive load profile archetype from historical MW (no ground-truth type column)."""
    hours = clean_load.index.hour
    mean_all = float(clean_load.mean())
    if mean_all <= 0:
        return "mixed"
    profile = clean_load.groupby(hours).mean() / mean_all
    morning = float(profile.loc[[5, 6, 7, 8]].mean())
    midday = float(profile.loc[[11, 12, 13, 14, 15]].mean())
    evening = float(profile.loc[[18, 19, 20, 21, 22]].mean())
    spread = float(profile.max() - profile.min())
    wknd = float(clean_load[clean_load.index.day_of_week >= 5].mean())
    wkdy = float(clean_load[clean_load.index.day_of_week < 5].mean())
    wknd_ratio = wknd / max(wkdy, 1e-6)

    if spread < 0.28:
        return "industrial"
    if evening >= midday * 1.12 and evening >= morning * 1.10:
        return "residential"
    if midday >= evening * 1.06 and wknd_ratio <= 0.96:
        return "commercial"
    if morning >= midday * 1.05 and morning >= evening * 1.05:
        return "agricultural"
    return "mixed"


def clean_feeder(raw: pd.DataFrame, grid: pd.DatetimeIndex, mf: float) -> tuple[pd.DataFrame, dict, dict]:
    """Returns (cleaned frame indexed by interval start, quality report, electrical health stats)."""
    report = {"rawRows": int(len(raw))}
    raw = raw.copy()
    # Convert INTERVAL_END_TIME to interval start so 23:45-24:00 stays on its actual calendar day.
    raw["ts"] = pd.to_datetime(raw["INTERVAL_END_TIME"]) - STEP
    dedup = raw.drop_duplicates(subset="ts", keep="first")
    report["duplicates"] = int(len(raw) - len(dedup))

    f = dedup.set_index("ts").reindex(grid)
    load_mw = f["Int-kWh-I"] * mf * 4.0 / 1000.0
    v_sum = f["VR"].fillna(0) + f["VY"].fillna(0) + f["VB"].fillna(0)
    v_mean = (f["VR"] + f["VY"] + f["VB"]) / 3.0
    v_max = f[["VR", "VY", "VB"]].max(axis=1)
    v_min = f[["VR", "VY", "VB"]].min(axis=1)
    thd_i = (f["THD-IR"] + f["THD-IY"] + f["THD-IB"]) / 3.0
    pf = (f["Int-kWh-I"] / f["Int-kVAh-I"].replace(0, np.nan)).clip(0, 1.0)
    temp = f["TermTemp"].mask(f["TermTemp"] <= 0)

    missing_mask = load_mw.isna()
    report["missing"] = int(missing_mask.sum())

    # Distinguish two real zero modes: de-energized/outage vs energized zero-load.
    outage = load_mw.notna() & (load_mw == 0) & (v_sum < 100)
    noload = load_mw.notna() & (load_mw == 0) & (v_sum >= 100)
    report["outages"] = int(outage.sum())
    report["noLoad"] = int(noload.sum())

    # Stuck sensor: exact same positive value repeated for >= 2 hours (8 intervals).
    run_id = (load_mw != load_mw.shift()).cumsum()
    run_len = load_mw.groupby(run_id).transform("size")
    stuck = load_mw.notna() & (load_mw > 0) & (run_len >= 8) & (load_mw == load_mw.shift())
    report["stuck"] = int(stuck.sum())

    # Point anomalies: Hampel filter over surrounding 2 h + negative values + zero outages.
    work = load_mw.mask(stuck | outage)
    local = work.rolling(9, center=True, min_periods=4).median()
    resid = work - local
    mad = resid.abs().rolling(9, center=True, min_periods=4).median()
    scale = np.maximum(1.4826 * mad, 0.03 * local)
    spike = work.notna() & local.notna() & (local > 0.05) & (resid.abs() > 5.5 * scale) & (resid.abs() > 0.25 * local)
    spike |= work.notna() & (work < 0)
    report["anomalies"] = int(spike.sum())

    # Controlled repair: short gaps (<=1 h) interpolated; longer gaps use trailing 7-day same-slot median.
    repaired = work.mask(spike)
    to_fix = repaired.isna()
    interp = repaired.interpolate(limit=4, limit_area="inside")
    gap_id = (to_fix != to_fix.shift()).cumsum()
    gap_len = to_fix.groupby(gap_id).transform("size")
    repaired = repaired.where(~(to_fix & (gap_len <= 4)), interp)

    expected = work.mask(spike).groupby([grid.hour, grid.minute]).transform(
        lambda s: s.shift(1).rolling(7, min_periods=2).median()
    )
    repaired = repaired.fillna(expected)
    slot_fallback = repaired.groupby([grid.hour, grid.minute]).transform("median")
    repaired = repaired.fillna(slot_fallback).interpolate(limit_direction="both").clip(lower=0.0)
    report["repaired"] = int(to_fix.sum())
    report["cleanRows"] = int(len(grid))

    # Clean auxiliary telemetry (forward/backward filled smoothly for lagging features).
    tail_mask = grid >= (grid.max() - pd.Timedelta(days=30))
    v_unbal = ((v_max - v_min) / v_mean.replace(0, np.nan) * 100.0).where(v_mean > 1000)
    health = {
        "medianPf": round(float(pf[tail_mask].dropna().median()), 3) if pf[tail_mask].notna().any() else 0.98,
        "meanVoltageV": round(float(v_mean[tail_mask & (v_mean > 1000)].mean()), 0) if (v_mean[tail_mask] > 1000).any() else 0.0,
        "voltageUnbalancePct": round(float(v_unbal[tail_mask].dropna().median()), 2) if v_unbal[tail_mask].notna().any() else 0.0,
        "meanThdIPct": round(float(thd_i[tail_mask].dropna().mean()), 2) if thd_i[tail_mask].notna().any() else 0.0,
        "exportPct": round(float((f.loc[tail_mask, "Int-kWh-E"].fillna(0) > 0).mean() * 100), 2),
        "meanTermTempC": round(float(temp[tail_mask].dropna().mean()), 1) if temp[tail_mask].notna().any() else 0.0,
        "meanCsq": round(float(f.loc[tail_mask, "CSQ"].mask(f.loc[tail_mask, "CSQ"] <= 0).dropna().mean()), 1) if f.loc[tail_mask, "CSQ"].notna().any() else 0.0,
    }

    cleaned_df = pd.DataFrame(
        {
            "load_mw": repaired,
            "term_temp": temp.interpolate(limit=16, limit_direction="both").bfill().ffill(),
            "pf": pf.interpolate(limit=16, limit_direction="both").fillna(health["medianPf"]),
            "v_mean": v_mean.mask(v_mean < 1000).interpolate(limit=16, limit_direction="both").fillna(health["meanVoltageV"] or 6100.0),
            "thd_i": thd_i.interpolate(limit=16, limit_direction="both").fillna(health["meanThdIPct"]),
        },
        index=grid,
    )
    return cleaned_df, report, health


# --------------------------------------------------------------------------- #
# 4. Feature engineering (strictly >= 24 h old; zero leakage for Oct 2026)
# --------------------------------------------------------------------------- #
def build_features(
    cleaned: pd.DataFrame,
    full_idx: pd.DatetimeIndex,
    holidays: set[str],
    feeder_code: int,
    circle_code: int,
    division_code: int,
    mf: float,
) -> pd.DataFrame:
    df = pd.DataFrame(index=full_idx)
    y = cleaned["load_mw"].reindex(full_idx)
    temp = cleaned["term_temp"].reindex(full_idx)
    pf = cleaned["pf"].reindex(full_idx)
    v_mean = cleaned["v_mean"].reindex(full_idx)
    thd_i = cleaned["thd_i"].reindex(full_idx)

    df["load_mw"] = y
    df["feeder_code"] = feeder_code
    df["circle_code"] = circle_code
    df["division_code"] = division_code
    df["multiplying_factor"] = mf
    df["slot"] = full_idx.hour * 4 + full_idx.minute // 15
    df["hour"] = full_idx.hour
    df["dow"] = full_idx.day_of_week
    df["is_weekend"] = (full_idx.day_of_week >= 5).astype(int)
    df["is_holiday"] = np.isin(full_idx.strftime("%Y-%m-%d"), list(holidays)).astype(int)
    df["month"] = full_idx.month
    df["doy_sin"] = np.sin(2 * np.pi * full_idx.day_of_year / 365.25)
    df["doy_cos"] = np.cos(2 * np.pi * full_idx.day_of_year / 365.25)

    # Holidays are masked from the recent weekly pattern so a festival doesn't distort next week.
    y_normal = y.mask(df["is_holiday"] == 1)
    recent_7d = pd.concat([y_normal.shift(k * DAY) for k in range(1, 8)], axis=1)
    df["slot_mean_7d"] = recent_7d.mean(axis=1)
    df["slot_med_7d"] = recent_7d.median(axis=1)
    df["slot_std_7d"] = recent_7d.std(axis=1).fillna(0.0)
    # Recency-weighted 3-day same-slot average (all >= 24 h old).
    w_num = (
        0.55 * y_normal.shift(DAY).fillna(df["slot_mean_7d"])
        + 0.30 * y_normal.shift(2 * DAY).fillna(df["slot_mean_7d"])
        + 0.15 * y_normal.shift(3 * DAY).fillna(df["slot_mean_7d"])
    )
    df["slot_ewm_3d"] = w_num
    df["log_slot_mean_7d"] = np.log1p(df["slot_mean_7d"].clip(lower=0.0))

    y_lag = y_normal.fillna(df["slot_mean_7d"]).where(y.notna())
    df["lag_1d"] = y_lag.shift(DAY)
    df["lag_2d"] = y_lag.shift(2 * DAY)
    df["lag_3d"] = y_lag.shift(3 * DAY)
    df["lag_7d"] = y_lag.shift(7 * DAY)
    df["lag_14d"] = y_lag.shift(14 * DAY)

    prev_roll = y_lag.shift(DAY).rolling(DAY, min_periods=DAY // 2)
    df["prev_day_mean"] = prev_roll.mean()
    df["prev_day_max"] = prev_roll.max()
    df["prev_day_min"] = prev_roll.min()
    dow_4w = pd.concat([y_lag.shift(k * 7 * DAY) for k in range(1, 5)], axis=1)
    df["seasonal_avg_4w"] = dow_4w.mean(axis=1)
    df["seasonal_med_4w"] = dow_4w.median(axis=1)

    # Historical baseline (same weekday & 15-min slot over previous 4 weeks) = primary benchmark.
    df["baseline"] = pd.concat([y.shift(k * 7 * DAY) for k in range(1, 5)], axis=1).mean(axis=1)
    # Strict day-ahead persistence: 23:45 reading from the previous day carried across all 96 steps.
    midnight_prev = y.shift(1).where(df["slot"] == 0)
    df["persistence"] = midnight_prev.ffill()

    df["holiday_lag_1d"] = df["is_holiday"].shift(DAY).fillna(0).astype(int)
    df["holiday_lag_7d"] = df["is_holiday"].shift(7 * DAY).fillna(0).astype(int)

    denom = df["slot_mean_7d"].clip(lower=0.05)
    base_denom = df["seasonal_avg_4w"].clip(lower=0.05)
    df["same_slot_trend_7d"] = (df["slot_mean_7d"] / base_denom).clip(0.0, 5.0)
    df["lag_1d_rel"] = (df["lag_1d"] / denom).clip(0.0, 5.0)
    df["lag_2d_rel"] = (df["lag_2d"] / denom).clip(0.0, 5.0)
    df["lag_7d_rel"] = (df["lag_7d"] / denom).clip(0.0, 5.0)
    df["seasonal_rel"] = (df["seasonal_avg_4w"] / denom).clip(0.0, 5.0)
    df["seasonal_med_rel"] = (df["seasonal_med_4w"] / denom).clip(0.0, 5.0)
    df["prev_day_rel"] = (df["prev_day_mean"] / y_lag.shift(DAY).rolling(7 * DAY, min_periods=DAY).mean().clip(lower=0.05)).clip(0.0, 5.0)
    df["lag_1d_vs_base"] = (df["lag_1d"] / base_denom).clip(0.0, 5.0)
    df["lag_7d_vs_base"] = (df["lag_7d"] / base_denom).clip(0.0, 5.0)

    # Lagged smart-meter telemetry (all >= 24 h old, safe when test targets are withheld).
    df["temp_lag_1d"] = temp.shift(DAY)
    df["temp_mean_prev_day"] = temp.shift(DAY).rolling(DAY, min_periods=DAY // 2).mean()
    df["temp_max_prev_day"] = temp.shift(DAY).rolling(DAY, min_periods=DAY // 2).max()
    temp_7d = pd.concat([temp.shift(k * DAY) for k in range(1, 8)], axis=1).mean(axis=1)
    df["temp_anom_7d"] = df["temp_lag_1d"] - temp_7d
    df["pf_lag_1d"] = pf.shift(DAY)
    df["v_mean_lag_1d"] = v_mean.shift(DAY)
    df["thd_i_lag_1d"] = thd_i.shift(DAY)

    df["load_rel"] = (y / denom).clip(0.0, 5.0)
    # Also attach term_temp shifted 24h for dashboard context on forecast day
    df["display_temp_c"] = temp.where(temp.notna(), temp.shift(DAY))
    return df


def get_package_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "lightgbm": lgb.__version__,
        "pandas": pd.__version__,
        "duckdb": duckdb.__version__,
        "pyarrow": pa.__version__,
        "scikit_learn": sklearn.__version__,
        "numpy": np.__version__,
        "joblib": joblib.__version__,
    }


def validate_inputs(con: duckdb.DuckDBPyConnection, root: Path) -> tuple[str, str, str, str]:
    master_file = root / "reference" / "feeder_master.parquet"
    train_files = sorted((root / "train" / "feeder_load_survey").glob("*.parquet"))
    val_files = sorted((root / "val" / "feeder_load_survey").glob("*.parquet"))
    test_file = root / "test" / "feeder_load_survey" / "2026-10.parquet"

    missing_paths = []
    if not master_file.is_file():
        missing_paths.append(str(master_file))
    if not train_files:
        missing_paths.append(str(root / "train" / "feeder_load_survey" / "*.parquet"))
    if not val_files:
        missing_paths.append(str(root / "val" / "feeder_load_survey" / "*.parquet"))
    if not test_file.is_file():
        missing_paths.append(str(test_file))
    if missing_paths:
        raise FileNotFoundError(f"Missing required dataset files: {', '.join(missing_paths)}")

    master_p = master_file.as_posix()
    train_glob = (root / "train" / "feeder_load_survey" / "*.parquet").as_posix()
    val_glob = (root / "val" / "feeder_load_survey" / "*.parquet").as_posix()
    test_p = test_file.as_posix()

    master_cols = {c[0] for c in con.sql(f"DESCRIBE SELECT * FROM '{master_p}'").fetchall()}
    miss_m = sorted(set(REQUIRED_MASTER_COLS) - master_cols)
    if miss_m:
        raise ValueError(f"feeder_master.parquet missing required columns: {miss_m}")

    load_cols = {c[0] for c in con.sql(f"DESCRIBE SELECT * FROM '{train_files[0].as_posix()}'").fetchall()}
    miss_l = sorted(set(REQUIRED_LOAD_COLS) - load_cols)
    if miss_l:
        raise ValueError(f"feeder_load_survey missing required columns: {miss_l}")

    test_cols = {c[0] for c in con.sql(f"DESCRIBE SELECT * FROM '{test_p}'").fetchall()}
    miss_t = sorted({"METER_CODE", "INTERVAL_END_TIME"} - test_cols)
    if miss_t:
        raise ValueError(f"test 2026-10.parquet missing required columns: {miss_t}")

    return master_p, train_glob, val_glob, test_p


def atomic_write_json(path: Path, payload: dict, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            if compact:
                json.dump(payload, fh, separators=(",", ":"))
            else:
                json.dump(payload, fh, indent=2)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
        raise


def metrics(actual: np.ndarray, pred: np.ndarray) -> dict:
    actual = np.asarray(actual, dtype=float)
    pred = np.asarray(pred, dtype=float)
    mask = np.isfinite(actual) & np.isfinite(pred)
    if not mask.any():
        return {"mae": 0.0, "rmse": 0.0, "mape": 0.0, "wape": 0.0, "biasMw": 0.0}
    actual = actual[mask]
    pred = pred[mask]
    err = pred - actual  # positive = over-forecast, negative = under-forecast
    abs_err = np.abs(err)
    # Guard tiny near-zero intervals so MAPE reflects operational demand accuracy cleanly.
    valid = actual > 0.05
    mape = float(np.mean(abs_err[valid] / actual[valid]) * 100) if valid.any() else 0.0
    denom = float(np.sum(np.abs(actual)))
    wape = float(np.sum(abs_err) / denom * 100) if denom > 1e-6 else 0.0
    return {
        "mae": float(np.mean(abs_err)),
        "rmse": float(np.sqrt(np.mean(err**2))),
        "mape": mape,
        "wape": wape,
        "biasMw": float(np.mean(err)),
    }


def peak_mae(frame: pd.DataFrame, pred_col: str) -> float:
    days = frame["timestamp"].dt.normalize()
    g = frame.groupby(["feeder_id", days], sort=False)
    actual_peak = g["load_mw"].max()
    pred_peak = g[pred_col].max()
    valid = actual_peak.notna() & pred_peak.notna()
    if not valid.any():
        return 0.0
    return float(np.mean(np.abs(pred_peak[valid] - actual_peak[valid])))


def horizon_metrics(test_df: pd.DataFrame) -> list[dict]:
    buckets = [
        ("15m – 1h (steps 1–4)", 0, 3),
        ("1h – 6h (steps 5–24)", 4, 23),
        ("6h – 12h (steps 25–48)", 24, 47),
        ("12h – 24h (steps 49–96)", 48, 95),
    ]
    rows = []
    for label, lo, hi in buckets:
        sub = test_df[(test_df["slot"] >= lo) & (test_df["slot"] <= hi)]
        if sub.empty:
            continue
        m = metrics(sub["load_mw"].to_numpy(), sub["pred"].to_numpy())
        b = metrics(sub["load_mw"].to_numpy(), sub["base"].to_numpy())
        rows.append({
            "window": label,
            "steps": f"{lo + 1}-{hi + 1}",
            "mae": round(m["mae"], 3),
            "rmse": round(m["rmse"], 3),
            "wape": round(m["wape"], 2),
            "biasMw": round(m["biasMw"], 3),
            "baselineMae": round(b["mae"], 3),
            "maeImprovementPct": round((1 - m["mae"] / max(b["mae"], 1e-6)) * 100, 1),
            "intervalCoveragePct": round(float(sub["covered"].mean()) * 100, 1),
            "intervalHalfWidthMw": round(float(sub["hw"].mean()), 2),
        })
    return rows


def predict_mw(model: lgb.LGBMRegressor, frame: pd.DataFrame) -> np.ndarray:
    rel = np.clip(model.predict(frame[FEATURES]), 0.0, 5.0)
    return np.maximum(rel * frame["slot_mean_7d"].clip(lower=0.05).to_numpy(), 0.0)


def r(values, digits: int = 3) -> list[float]:
    return [round(float(v), digits) for v in values]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="ml/.work/dataset/statement_1")
    parser.add_argument("--out", default="src/data/gridpulse.json")
    parser.add_argument("--artifact-dir", default="ml/artifacts")
    parser.add_argument("--report-dir", default="reports/tpcodl-final")
    parser.add_argument("--model-out", default="")
    parser.add_argument("--now", default="2026-09-01", help="Forecast start date (IST, midnight)")
    parser.add_argument("--per-circle", type=int, default=5, help="Representative feeders per circle")
    parser.add_argument("--data-mode", choices=["replay", "live", "simulated"], default="replay")
    args = parser.parse_args()

    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    pkg_versions = get_package_versions()
    root = Path(args.root)
    artifact_dir = Path(args.artifact_dir)
    report_dir = Path(args.report_dir)

    now = pd.Timestamp(args.now)  # e.g. 2026-09-01 00:00 (interval start of first forecast step)
    start = pd.Timestamp("2025-10-01 00:00")
    last_obs = now - STEP
    grid = pd.date_range(start, last_obs, freq=STEP)
    full_idx = pd.date_range(start, now + STEP * (HORIZON - 1), freq=STEP)
    holidays = {h["date"] for h in ODISHA_HOLIDAYS}

    con = duckdb.connect()
    print("0/6 Validating dataset paths & schemas...")
    master_p, train_glob, val_glob, test_p = validate_inputs(con, root)

    print("1/6 Profiling full TPCODL fleet (41.25M rows)...")
    fleet = profile_fleet(con, master_p, train_glob, val_glob, test_p)
    print(f"    Master: {fleet['masterFeeders']} feeders | Active: {fleet['activeMeters']} | Circles: {fleet['circlesCount']} | Rows: {fleet['observedRows']:,}")

    print(f"2/6 Selecting {args.per_circle} representative high-coverage feeders per circle...")
    cohort = select_cohort(con, master_p, train_glob, val_glob, now, args.per_circle)
    meters = cohort["METER_CODE"].tolist()
    meter_sql = ", ".join(f"'{m}'" for m in meters)
    print(f"    Selected {len(cohort)} feeders across {cohort['circle'].nunique()} circles, {cohort['division'].nunique()} divisions, {cohort['substation'].nunique()} substations.")

    print("3/6 Extracting, cleaning & engineering features...")
    obs_df = con.sql(f"""
        SELECT METER_CODE, INTERVAL_END_TIME, "Int-kWh-I", "Int-kWh-E", "Int-kVAh-I",
               VR, VY, VB, "THD-IR", "THD-IY", "THD-IB", TermTemp, CSQ
        FROM read_parquet(['{train_glob}', '{val_glob}'])
        WHERE METER_CODE IN ({meter_sql})
          AND INTERVAL_END_TIME > TIMESTAMP '2025-10-01 00:00:00'
          AND INTERVAL_END_TIME <= TIMESTAMP '{now.strftime("%Y-%m-%d %H:%M:%S")}'
        ORDER BY METER_CODE, INTERVAL_END_TIME
    """).df()

    circle_codes = {c: i for i, c in enumerate(sorted(cohort["circle"].unique()))}
    div_codes = {d: i for i, d in enumerate(sorted(cohort["division"].unique()))}

    frames, quality, health_map, archetypes, capacities, annual_peaks = [], {}, {}, {}, {}, {}
    for code, row in enumerate(cohort.itertuples()):
        fid = str(row.feeder_mask_id)
        mcode = str(row.METER_CODE)
        mf = float(row.multiplying_factor)
        raw = obs_df[obs_df["METER_CODE"] == mcode]
        cleaned, report, health = clean_feeder(raw, grid, mf)
        quality[fid] = report
        health_map[fid] = health
        archetypes[fid] = infer_archetype(cleaned["load_mw"])
        # Keep annual P99.5 peak as physical context; derive operational limit from recent 28 days
        # (matching the prototype's convention so monsoon peak-stress windows surface naturally).
        annual_peaks[fid] = round(float(cleaned["load_mw"].quantile(0.995)), 2)
        tail_28d = cleaned["load_mw"][cleaned.index >= (now - pd.Timedelta(days=28))]
        op_p995 = float(tail_28d.quantile(0.995))
        capacities[fid] = round(math.ceil(op_p995 * 1.04 * 10) / 10, 1)

        feat = build_features(
            cleaned, full_idx, holidays, code,
            circle_codes[row.circle], div_codes[row.division], mf,
        )
        feat["feeder_id"] = fid
        frames.append(feat)
    data = pd.concat(frames).rename_axis("timestamp").reset_index()

    # Chronological split: Train (Oct-May), Tune (Jun), Calibrate (Jul), Test (Aug = clean val month).
    hist = data[
        (data["timestamp"] < now)
        & data["baseline"].notna()
        & data["lag_14d"].notna()
        & data["slot_mean_7d"].notna()
    ].copy()
    d_tune = pd.Timestamp("2026-06-01")
    d_cal = pd.Timestamp("2026-07-01")
    d_test = pd.Timestamp("2026-08-01")
    train = hist[hist["timestamp"] < d_tune]
    tune = hist[(hist["timestamp"] >= d_tune) & (hist["timestamp"] < d_cal)]
    cal = hist[(hist["timestamp"] >= d_cal) & (hist["timestamp"] < d_test)]
    test = hist[hist["timestamp"] >= d_test]
    print(f"    Split rows — train: {len(train):,} | tune: {len(tune):,} | cal: {len(cal):,} | test: {len(test):,}")

    print("4/6 Training LightGBM (chronological tuning + early stopping)...")
    cat_cols = ["feeder_code", "circle_code", "division_code"]
    grid_search = [
        {"num_leaves": 31, "learning_rate": 0.05, "min_child_samples": 100},
        {"num_leaves": 63, "learning_rate": 0.04, "min_child_samples": 120},
        {"num_leaves": 47, "learning_rate": 0.05, "min_child_samples": 80},
    ]
    best = None
    for params in grid_search:
        model = lgb.LGBMRegressor(
            objective="l1",
            n_estimators=2500,
            subsample=0.8,
            subsample_freq=1,
            colsample_bytree=0.8,
            reg_lambda=2.0,
            random_state=7,
            n_jobs=-1,
            verbose=-1,
            **params,
        )
        fit_kwargs = {
            "eval_metric": "l1",
            "categorical_feature": cat_cols,
            "callbacks": [lgb.early_stopping(80, verbose=False)],
        }
        import inspect

        if "eval_X" in inspect.signature(model.fit).parameters:
            fit_kwargs["eval_X"] = tune[FEATURES]
            fit_kwargs["eval_y"] = tune[TARGET]
        else:
            fit_kwargs["eval_set"] = [(tune[FEATURES], tune[TARGET])]
        model.fit(train[FEATURES], train[TARGET], **fit_kwargs)
        score = float(np.mean(np.abs(tune["load_mw"] - predict_mw(model, tune))))
        print(f"    params={params} trees={model.best_iteration_} tune MAE={score:.4f} MW")
        if best is None or score < best[0]:
            best = (score, params, model)
    assert best is not None
    _, best_params, model = best

    print("5/6 Calibrating split-conformal 90% intervals & evaluating on Aug 2026...")
    cal = cal.assign(pred=predict_mw(model, cal))

    def conformal_q(scores: np.ndarray) -> float:
        scores = np.sort(scores)
        k = min(int(np.ceil((len(scores) + 1) * COVERAGE_TARGET)) - 1, len(scores) - 1)
        return float(scores[k])

    half_width, half_width_holiday = {}, {}
    for fid, g in cal.groupby("feeder_id"):
        err = np.abs(g["load_mw"] - g["pred"]).to_numpy()
        hol = (g["is_holiday"] == 1).to_numpy()
        half_width[fid] = conformal_q(err[~hol]) if (~hol).sum() >= DAY else conformal_q(err)
        half_width_holiday[fid] = conformal_q(err[hol]) if hol.sum() >= DAY else conformal_q(err)

    def widths(frame: pd.DataFrame) -> np.ndarray:
        normal = frame["feeder_id"].map(half_width).to_numpy()
        holiday = frame["feeder_id"].map(half_width_holiday).to_numpy()
        return np.where(frame["is_holiday"].to_numpy() == 1, holiday, normal)

    test = test.assign(pred=predict_mw(model, test), base=test["baseline"])
    test["hw"] = widths(test)
    test["covered"] = (test["load_mw"] - test["pred"]).abs() <= test["hw"]

    def summarise(g: pd.DataFrame) -> dict:
        m = metrics(g["load_mw"].to_numpy(), g["pred"].to_numpy())
        b = metrics(g["load_mw"].to_numpy(), g["base"].to_numpy())
        return {
            "model": {k: round(v, 3) for k, v in m.items()},
            "baseline": {k: round(v, 3) for k, v in b.items()},
            "maeImprovementPct": round((1 - m["mae"] / max(b["mae"], 1e-6)) * 100, 1),
            "rmseImprovementPct": round((1 - m["rmse"] / max(b["rmse"], 1e-6)) * 100, 1),
            "intervalCoveragePct": round(float(g["covered"].mean()) * 100, 1),
            "intervalHalfWidthMw": round(float(g["hw"].mean()), 2),
            "peakMaeMw": round(peak_mae(g, "pred"), 3),
            "baselinePeakMaeMw": round(peak_mae(g, "base"), 3),
        }

    overall = summarise(test)
    baseline_defs = [
        ("lightgbm", "LightGBM (direct 24h)", "pred"),
        ("historical_4w", "4-week same-weekday avg", "base"),
        ("seasonal_naive_7d", "Previous-week naive (lag 7d)", "lag_7d"),
        ("seasonal_naive_1d", "Previous-day naive (lag 1d)", "lag_1d"),
        ("persistence", "Midnight persistence (prev. 23:45)", "persistence"),
    ]
    baselines = []
    lgbm_mae = max(overall["model"]["mae"], 1e-6)
    for key, label, col in baseline_defs:
        bm = metrics(test["load_mw"].to_numpy(), test[col].to_numpy())
        baselines.append({
            "key": key,
            "label": label,
            "mae": round(bm["mae"], 3),
            "rmse": round(bm["rmse"], 3),
            "mape": round(bm["mape"], 2),
            "wape": round(bm["wape"], 2),
            "biasMw": round(bm["biasMw"], 3),
            "peakMaeMw": round(peak_mae(test, col), 3),
            "maeVsLightgbmPct": round((bm["mae"] / lgbm_mae - 1) * 100, 1) if key != "lightgbm" else 0.0,
        })
    per_horizon = horizon_metrics(test)

    importance = model.booster_.feature_importance(importance_type="gain")
    importance = importance / importance.sum() * 100
    feature_importance = sorted(
        ({"feature": FEATURE_LABELS[f], "gainPct": round(float(v), 1)} for f, v in zip(FEATURES, importance)),
        key=lambda d: -d["gainPct"],
    )

    print("6/6 Saving versioned artifact bundle & compact dashboard JSON...")
    future = data[data["timestamp"] >= now].copy()
    future["pred"] = predict_mw(model, future)

    export_feeders = []
    for row in cohort.itertuples():
        fid = str(row.feeder_mask_id)
        h = data[(data["feeder_id"] == fid) & (data["timestamp"] < now)].tail(HISTORY_STEPS)
        f = future[future["feeder_id"] == fid]
        t = test[test["feeder_id"] == fid]
        bt = t.tail(BACKTEST_STEPS)
        hw = widths(f)
        export_feeders.append({
            "id": fid,
            "meterCode": str(row.METER_CODE),
            "name": str(row.substation).title().replace("Odssp", "ODSSP").replace("Pss", "PSS").replace("Ntpc", "NTPC").replace("Nalco", "NALCO"),
            "district": str(row.circle),
            "division": str(row.division),
            "substation": str(row.substation),
            "multiplyingFactor": int(row.multiplying_factor),
            "type": archetypes[fid],
            "capacityMw": capacities[fid],
            "annualPeakMw": annual_peaks[fid],
            "capacityEstimated": True,
            "health": health_map[fid],
            "history": {
                "start": h["timestamp"].iloc[0].isoformat(),
                "loadMw": r(h["load_mw"], 3),
                "tempC": r(h["display_temp_c"], 1),
                "rainMm": [0.0] * len(h),
            },
            "forecast": {
                "start": f["timestamp"].iloc[0].isoformat(),
                "meanMw": r(f["pred"], 3),
                "lowerMw": r(np.maximum(f["pred"] - hw, 0.0), 3),
                "upperMw": r(f["pred"] + hw, 3),
                "tempC": r(f["display_temp_c"], 1),
                "rainMm": [0.0] * len(f),
            },
            "backtest": {
                "start": bt["timestamp"].iloc[0].isoformat(),
                "actualMw": r(bt["load_mw"], 3),
                "modelMw": r(bt["pred"], 3),
                "baselineMw": r(bt["base"], 3),
            },
            "metrics": summarise(t),
            "quality": quality[fid],
        })

    q_keys = ["rawRows", "duplicates", "missing", "outages", "noLoad", "stuck", "anomalies", "repaired", "cleanRows"]
    totals = {k: int(sum(q[k] for q in quality.values())) for k in q_keys}
    splits_meta = {
        "train": {"from": train["timestamp"].min().isoformat(), "to": train["timestamp"].max().isoformat(), "rows": int(len(train))},
        "tune": {"from": tune["timestamp"].min().isoformat(), "to": tune["timestamp"].max().isoformat(), "rows": int(len(tune))},
        "calibration": {"from": cal["timestamp"].min().isoformat(), "to": cal["timestamp"].max().isoformat(), "rows": int(len(cal))},
        "test": {"from": test["timestamp"].min().isoformat(), "to": test["timestamp"].max().isoformat(), "rows": int(len(test))},
    }

    # Build versioned inference bundle so ml/predict.py never needs to retrain.
    cohort_bundle = []
    for code, row in enumerate(cohort.itertuples()):
        fid = str(row.feeder_mask_id)
        cohort_bundle.append({
            "feederId": fid,
            "meterCode": str(row.METER_CODE),
            "feederCode": code,
            "name": str(row.substation).title().replace("Odssp", "ODSSP").replace("Pss", "PSS").replace("Ntpc", "NTPC").replace("Nalco", "NALCO"),
            "district": str(row.circle),
            "circleCode": int(circle_codes[row.circle]),
            "division": str(row.division),
            "divisionCode": int(div_codes[row.division]),
            "substation": str(row.substation),
            "multiplyingFactor": int(row.multiplying_factor),
            "type": archetypes[fid],
            "capacityMw": capacities[fid],
            "annualPeakMw": annual_peaks[fid],
        })

    bundle = {
        "modelVersion": MODEL_VERSION,
        "generatedAt": generated_at,
        "dataCutoff": last_obs.isoformat(),
        "dataStart": start.isoformat(),
        "timezone": TIMEZONE,
        "units": UNITS,
        "stepMinutes": 15,
        "horizonSteps": HORIZON,
        "scalingFormula": SCALING_FORMULA,
        "target": TARGET,
        "features": FEATURES,
        "catCols": cat_cols,
        "featureLabels": FEATURE_LABELS,
        "params": best_params,
        "bestIteration": int(model.best_iteration_),
        "randomSeed": 7,
        "splits": splits_meta,
        "packageVersions": pkg_versions,
        "circleCodes": circle_codes,
        "divCodes": div_codes,
        "cohort": cohort_bundle,
        "holidays": ODISHA_HOLIDAYS,
        "conformal": {
            "coverageTarget": COVERAGE_TARGET,
            "halfWidthNormal": half_width,
            "halfWidthHoliday": half_width_holiday,
        },
        "model": model,
    }
    model_bundle_path = Path(args.model_out) if args.model_out else (artifact_dir / f"gridpulse-{MODEL_VERSION}.joblib")
    model_bundle_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, model_bundle_path)

    run_config = {
        "modelVersion": MODEL_VERSION,
        "generatedAt": generated_at,
        "datasetName": "TPCODL 11 kV Feeder Load Survey (Statement 1)",
        "dataMode": args.data_mode,
        "evaluationLabel": "validation_backtest_aug_2026_not_official_test",
        "splitProtocol": OFFICIAL_SPLIT_PROTOCOL,
        "dataStart": start.isoformat(),
        "dataAsOf": last_obs.isoformat(),
        "forecastStart": now.isoformat(),
        "timezone": TIMEZONE,
        "units": UNITS,
        "stepMinutes": 15,
        "horizonSteps": HORIZON,
        "scalingFormula": SCALING_FORMULA,
        "target": TARGET,
        "featureCount": len(FEATURES),
        "features": FEATURES,
        "catCols": cat_cols,
        "params": best_params,
        "bestIteration": int(model.best_iteration_),
        "randomSeed": 7,
        "splits": splits_meta,
        "selectedFeeders": [c["feederId"] for c in cohort_bundle],
        "artifactPath": model_bundle_path.as_posix(),
        "packageVersions": pkg_versions,
    }
    dq_report = {
        "generatedAt": generated_at,
        "dataStart": start.isoformat(),
        "dataAsOf": last_obs.isoformat(),
        "timezone": TIMEZONE,
        "scalingFormula": SCALING_FORMULA,
        "splitProtocol": OFFICIAL_SPLIT_PROTOCOL,
        "cleaningNotes": {
            "duplicates": "Drop duplicate (METER_CODE, INTERVAL_END_TIME) keeping first",
            "outages": "Int-kWh-I == 0 and (VR + VY + VB) < 100 V",
            "noLoad": "Int-kWh-I == 0 and (VR + VY + VB) >= 100 V (preserved, not treated as outage)",
            "stuckSensor": "Same positive load value repeated >= 2 h (8 intervals)",
            "spikes": "Hampel filter (9-step centered median/MAD window, historical grid only, never touches forecast horizon) + negative kWh",
            "repair": "Gaps <= 1 h linearly interpolated; longer gaps filled with trailing 7-day same-slot median",
        },
        "fleet": fleet,
        "cohortTotals": totals,
        "perFeeder": quality,
    }
    eval_report = {
        "modelVersion": MODEL_VERSION,
        "generatedAt": generated_at,
        "evaluationLabel": "validation_backtest_aug_2026_not_official_test",
        "splitProtocol": OFFICIAL_SPLIT_PROTOCOL,
        "validationWindow": splits_meta["test"],
        "overall": overall,
        "baselines": baselines,
        "horizonMetrics": per_horizon,
        "perFeeder": [
            {
                "id": fd["id"],
                "district": fd["district"],
                "division": fd["division"],
                "type": fd["type"],
                "capacityMw": fd["capacityMw"],
                **fd["metrics"],
            }
            for fd in export_feeders
        ],
        "featureImportance": feature_importance,
    }
    for d in (artifact_dir, report_dir):
        atomic_write_json(d / "run_config.json", run_config)
        atomic_write_json(d / "data_quality_report.json", dq_report)
        atomic_write_json(d / "eval_report.json", eval_report)

    export = {
        "meta": {
            "source": "real",
            "dataMode": args.data_mode,
            "modelVersion": MODEL_VERSION,
            "evaluationLabel": "August 2026 validation / backtest (October 2026 official test targets withheld)",
            "officialTestStatus": "withheld_targets_oct_2026",
            "generatedAt": generated_at,
            "dataAsOf": last_obs.isoformat(),
            "timezone": TIMEZONE,
            "units": UNITS,
            "datasetName": "TPCODL 11 kV Feeder Load Survey (Statement 1)",
            "now": now.isoformat(),
            "intervalMinutes": 15,
            "horizonSteps": HORIZON,
            "dataStart": start.isoformat(),
            "dataEnd": last_obs.isoformat(),
            "coverageTargetPct": COVERAGE_TARGET * 100,
            "hasWeather": False,
            "model": "LightGBM (L1 objective, direct day-ahead, zero-leakage lags)",
            "trees": int(model.best_iteration_),
            "params": best_params,
            "featureCount": len(FEATURES),
            "cohortSize": len(export_feeders),
            "splits": splits_meta,
            "holidays": ODISHA_HOLIDAYS,
            "packageVersions": pkg_versions,
        },
        "fleet": fleet,
        "overall": {
            **overall,
            "baselines": baselines,
            "horizonMetrics": per_horizon,
            "featureImportance": feature_importance,
            "quality": totals,
            "anomalyDetection": None,
        },
        "feeders": export_feeders,
    }

    out = Path(args.out)
    atomic_write_json(out, export, compact=True)

    print(f"\n=== REAL TPCODL EVALUATION (Aug 2026, {len(export_feeders)} feeders) ===")
    print(f"model version: {MODEL_VERSION} | best params: {best_params}, trees: {model.best_iteration_}")
    print(f"TEST  LightGBM MAE {overall['model']['mae']:.3f} MW | baseline MAE {overall['baseline']['mae']:.3f} MW | improvement {overall['maeImprovementPct']}%")
    print(f"      RMSE {overall['model']['rmse']:.3f} vs {overall['baseline']['rmse']:.3f} | MAPE {overall['model']['mape']:.2f}% vs {overall['baseline']['mape']:.2f}% | WAPE {overall['model']['wape']:.2f}% | Bias {overall['model']['biasMw']:+.3f} MW | Peak MAE {overall['peakMaeMw']:.3f} MW")
    print(f"      90% conformal interval coverage on Aug 2026: {overall['intervalCoveragePct']}% (mean half-width +/-{overall['intervalHalfWidthMw']:.2f} MW)")
    print("Baselines:")
    for b in baselines:
        print(f"  {b['label']:<36} MAE {b['mae']:.3f} MW | RMSE {b['rmse']:.3f} | WAPE {b['wape']:5.2f}% | PeakMAE {b['peakMaeMw']:.3f} | Bias {b['biasMw']:+.3f}")
    print("By horizon:")
    for h in per_horizon:
        print(f"  {h['window']:<24} MAE {h['mae']:.3f} (base {h['baselineMae']:.3f}, {h['maeImprovementPct']:+5.1f}%) | Cov {h['intervalCoveragePct']:4.1f}% | +/-{h['intervalHalfWidthMw']:.2f} MW")
    print(f"cohort quality: {totals}")
    for fd in export_feeders:
        peak = max(fd["forecast"]["meanMw"])
        print(f"  {fd['id']} {fd['district']:<9} {fd['division']:<7} cap {fd['capacityMw']:>4.1f} peak {peak:>4.2f} ({peak/fd['capacityMw']*100:5.1f}%) MAE {fd['metrics']['model']['mae']:.3f} vs {fd['metrics']['baseline']['mae']:.3f} ({fd['metrics']['maeImprovementPct']:+5.1f}%) cov {fd['metrics']['intervalCoveragePct']:4.1f}% [{fd['type']}]")
    print(f"saved bundle: {model_bundle_path} ({model_bundle_path.stat().st_size / 1024:.0f} KB)")
    print(f"wrote {out} ({out.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
