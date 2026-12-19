# GridPulse AI — Official TPCODL Statement 1 Prototype

AI-powered 15-minute 11 kV feeder demand forecasting, split-conformal uncertainty estimation, and overload-risk monitoring for DISCOM operators in Odisha, built on the **Odisha Energy Innovation Hackathon 2027 — Statement 1 (TPCODL)** dataset.

> **Data-use notice.** Raw utility Parquet files live in `ml/.work/dataset/statement_1/` (19 files, 381.66 MB) and are **gitignored**. Never commit, publish, or upload the raw dataset or real `.env` credentials.

## Official Split Protocol & Evaluation Honesty

| Official Folder | Period | Role |
|---|---|---|
| `train/feeder_load_survey/` | Sep 2025 boundary + Oct 2025 – Jul 2026 | Internal chronological splits: fit (`Oct 15 – May 31`), tune (`Jun`), calibrate conformal intervals (`Jul`) |
| `val/feeder_load_survey/` | Aug – Sep 2026 | **Validation / backtest (`Aug 2026`)** — *not* the final official test (`Sep 2026` has a documented missing delivery batch) |
| `test/feeder_load_survey/2026-10.parquet` | Oct 2026 | **Official withheld test** — targets withheld by organizers (`METER_CODE`, `INTERVAL_END_TIME` only) |

Because the dataset ends before December 2026 and no live meter API has been provided, the dashboard runs in **`HISTORICAL REPLAY`** mode until an authorized live meter feed is connected.

## Key Files

- `ml/pipeline.py` — validates inputs, profiles 41.25M rows with DuckDB, selects the 25-feeder cohort (5 per circle), cleans anomalies, trains LightGBM (`tpcodl-final-v1`), evaluates baselines + per-horizon metrics, saves versioned bundle `ml/artifacts/gridpulse-tpcodl-final-v1.joblib`, official reports in `reports/tpcodl-final/`, and atomically exports `src/data/gridpulse.json`.
- `ml/benchmark.py` — compares LightGBM, `HistGradientBoostingRegressor`, `Ridge`, and classical baselines on identical August 2026 validation rows (`reports/benchmarks/tpcodl_model_benchmark.json`).
- `ml/predict.py` — loads the frozen model bundle once (no retraining) and generates 96 quarter-hour forecasts + conformal 90% intervals + alert windows with stale-data detection and per-feeder fault isolation.
- `ml/api.py` — lightweight zero-dependency prediction API (`/health`, `/api/v1/status`, `/api/v1/feeders`, `/api/v1/forecast`, `/api/v1/forecast/{feeder_id}`, `/api/v1/alerts`, `/api/v1/model/metrics`, `POST /api/v1/forecast/refresh`).
- `ml/adapters/` — canonical load-forecasting schema + dataset adapters for TPCODL (`tpcodl.py`) and external practice datasets (`uci_household.py`, `opsd.py`, kept strictly separate from official TPCODL metrics).
- `ml/test_pipeline.py` — unit & integration tests (cleaning, scaling, zero-leakage invariance, adapters, bundle reload, 96-step prediction service, stale-data handling, exported JSON integrity).
- `src/` — React 19 + TanStack Start + Tailwind v4 + Recharts operator dashboard with Zod validation (`src/lib/grid-data.ts`) and runtime API polling (`src/lib/runtime-api.ts`).
- `.env.example` — backend environment variable placeholders only (API keys are **not** required for local training or replay).

## Run Locally

### 1. Dashboard (static snapshot fallback)
```powershell
npm ci             # or: npm install
npm test           # Vitest suite
npm run build      # production build
npm run dev        # http://localhost:8080
```

### 2. Optional Prediction API (connects dashboard at runtime)
```powershell
.venv\Scripts\python.exe ml\api.py --host 127.0.0.1 --port 8000
```

### 3. Re-run Pipeline, Benchmark, Forecast & Tests
```powershell
# Retrain & freeze official TPCODL bundle + reports + dashboard JSON
.venv\Scripts\python.exe ml\pipeline.py --root ml\.work\dataset\statement_1 --out src\data\gridpulse.json --artifact-dir ml\artifacts --report-dir reports\tpcodl-final --data-mode replay

# Multi-model benchmark on identical Aug 2026 validation rows
.venv\Scripts\python.exe ml\benchmark.py --root ml\.work\dataset\statement_1 --bundle ml\artifacts\gridpulse-tpcodl-final-v1.joblib --out reports\benchmarks\tpcodl_model_benchmark.json

# Standalone 96-step forecast (loads frozen bundle, zero retraining)
.venv\Scripts\python.exe ml\predict.py --bundle ml\artifacts\gridpulse-tpcodl-final-v1.joblib --root ml\.work\dataset\statement_1 --now 2026-09-01T00:00 --out ml\artifacts\latest_forecast.json --data-mode replay

# Automated tests
.venv\Scripts\python.exe -m compileall ml
.venv\Scripts\python.exe -m unittest ml/test_pipeline.py -v
```
