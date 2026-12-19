"""
GridPulse AI — Multi-model benchmark on identical chronological TPCODL splits.

Compares candidate model architectures against classical baselines on the EXACT
same August 2026 validation window (October 2026 official test targets withheld):
  - LightGBM (frozen official candidate, L1 objective)
  - HistGradientBoostingRegressor (scikit-learn, absolute_error loss)
  - Ridge Regression (standardized linear baseline on relative load target)
  - 4-week same-weekday average
  - Previous-day naive (lag 1d)
  - Previous-week naive (lag 7d)
  - Midnight persistence (previous day 23:45)

Usage:
    .venv/Scripts/python.exe ml/benchmark.py --root ml/.work/dataset/statement_1 --out reports/benchmarks/tpcodl_model_benchmark.json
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
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from pipeline import (
    FEATURES,
    HORIZON,
    ODISHA_HOLIDAYS,
    STEP,
    TARGET,
    atomic_write_json,
    build_features,
    clean_feeder,
    get_package_versions,
    metrics,
    peak_mae,
    predict_mw,
    validate_inputs,
)


def to_mw(rel_pred: np.ndarray, frame: pd.DataFrame) -> np.ndarray:
    rel = np.clip(np.asarray(rel_pred, dtype=float), 0.0, 5.0)
    return np.maximum(rel * frame["slot_mean_7d"].clip(lower=0.05).to_numpy(), 0.0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="ml/.work/dataset/statement_1")
    parser.add_argument("--bundle", default="ml/artifacts/gridpulse-tpcodl-final-v1.joblib")
    parser.add_argument("--out", default="reports/benchmarks/tpcodl_model_benchmark.json")
    parser.add_argument("--now", default="2026-09-01")
    args = parser.parse_args()

    bundle_path = Path(args.bundle)
    if not bundle_path.is_file():
        raise FileNotFoundError(f"Bundle not found: {bundle_path}. Run ml/pipeline.py first.")
    bundle = joblib.load(bundle_path)
    cohort = bundle["cohort"]
    meters = [c["meterCode"] for c in cohort]

    root = Path(args.root)
    con = duckdb.connect()
    master_p, train_glob, val_glob, _ = validate_inputs(con, root)

    now = pd.Timestamp(args.now)
    start = pd.Timestamp("2025-10-01 00:00")
    last_obs = now - STEP
    grid = pd.date_range(start, last_obs, freq=STEP)
    full_idx = pd.date_range(start, now + STEP * (HORIZON - 1), freq=STEP)
    holidays = {h["date"] for h in ODISHA_HOLIDAYS}

    meter_sql = ", ".join(f"'{m}'" for m in meters)
    obs_df = con.sql(f"""
        SELECT METER_CODE, INTERVAL_END_TIME, "Int-kWh-I", "Int-kWh-E", "Int-kVAh-I",
               VR, VY, VB, "THD-IR", "THD-IY", "THD-IB", TermTemp, CSQ
        FROM read_parquet(['{train_glob}', '{val_glob}'])
        WHERE METER_CODE IN ({meter_sql})
          AND INTERVAL_END_TIME > TIMESTAMP '2025-10-01 00:00:00'
          AND INTERVAL_END_TIME <= TIMESTAMP '{now.strftime("%Y-%m-%d %H:%M:%S")}'
        ORDER BY METER_CODE, INTERVAL_END_TIME
    """).df()

    frames = []
    for meta in cohort:
        raw = obs_df[obs_df["METER_CODE"] == meta["meterCode"]]
        cleaned, _, _ = clean_feeder(raw, grid, float(meta["multiplyingFactor"]))
        feat = build_features(
            cleaned,
            full_idx,
            holidays,
            int(meta["feederCode"]),
            int(meta["circleCode"]),
            int(meta["divisionCode"]),
            float(meta["multiplyingFactor"]),
        )
        feat["feeder_id"] = meta["feederId"]
        frames.append(feat)

    data = pd.concat(frames).rename_axis("timestamp").reset_index()
    hist = data[
        (data["timestamp"] < now)
        & data["baseline"].notna()
        & data["lag_14d"].notna()
        & data["slot_mean_7d"].notna()
    ].copy()

    train = hist[hist["timestamp"] < pd.Timestamp("2026-06-01")]
    val = hist[(hist["timestamp"] >= pd.Timestamp("2026-08-01")) & (hist["timestamp"] < now)].copy()

    results = []

    # 1. Frozen LightGBM bundle
    t0 = time.perf_counter()
    val["pred_lgbm"] = predict_mw(bundle["model"], val)
    lgbm_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    m_lgbm = metrics(val["load_mw"].to_numpy(), val["pred_lgbm"].to_numpy())
    results.append({
        "model": "LightGBM (tpcodl-final-v1)",
        "family": "gbdt",
        "fitSeconds": 0.0,
        "inferMs": lgbm_ms,
        **{k: round(v, 3) for k, v in m_lgbm.items()},
        "peakMaeMw": round(peak_mae(val, "pred_lgbm"), 3),
    })

    # 2. scikit-learn HistGradientBoostingRegressor (L1 loss)
    t0 = time.perf_counter()
    hgb = HistGradientBoostingRegressor(
        loss="absolute_error",
        max_iter=200,
        max_leaf_nodes=31,
        learning_rate=0.05,
        min_samples_leaf=100,
        random_state=7,
    )
    hgb.fit(train[FEATURES], train[TARGET])
    fit_s = round(time.perf_counter() - t0, 2)
    t1 = time.perf_counter()
    val["pred_hgb"] = to_mw(hgb.predict(val[FEATURES]), val)
    infer_ms = round((time.perf_counter() - t1) * 1000.0, 1)
    m_hgb = metrics(val["load_mw"].to_numpy(), val["pred_hgb"].to_numpy())
    results.append({
        "model": "HistGradientBoosting (sklearn, L1)",
        "family": "gbdt",
        "fitSeconds": fit_s,
        "inferMs": infer_ms,
        **{k: round(v, 3) for k, v in m_hgb.items()},
        "peakMaeMw": round(peak_mae(val, "pred_hgb"), 3),
    })

    # 3. Ridge regression (linear baseline)
    t0 = time.perf_counter()
    ridge = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("model", Ridge(alpha=10.0, random_state=7)),
    ])
    ridge.fit(train[FEATURES], train[TARGET])
    fit_s = round(time.perf_counter() - t0, 2)
    t1 = time.perf_counter()
    val["pred_ridge"] = to_mw(ridge.predict(val[FEATURES]), val)
    infer_ms = round((time.perf_counter() - t1) * 1000.0, 1)
    m_ridge = metrics(val["load_mw"].to_numpy(), val["pred_ridge"].to_numpy())
    results.append({
        "model": "Ridge Regression (standardized)",
        "family": "linear",
        "fitSeconds": fit_s,
        "inferMs": infer_ms,
        **{k: round(v, 3) for k, v in m_ridge.items()},
        "peakMaeMw": round(peak_mae(val, "pred_ridge"), 3),
    })

    # 4. Classical baselines
    for label, col in [
        ("Previous-day naive (lag 1d)", "lag_1d"),
        ("4-week same-weekday avg", "baseline"),
        ("Previous-week naive (lag 7d)", "lag_7d"),
        ("Midnight persistence (prev. 23:45)", "persistence"),
    ]:
        mb = metrics(val["load_mw"].to_numpy(), val[col].to_numpy())
        results.append({
            "model": label,
            "family": "baseline",
            "fitSeconds": 0.0,
            "inferMs": 0.0,
            **{k: round(v, 3) for k, v in mb.items()},
            "peakMaeMw": round(peak_mae(val, col), 3),
        })

    results.sort(key=lambda r: r["mae"])
    report = {
        "generatedAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "dataset": "TPCODL Statement 1 (25-feeder cohort)",
        "evaluationLabel": "August 2026 validation / backtest (October 2026 official test targets withheld)",
        "trainRows": int(len(train)),
        "validationRows": int(len(val)),
        "featureCount": len(FEATURES),
        "packageVersions": get_package_versions(),
        "results": results,
    }
    out = Path(args.out)
    atomic_write_json(out, report)
    print(f"\n=== MODEL BENCHMARK (Aug 2026 Validation, {len(val):,} rows) ===")
    for r in results:
        print(
            f"  {r['model']:<36} MAE {r['mae']:.3f} | RMSE {r['rmse']:.3f} | "
            f"WAPE {r['wape']:5.2f}% | PeakMAE {r['peakMaeMw']:.3f} | Bias {r['biasMw']:+.3f} | fit={r['fitSeconds']}s"
        )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
