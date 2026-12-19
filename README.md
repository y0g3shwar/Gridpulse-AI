# GridPulse AI — prototype (TPCODL Statement 1)

AI-powered 15-minute 11 kV feeder demand forecasting and grid monitoring for DISCOM operators in Odisha, rebuilt on the **Odisha Energy Innovation Hackathon 2027 — Statement 1 (TPCODL)** dataset.

- `docs/PROTOTYPE_PLAN.md` — prototype plan, scope, methodology, and results.
- `ml/profile_dataset.py` — DuckDB profiler for the full 41.25M-row Parquet dataset.
- `ml/pipeline.py` — fleet profiling, 25-feeder cohort selection, anomaly-aware cleaning, zero-leakage LightGBM training, baseline comparison, split-conformal intervals, and JSON export.
- `ml/generate_data.py` — legacy synthetic data generator (kept for reference).
- `src/` — operator dashboard (React, TanStack Start, Tailwind CSS, Recharts).
- `src/data/gridpulse.json` — compact pipeline output (~286 KB) consumed by the dashboard.

> **Data-use notice.** Raw utility Parquet files live in `ml/.work/dataset/` and are **gitignored**. Never commit or publish the raw dataset.

## Run the dashboard

```bash
npm install        # or: bun install
npm run dev        # http://localhost:8080
npm test           # alert-rule and routing tests
npm run build      # production build
```

## Re-run the forecasting pipeline

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r ml/requirements.txt

# Profile the full 41.25M-row dataset
.venv/Scripts/python.exe ml/profile_dataset.py --root ml/.work/dataset/statement_1

# Train LightGBM and regenerate src/data/gridpulse.json
.venv/Scripts/python.exe ml/pipeline.py --root ml/.work/dataset/statement_1 --out src/data/gridpulse.json
```

### Key options for `ml/pipeline.py`
- `--root`: path to `statement_1/` containing `reference/`, `train/`, `val/`, and `test/`
- `--out`: output JSON path (default `src/data/gridpulse.json`)
- `--now`: forecast issue cutoff date in IST (default `2026-09-01`, keeping all 5 circles complete ahead of the documented September 2026 missing batch)
- `--per-circle`: number of representative high-coverage feeders per circle (default `5`, i.e., `25` feeders total)
- `--model-out`: optional path to persist the trained LightGBM model via `joblib`
