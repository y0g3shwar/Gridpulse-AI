"""
GridPulse AI — reusable 96-step day-ahead prediction service (CLI).

Loads the versioned LightGBM model bundle saved by ml/pipeline.py ONCE,
validates incoming meter readings, rebuilds the exact same 45 leakage-safe
features using shared functions from ml/pipeline.py, generates 96 quarter-hour
forecasts with split-conformal 90% intervals, evaluates overload alert windows,
and writes the output JSON atomically so the dashboard never reads partial data.

Usage (historical replay against the TPCODL Parquet dataset):
    .venv/Scripts/python.exe ml/predict.py ^
        --bundle ml/artifacts/gridpulse_lgbm_v1.joblib ^
        --root ml/.work/dataset/statement_1 ^
        --now 2026-09-01 ^
        --out ml/artifacts/latest_forecast.json

Usage (with a custom Parquet/CSV readings batch):
    .venv/Scripts/python.exe ml/predict.py ^
        --bundle ml/artifacts/gridpulse_lgbm_v1.joblib ^
        --readings path/to/latest_readings.parquet ^
        --now 2026-09-01T00:00 ^
        --out ml/artifacts/latest_forecast.json
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd

# Ensure sibling imports work whether invoked from project root or ml/.
_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from pipeline import (
    REQUIRED_LOAD_COLS,
    STEP,
    atomic_write_json,
    build_features,
    clean_feeder,
    predict_mw,
    r,
)


def evaluate_alerts(
    feeder_id: str,
    feeder_name: str,
    district: str,
    capacity_mw: float,
    start_ts: pd.Timestamp,
    step_minutes: int,
    mean_mw: np.ndarray,
    upper_mw: np.ndarray,
    threshold_pct: float = 85.0,
) -> list[dict]:
    """Mirrors src/lib/alerts.ts rules for forecast overload risk windows."""
    rank = {"watch": 1, "warning": 2, "critical": 3}
    limit = capacity_mw * threshold_pct / 100.0
    step = pd.Timedelta(minutes=step_minutes)
    alerts: list[dict] = []
    open_alert: dict | None = None

    for i, (mean, upper) in enumerate(zip(mean_mw, upper_mw)):
        if mean >= capacity_mw:
            level = "critical"
        elif mean >= limit:
            level = "warning"
        elif upper >= limit:
            level = "watch"
        else:
            open_alert = None
            continue

        t = start_ts + i * step
        if open_alert is None:
            open_alert = {
                "id": f"{feeder_id}-{t.isoformat()}",
                "feederId": feeder_id,
                "feederName": feeder_name,
                "district": district,
                "type": "forecast_overload_risk",
                "level": level,
                "start": t.isoformat(),
                "end": (t + step).isoformat(),
                "peakMw": round(float(mean), 3),
                "peakTime": t.isoformat(),
                "peakPct": round(float(mean / max(capacity_mw, 1e-6) * 100.0), 1),
                "capacityMw": round(float(capacity_mw), 2),
                "thresholdMw": round(float(limit), 2),
                "thresholdPct": round(float(threshold_pct), 1),
                "reason": (
                    f"Forecast reaches rated operational limit ({capacity_mw:.2f} MW)"
                    if level == "critical"
                    else f"Forecast reaches {threshold_pct:.0f}% threshold ({limit:.2f} MW)"
                    if level == "warning"
                    else f"90% upper bound reaches {threshold_pct:.0f}% threshold ({limit:.2f} MW)"
                ),
            }
            alerts.append(open_alert)
        else:
            open_alert["end"] = (t + step).isoformat()
            if rank[level] > rank[open_alert["level"]]:
                open_alert["level"] = level
            if mean > open_alert["peakMw"]:
                open_alert["peakMw"] = round(float(mean), 3)
                open_alert["peakTime"] = t.isoformat()
                open_alert["peakPct"] = round(float(mean / max(capacity_mw, 1e-6) * 100.0), 1)
    return alerts


def load_readings(
    root: Path | None,
    readings_path: Path | None,
    meters: list[str],
    history_start: pd.Timestamp,
    now_ts: pd.Timestamp,
) -> pd.DataFrame:
    if readings_path is not None:
        if not readings_path.is_file():
            raise FileNotFoundError(f"Readings file not found: {readings_path}")
        if readings_path.suffix.lower() == ".csv":
            df = pd.read_csv(readings_path)
        else:
            con = duckdb.connect()
            df = con.sql(f"SELECT * FROM '{readings_path.as_posix()}'").df()
    else:
        if root is None:
            raise ValueError("Provide either --root or --readings.")
        train_files = sorted((root / "train" / "feeder_load_survey").glob("*.parquet"))
        val_files = sorted((root / "val" / "feeder_load_survey").glob("*.parquet"))
        if not train_files and not val_files:
            raise FileNotFoundError(f"No feeder_load_survey Parquet files found under {root}")
        globs = []
        if train_files:
            globs.append(f"'{(root / 'train' / 'feeder_load_survey' / '*.parquet').as_posix()}'")
        if val_files:
            globs.append(f"'{(root / 'val' / 'feeder_load_survey' / '*.parquet').as_posix()}'")
        con = duckdb.connect()
        meter_sql = ", ".join(f"'{m}'" for m in meters)
        df = con.sql(f"""
            SELECT METER_CODE, INTERVAL_END_TIME, "Int-kWh-I", "Int-kWh-E", "Int-kVAh-I",
                   VR, VY, VB, "THD-IR", "THD-IY", "THD-IB", TermTemp, CSQ
            FROM read_parquet([{', '.join(globs)}])
            WHERE METER_CODE IN ({meter_sql})
              AND INTERVAL_END_TIME > TIMESTAMP '{history_start.strftime("%Y-%m-%d %H:%M:%S")}'
              AND INTERVAL_END_TIME <= TIMESTAMP '{now_ts.strftime("%Y-%m-%d %H:%M:%S")}'
            ORDER BY METER_CODE, INTERVAL_END_TIME
        """).df()

    missing_cols = sorted(set(REQUIRED_LOAD_COLS) - set(df.columns))
    if missing_cols:
        raise ValueError(f"Incoming readings missing required columns: {missing_cols}")

    df["INTERVAL_END_TIME"] = pd.to_datetime(df["INTERVAL_END_TIME"])
    # Guard against accidental future readings beyond forecast origin now_ts.
    df = df[df["INTERVAL_END_TIME"] <= now_ts].copy()
    return df


def run_prediction(
    bundle: dict,
    readings: pd.DataFrame,
    now_ts: pd.Timestamp,
    data_mode: str = "replay",
    max_stale_hours: float = 2.0,
    threshold_pct: float = 85.0,
    history_days: int = 40,
) -> dict:
    """Runs 96-step inference from a loaded bundle without retraining."""
    t0 = time.perf_counter()
    model = bundle["model"]
    features: list[str] = bundle["features"]
    horizon: int = int(bundle["horizonSteps"])
    holidays = {h["date"] for h in bundle["holidays"]}
    hw_normal: dict[str, float] = bundle["conformal"]["halfWidthNormal"]
    hw_holiday: dict[str, float] = bundle["conformal"]["halfWidthHoliday"]
    cohort: list[dict] = bundle["cohort"]

    last_obs = now_ts - STEP
    history_start = now_ts - pd.Timedelta(days=history_days)
    grid = pd.date_range(history_start, last_obs, freq=STEP)
    full_idx = pd.date_range(history_start, now_ts + STEP * (horizon - 1), freq=STEP)

    # Track data freshness across all incoming readings.
    latest_ts = readings["INTERVAL_END_TIME"].max() if not readings.empty else pd.NaT
    stale_hours = (
        float((now_ts - latest_ts).total_seconds() / 3600.0)
        if pd.notna(latest_ts)
        else float("inf")
    )
    is_stale = stale_hours > max_stale_hours
    effective_mode = "stale" if is_stale else data_mode

    feeder_outputs: list[dict] = []
    all_alerts: list[dict] = []
    failed_feeders: list[dict] = []

    for meta in cohort:
        fid = meta["feederId"]
        mcode = meta["meterCode"]
        try:
            raw = readings[readings["METER_CODE"] == mcode]
            if raw.empty:
                raise ValueError(f"No readings found for meter {mcode}")
            if (raw["Int-kWh-I"] < -1e6).any() or np.isinf(raw["Int-kWh-I"].to_numpy(dtype=float)).any():
                raise ValueError(f"Corrupt non-finite or extreme negative values in meter {mcode}")

            cleaned, quality, health = clean_feeder(raw, grid, float(meta["multiplyingFactor"]))
            feat = build_features(
                cleaned,
                full_idx,
                holidays,
                int(meta["feederCode"]),
                int(meta["circleCode"]),
                int(meta["divisionCode"]),
                float(meta["multiplyingFactor"]),
            )
            future = feat[feat.index >= now_ts].copy()
            if len(future) != horizon:
                raise ValueError(f"Expected {horizon} forecast steps, got {len(future)}")
            if list(future[features].columns) != features:
                raise ValueError("Feature order mismatch against model bundle")

            preds = predict_mw(model, future)
            if not np.all(np.isfinite(preds)):
                raise ValueError("Model returned non-finite predictions")

            is_hol = future["is_holiday"].to_numpy() == 1
            hw_norm = float(hw_normal.get(fid, 0.4))
            hw_hol = float(hw_holiday.get(fid, hw_norm))
            hw = np.where(is_hol, hw_hol, hw_norm)
            lower = np.maximum(preds - hw, 0.0)
            upper = preds + hw

            alerts = evaluate_alerts(
                feeder_id=fid,
                feeder_name=meta["name"],
                district=meta["district"],
                capacity_mw=float(meta["capacityMw"]),
                start_ts=now_ts,
                step_minutes=int(bundle["stepMinutes"]),
                mean_mw=preds,
                upper_mw=upper,
                threshold_pct=threshold_pct,
            )
            all_alerts.extend(alerts)

            feeder_latest = raw["INTERVAL_END_TIME"].max()
            feeder_outputs.append({
                "id": fid,
                "meterCode": mcode,
                "name": meta["name"],
                "district": meta["district"],
                "division": meta["division"],
                "substation": meta["substation"],
                "type": meta["type"],
                "capacityMw": meta["capacityMw"],
                "dataAsOf": (feeder_latest - STEP).isoformat(),
                "health": health,
                "quality": quality,
                "forecast": {
                    "start": now_ts.isoformat(),
                    "timestamps": [ts.isoformat() for ts in future.index],
                    "meanMw": r(preds, 3),
                    "lowerMw": r(lower, 3),
                    "upperMw": r(upper, 3),
                },
                "alerts": alerts,
            })
        except Exception as exc:
            failed_feeders.append({"feederId": fid, "meterCode": mcode, "error": str(exc)})

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    data_as_of = (latest_ts - STEP).isoformat() if pd.notna(latest_ts) else None

    return {
        "meta": {
            "modelVersion": bundle["modelVersion"],
            "dataMode": effective_mode,
            "requestedMode": data_mode,
            "isStale": is_stale,
            "staleHours": None if not np.isfinite(stale_hours) else round(stale_hours, 2),
            "staleWarning": (
                f"Latest meter reading is {stale_hours:.1f} h behind forecast origin {now_ts.isoformat()} IST."
                if is_stale and np.isfinite(stale_hours)
                else "No meter readings available for the forecast window."
                if is_stale
                else None
            ),
            "generatedAt": generated_at,
            "dataAsOf": data_as_of,
            "forecastStart": now_ts.isoformat(),
            "timezone": bundle["timezone"],
            "units": bundle["units"],
            "intervalMinutes": int(bundle["stepMinutes"]),
            "horizonSteps": horizon,
            "featureCount": len(features),
            "coverageTargetPct": float(bundle["conformal"]["coverageTarget"]) * 100.0,
            "feedersSucceeded": len(feeder_outputs),
            "feedersFailed": len(failed_feeders),
            "inferenceMs": elapsed_ms,
        },
        "failedFeeders": failed_feeders,
        "alerts": all_alerts,
        "feeders": feeder_outputs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 96-step day-ahead forecasts from a saved GridPulse bundle.")
    parser.add_argument("--bundle", default="ml/artifacts/gridpulse-tpcodl-final-v1.joblib")
    parser.add_argument("--root", default="", help="Path to statement_1 Parquet dataset root")
    parser.add_argument("--readings", default="", help="Optional Parquet/CSV file with recent readings")
    parser.add_argument("--now", default="2026-09-01T00:00", help="Forecast origin timestamp (IST)")
    parser.add_argument("--out", default="ml/artifacts/latest_forecast.json")
    parser.add_argument("--data-mode", choices=["replay", "live", "simulated"], default="replay")
    parser.add_argument("--max-stale-hours", type=float, default=2.0)
    parser.add_argument("--threshold-pct", type=float, default=85.0)
    parser.add_argument("--history-days", type=int, default=40)
    args = parser.parse_args()

    bundle_path = Path(args.bundle)
    if not bundle_path.is_file():
        raise FileNotFoundError(f"Model bundle not found: {bundle_path}. Run ml/pipeline.py first.")

    print(f"Loading model bundle: {bundle_path}")
    bundle = joblib.load(bundle_path)
    now_ts = pd.Timestamp(args.now)
    history_start = now_ts - pd.Timedelta(days=args.history_days)
    meters = [m["meterCode"] for m in bundle["cohort"]]

    root_path = Path(args.root) if args.root else None
    readings_path = Path(args.readings) if args.readings else None
    if root_path is None and readings_path is None:
        root_path = Path("ml/.work/dataset/statement_1")

    readings = load_readings(root_path, readings_path, meters, history_start, now_ts)
    result = run_prediction(
        bundle=bundle,
        readings=readings,
        now_ts=now_ts,
        data_mode=args.data_mode,
        max_stale_hours=args.max_stale_hours,
        threshold_pct=args.threshold_pct,
        history_days=args.history_days,
    )

    out_path = Path(args.out)
    atomic_write_json(out_path, result, compact=False)
    m = result["meta"]
    print(
        f"Forecast written atomically -> {out_path} | mode={m['dataMode']} | "
        f"dataAsOf={m['dataAsOf']} | succeeded={m['feedersSucceeded']} | "
        f"failed={m['feedersFailed']} | alerts={len(result['alerts'])} | "
        f"inference={m['inferenceMs']} ms"
    )
    if m["staleWarning"]:
        print(f"WARNING: {m['staleWarning']}")
    if result["failedFeeders"]:
        print(f"WARNING: failed feeders: {result['failedFeeders']}")


if __name__ == "__main__":
    main()
