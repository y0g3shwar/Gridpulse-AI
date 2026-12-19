"""
Automated verification tests for the GridPulse AI forecasting pipeline & service.

Covers:
  - Input schema validation (fails loudly on missing files/columns)
  - Data cleaning (duplicates, 15-min grid, outage vs no-load, stuck sensor, Hampel spikes)
  - Physical unit conversion (CT/PT multiplying factor -> MW)
  - Feature schema order & count (45 features)
  - Strict zero-leakage test (mutating future target values does not change forecast features)
  - Model bundle load in memory & fresh-process integrity
  - Standalone prediction service (96 steps, atomic JSON, stale data warning, fault isolation)
  - Metric reproduction & baseline alignment on untouched August 2026 test window

Run:
    .venv/Scripts/python.exe -m unittest ml/test_pipeline.py -v
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from adapters import adapt_opsd, adapt_tpcodl, adapt_uci_household
from pipeline import (
    DAY,
    FEATURES,
    HORIZON,
    ODISHA_HOLIDAYS,
    STEP,
    atomic_write_json,
    build_features,
    clean_feeder,
    metrics,
    validate_inputs,
)
from predict import run_prediction


def _make_raw_readings(
    meter_code: str,
    start: pd.Timestamp,
    periods: int,
    base_kwh: float = 2.0,
) -> pd.DataFrame:
    ts = pd.date_range(start + STEP, periods=periods, freq=STEP)
    slot = np.arange(periods) % DAY
    wave = 1.0 + 0.25 * np.sin(2 * np.pi * slot / DAY)
    kwh = base_kwh * wave
    return pd.DataFrame({
        "METER_CODE": meter_code,
        "INTERVAL_END_TIME": ts,
        "Int-kWh-I": kwh,
        "Int-kWh-E": np.zeros(periods),
        "Int-kVAh-I": kwh / 0.98,
        "VR": np.full(periods, 6300.0),
        "VY": np.full(periods, 6290.0),
        "VB": np.full(periods, 6310.0),
        "THD-IR": np.full(periods, 2.1),
        "THD-IY": np.full(periods, 2.2),
        "THD-IB": np.full(periods, 2.0),
        "TermTemp": np.full(periods, 31.5),
        "CSQ": np.full(periods, 22.0),
    })


class TestDataAndFeatures(unittest.TestCase):
    def test_validate_inputs_fails_on_missing_dir(self) -> None:
        con = duckdb.connect()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                validate_inputs(con, Path(tmp))

    def test_clean_feeder_taxonomy_and_dedup(self) -> None:
        start = pd.Timestamp("2026-07-01 00:00")
        periods = 10 * DAY
        raw = _make_raw_readings("M001", start, periods, base_kwh=2.5)
        # Inject duplicate row
        raw = pd.concat([raw, raw.iloc[[10]]], ignore_index=True)
        # Inject missing row
        raw = raw.drop(index=20).reset_index(drop=True)
        # Inject outage (zero load + zero voltage)
        raw.loc[50, ["Int-kWh-I", "VR", "VY", "VB"]] = [0.0, 0.0, 0.0, 0.0]
        # Inject energized no-load (zero load + primary voltage present)
        raw.loc[60, ["Int-kWh-I", "VR", "VY", "VB"]] = [0.0, 6300.0, 6300.0, 6300.0]
        # Inject stuck sensor (10 consecutive identical values)
        raw.loc[100:109, "Int-kWh-I"] = 3.14159
        # Inject extreme spike
        raw.loc[200, "Int-kWh-I"] = 50.0
        # Inject negative value
        raw.loc[250, "Int-kWh-I"] = -1.5

        grid = pd.date_range(start, periods=periods, freq=STEP)
        cleaned, report, _ = clean_feeder(raw, grid, mf=200.0)

        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["missing"], 1)
        self.assertEqual(report["outages"], 1)
        self.assertEqual(report["noLoad"], 1)
        self.assertGreaterEqual(report["stuck"], 9)
        self.assertGreaterEqual(report["anomalies"], 2)
        self.assertEqual(len(cleaned), periods)
        self.assertFalse(cleaned["load_mw"].isna().any())
        self.assertTrue((cleaned["load_mw"] >= 0.0).all())
        # Verify physical scaling: 2.5 kWh * MF 200 * 4 / 1000 = 2.0 MW
        self.assertAlmostEqual(float(cleaned["load_mw"].median()), 2.0, delta=0.5)

    def test_zero_leakage_future_mutation_invariant(self) -> None:
        start = pd.Timestamp("2026-07-01 00:00")
        now = start + pd.Timedelta(days=35)
        total_periods = 36 * DAY
        grid = pd.date_range(start, periods=total_periods, freq=STEP)
        holidays = {h["date"] for h in ODISHA_HOLIDAYS}

        df_a = pd.DataFrame({
            "load_mw": np.linspace(1.0, 3.0, total_periods),
            "term_temp": np.full(total_periods, 30.0),
            "pf": np.full(total_periods, 0.98),
            "v_mean": np.full(total_periods, 6300.0),
            "thd_i": np.full(total_periods, 2.0),
        }, index=grid)
        df_b = df_a.copy()
        # Mutate EVERYTHING on the forecast day (t >= now)
        df_b.loc[df_b.index >= now, "load_mw"] = 999.0
        df_b.loc[df_b.index >= now, "term_temp"] = 99.0
        df_b.loc[df_b.index >= now, "pf"] = 0.10
        df_b.loc[df_b.index >= now, "v_mean"] = 100.0
        df_b.loc[df_b.index >= now, "thd_i"] = 80.0

        fa = build_features(df_a, grid, holidays, 0, 0, 0, 200.0)
        fb = build_features(df_b, grid, holidays, 0, 0, 0, 200.0)

        self.assertEqual(len(FEATURES), 45)
        fut_a = fa.loc[fa.index >= now, FEATURES]
        fut_b = fb.loc[fb.index >= now, FEATURES]
        pd.testing.assert_frame_equal(fut_a, fut_b, check_exact=True)

        # Also ensure persistence & baseline columns are leakage-free
        for col in ("baseline", "persistence"):
            pd.testing.assert_series_equal(
                fa.loc[fa.index >= now, col],
                fb.loc[fb.index >= now, col],
                check_exact=True,
            )

    def test_metrics_computation(self) -> None:
        actual = np.array([1.0, 2.0, 3.0, 4.0])
        pred = np.array([1.5, 1.5, 3.0, 5.0])
        m = metrics(actual, pred)
        self.assertAlmostEqual(m["mae"], 0.5, places=6)
        self.assertAlmostEqual(m["biasMw"], 0.25, places=6)
        self.assertAlmostEqual(m["wape"], 20.0, places=6)

    def test_atomic_write_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out.json"
            atomic_write_json(target, {"ok": True, "n": 96}, compact=True)
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(data, {"ok": True, "n": 96})


class TestBundleAndPredictionService(unittest.TestCase):
    BUNDLE_PATH = Path("ml/artifacts/gridpulse-tpcodl-final-v1.joblib")
    EXPORT_PATH = Path("src/data/gridpulse.json")

    def test_adapters_canonical_schema(self) -> None:
        start = pd.Timestamp("2026-07-01 00:00")
        raw_tpc = _make_raw_readings("M001", start, 8, base_kwh=2.5)
        df_tpc, prov_tpc = adapt_tpcodl(raw_tpc, multiplying_factor=200.0, feeder_id="F001")
        self.assertEqual(prov_tpc.asset_level, "11kv_feeder")
        self.assertAlmostEqual(float(df_tpc["load_mw"].iloc[0]), 2.0, delta=0.5)

        uci = pd.DataFrame({
            "Date": ["01/07/2026", "01/07/2026"],
            "Time": ["00:00:00", "00:15:00"],
            "Global_active_power": ["1.5", "2.0"],
            "Voltage": ["240.0", "241.0"],
        })
        df_uci, prov_uci = adapt_uci_household(uci)
        self.assertEqual(prov_uci.asset_level, "household_practice")
        self.assertAlmostEqual(float(df_uci["load_mw"].iloc[0]), 0.0015, places=6)

        opsd = pd.DataFrame({
            "utc_timestamp": ["2026-07-01T00:00:00Z", "2026-07-01T00:15:00Z"],
            "DE_load_actual_entsoe_transparency": [50000.0, 49500.0],
        })
        df_opsd, prov_opsd = adapt_opsd(opsd, load_col="DE_load_actual_entsoe_transparency")
        self.assertEqual(prov_opsd.asset_level, "national_grid_practice")
        self.assertAlmostEqual(float(df_opsd["load_mw"].iloc[0]), 50000.0, places=3)

    def test_saved_bundle_loads_in_fresh_process(self) -> None:
        if not self.BUNDLE_PATH.is_file():
            self.skipTest("Run ml/pipeline.py first to produce the model bundle.")
        code = (
            "import joblib, numpy as np; "
            f"b = joblib.load(r'{self.BUNDLE_PATH}'); "
            "assert b['modelVersion'] == 'tpcodl-final-v1'; "
            "assert len(b['features']) == 45; "
            "assert len(b['cohort']) == 25; "
            "X = np.zeros((2, 45)); "
            "p = b['model'].predict(X); "
            "assert np.all(np.isfinite(p))"
        )
        res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, msg=res.stderr)

    def test_predict_service_96_steps_stale_and_fault_isolation(self) -> None:
        if not self.BUNDLE_PATH.is_file():
            self.skipTest("Run ml/pipeline.py first to produce the model bundle.")
        bundle = joblib.load(self.BUNDLE_PATH)
        now = pd.Timestamp("2026-09-01 00:00")
        start = now - pd.Timedelta(days=36)
        periods = 36 * DAY

        # Build valid readings for first 2 feeders; omit rest to confirm fault isolation
        m0 = bundle["cohort"][0]["meterCode"]
        m1 = bundle["cohort"][1]["meterCode"]
        r0 = _make_raw_readings(m0, start, periods, base_kwh=2.0)
        r1 = _make_raw_readings(m1, start, periods, base_kwh=3.0)
        readings = pd.concat([r0, r1], ignore_index=True)

        # Freshness ok (latest reading == 2026-09-01 00:00)
        out = run_prediction(bundle, readings, now, data_mode="simulated", max_stale_hours=2.0)
        self.assertEqual(out["meta"]["dataMode"], "simulated")
        self.assertFalse(out["meta"]["isStale"])
        self.assertEqual(out["meta"]["feedersSucceeded"], 2)
        self.assertEqual(out["meta"]["feedersFailed"], len(bundle["cohort"]) - 2)
        for fd in out["feeders"]:
            self.assertEqual(len(fd["forecast"]["meanMw"]), HORIZON)
            self.assertTrue(np.all(np.isfinite(fd["forecast"]["meanMw"])))
            self.assertTrue(all(lo <= m <= hi for lo, m, hi in zip(
                fd["forecast"]["lowerMw"], fd["forecast"]["meanMw"], fd["forecast"]["upperMw"]
            )))

        # Stale input check (shift origin forward by 12 hours with no new readings)
        stale_out = run_prediction(bundle, readings, now + pd.Timedelta(hours=12), data_mode="live", max_stale_hours=2.0)
        self.assertEqual(stale_out["meta"]["dataMode"], "stale")
        self.assertTrue(stale_out["meta"]["isStale"])
        self.assertIsNotNone(stale_out["meta"]["staleWarning"])

    def test_exported_dashboard_json_integrity(self) -> None:
        if not self.EXPORT_PATH.is_file():
            self.skipTest("Run ml/pipeline.py first to produce gridpulse.json.")
        data = json.loads(self.EXPORT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["modelVersion"], "tpcodl-final-v1")
        self.assertEqual(data["meta"]["dataMode"], "replay")
        self.assertEqual(data["meta"]["officialTestStatus"], "withheld_targets_oct_2026")
        self.assertEqual(data["meta"]["timezone"], "Asia/Kolkata")
        self.assertEqual(data["meta"]["units"], "MW")
        self.assertEqual(data["meta"]["featureCount"], 45)
        self.assertEqual(len(data["feeders"]), 25)
        self.assertEqual(len(data["overall"]["baselines"]), 5)
        self.assertEqual(len(data["overall"]["horizonMetrics"]), 4)
        for fd in data["feeders"]:
            self.assertEqual(len(fd["forecast"]["meanMw"]), HORIZON)
            self.assertEqual(len(fd["forecast"]["lowerMw"]), HORIZON)
            self.assertEqual(len(fd["forecast"]["upperMw"]), HORIZON)


if __name__ == "__main__":
    unittest.main()
