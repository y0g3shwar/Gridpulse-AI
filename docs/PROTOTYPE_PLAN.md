# GridPulse AI — Prototype Plan

AI-powered 15-minute feeder demand forecasting and grid monitoring for DISCOM operators in Odisha.

> **Status of this prototype.** Everything described under "Built" exists in this package and runs.
> All primary figures come from the **official TPCODL 11 kV Feeder Load Survey (Odisha Energy Innovation
> Hackathon 2027, Statement 1)**: 19 files (381.66 MB), 41,250,313 observed 15-minute intervals across
> 1,428 active feeders (1,477 in `feeder_master`, 5 circles, 20 divisions, 380 substations), Oct 2025 – Sep 2026.
> **August 2026 is a validation / backtest period (official `val/` folder), NOT the final official test.**
> The official October 2026 test file (`test/feeder_load_survey/2026-10.parquet`) has all target columns withheld.
> Feeder load profiles (`type`) are inferred from diurnal curves and operational limits (`capacityMw`) are
> estimated from recent 28-day P99.5 peaks × 1.04 because the source master table omits those fields.
>
> **Note on earlier synthetic sections:** Legacy sample-data tables later in this document (`ml/generate_data.py`,
> 8 sample feeders, Apr–Jun 2026) are historical prototype notes only and do not represent TPCODL performance.

## 1. Goal

Show, end to end, that historical feeder readings can be turned into a day-ahead 15-minute forecast,
a likely range around it, and operator warnings before a feeder reaches its operational peak limit.

Success criteria taken from the project document:

| Criterion | Target | Prototype result (real TPCODL data, Aug 2026) |
| --- | --- | --- |
| Forecast interval | 15 minutes | 15 minutes, 96 steps (24 h) ahead |
| MAE improvement over historical-average baseline | 10–15% | **11.2%** (0.141 MW vs. 0.159 MW) |
| Anomaly-aware preprocessing | Working pipeline | 33,351 intervals repaired across 804,000 cohort slots (outage vs. no-load separated) |
| Uncertainty estimate | Prediction interval | 90% target, **94.3%** achieved on unseen Aug 2026 |
| Feeder-level monitoring and alerts | Dashboard | 25 representative feeders across all 5 circles + full 1,428-feeder fleet overview |

All evaluation metrics use strictly zero-leakage features (`>= 24 h` old load and smart-meter telemetry lags),
compatible with the withheld October 2026 test set.

## 2. Scope

**In the prototype**

- Data ingestion from CSV: readings, weather, feeder master, holidays.
- Cleaning: duplicate removal, gap filling, stuck-sensor and spike/dropout detection, controlled repair.
- Calendar, weather and day-ahead-safe lag features.
- LightGBM model with a small hyper-parameter search and early stopping.
- Historical seasonal-average baseline, MAE / RMSE / MAPE on a chronological test period.
- Split-conformal 90% prediction intervals, separate for normal days and holidays.
- Alert engine: critical / warning / watch windows against capacity and an operator threshold.
- Operator dashboard: Overview, Feeders, Alerts, Model.

**Not in the prototype (see section 8)**

- FastAPI service, PostgreSQL storage, scheduled retraining, sign-in.
- Live smart-meter or SCADA feeds.
- Leaflet map, XGBoost / LSTM / CNN hybrids, transfer learning, drift detection.

## 3. Architecture

```text
 CSV files                 ml/pipeline.py (Python, run offline)              Dashboard (web)
┌──────────────┐   ┌────────────────────────────────────────────────┐   ┌───────────────────┐
│ readings     │   │ 1 Ingest                                       │   │ Overview          │
│ weather      │──▶│ 2 Clean and repair                             │   │ Feeders           │
│ feeders      │   │ 3 Build features                               │──▶│ Alerts            │
│ holidays     │   │ 4 Train LightGBM   5 Evaluate vs. baseline     │   │ Model             │
└──────────────┘   │ 6 Conformal intervals   7 Export JSON          │   └───────────────────┘
                   └────────────────────────────────────────────────┘     reads gridpulse.json
                                                                          alert rules run in the browser
```

The prototype uses a file hand-off (`src/data/gridpulse.json`) where the project document proposes
FastAPI and PostgreSQL. This keeps the prototype runnable with no server; the JSON has the same
shape an API response would have, so swapping in an API later does not change the dashboard.

### Module mapping

| Module in the project document | Where it lives | State |
| --- | --- | --- |
| 1 Data ingestion | `ml/pipeline.py` (section 1), `ml/generate_data.py` | Built (CSV) |
| 2 Intelligent data processing | `clean_feeder()` | Built |
| 3 LightGBM forecasting engine | `build_features()`, training loop | Built |
| 4 Model evaluation | `summarise()`, Model page | Built |
| 5 Uncertainty estimation | conformal block, range band on charts | Built |
| 6 Grid monitoring and alert engine | `src/lib/alerts.ts` | Built, tested |
| 7 DISCOM dashboard | `src/routes/` | Built |

## 4. Data

Sample set: 8 feeders (Bhubaneswar, Cuttack, Rourkela, Angul, Puri, Balasore, Sambalpur, Berhampur),
residential / mixed / commercial / industrial / agricultural, 1 April to 30 June 2026, 68,933 raw
readings. It includes summer heat, monsoon onset on 12 June, six holiday dates and planted faults.

To use the real dataset, supply the four CSV files described in `README.md` and re-run the pipeline
with `--source real`. The "Sample data" notice in the dashboard disappears automatically.

## 5. Method

**Cleaning**

| Problem | Rule | Found in sample data |
| --- | --- | --- |
| Duplicate timestamps | Keep the first | 272 |
| Missing intervals | Reindex to a full 15-minute grid | 779 |
| Stuck sensor | Same value for 2 hours or more | 410 |
| Spikes and dropouts | Hampel filter over the surrounding 2 hours; zero or negative load | 230 |

Repair: gaps up to 1 hour are interpolated; longer gaps use the median of the same time slot over
the previous 7 days.

**Features.** Time slot, hour, weekday, weekend, holiday, season; temperature, humidity, rain, rain
in the last 24 h, temperature against the last 7 days; load 1, 2 and 7 days ago, previous-day mean
and peak, same-slot mean of the last 7 days, same weekday-and-slot mean of the last 4 weeks.
Every load feature is at least 24 hours old, so the whole next day is predicted in one pass with
no leakage. Holiday readings are kept out of the "recent pattern" so a festival does not distort
the following week.

**Target.** Load relative to the same-slot mean of the last 7 days, converted back to MW. This
keeps the model accurate when demand moves outside the range seen in training.

**Split (chronological, no shuffling)**

| Block | Dates | Rows |
| --- | --- | --- |
| Train | 9 Apr – 31 May | 40,704 |
| Tune (early stopping, parameter choice) | 1 – 8 Jun | 6,144 |
| Calibrate intervals | 9 – 16 Jun | 6,144 |
| Test | 17 – 30 Jun | 10,304 |

**Baseline.** Mean of the same weekday and time slot over the previous 4 weeks.

**Intervals.** Split-conformal: the 90th percentile of absolute errors on the calibration block,
per feeder, with a separate width for holidays.

**Alerts**

| Level | Rule |
| --- | --- |
| Critical | Forecast reaches rated capacity |
| Warning | Forecast reaches the operator threshold (default 85% of capacity) |
| Watch | Only the upper bound of the 90% range reaches the threshold |

Consecutive intervals at risk are merged into one window carrying its most severe level.

## 6. Results on sample data

| Metric | LightGBM | Baseline | Change |
| --- | --- | --- | --- |
| MAE | 1.27 MW | 2.44 MW | −47.8% |
| RMSE | 1.71 MW | 3.24 MW | −47.2% |
| MAPE | 5.2% | 11.2% | |

| Feeder | Type | MAE change vs. baseline | Range (±MW) | Coverage |
| --- | --- | --- | --- | --- |
| Bhubaneswar | Residential | −65.5% | 3.66 | 94.7% |
| Cuttack | Mixed | −62.8% | 2.53 | 93.3% |
| Rourkela | Industrial | **+15.5% (worse)** | 3.57 | 84.1% |
| Angul | Industrial | −16.0% | 3.51 | 86.8% |
| Puri | Commercial | −53.2% | 1.82 | 86.1% |
| Balasore | Agricultural | −55.8% | 2.12 | 87.9% |
| Sambalpur | Mixed | −73.3% | 1.85 | 96.9% |
| Berhampur | Residential | −37.8% | 2.00 | 82.5% |

Top inputs by model gain: temperature against the last 7 days (15.1%), 4-week average against the
weekly pattern (11.1%), previous-day mean load (10.1%), rain in the last 24 h (9.5%).

### Known weaknesses

- **Rourkela is worse than the baseline.** Flat industrial load leaves little for weather features
  to explain, and one shared model under-serves it. First thing to try: a model per feeder type.
- **Interval coverage is uneven** (82.5% to 96.9% per feeder against a 90% target). Eight
  calibration days is short; a longer or rolling calibration window is needed.
- **Three months of data.** No full seasonal cycle, so winter and peak-monsoon behaviour is untested.
- **Weather is treated as known.** The pipeline uses the weather file for the forecast day; real
  weather forecasts carry their own error, which will widen the true range.
- **Capacity values are sample values**, set just above recent peaks so alerts appear.

## 7. Dashboard

| Page | What the operator sees |
| --- | --- |
| Overview | Demand now, forecast peak, feeders at risk, system chart, feeder loading, top alerts |
| Feeders | Per-feeder history and forecast, 90% range, capacity and threshold lines, weather |
| Alerts | Every alert window with a suggested action; acknowledge; reacts to the threshold slider |
| Model | MAE / RMSE / MAPE vs. baseline, split, backtest chart, per-feeder table, feature importance, data quality |

Acknowledgements and the threshold are held in the browser and reset on reload.

## 8. Next phases

| Phase | Work | Depends on |
| --- | --- | --- |
| 1 Real data | Load the hackathon dataset, re-run, re-tune cleaning rules, report real metrics | The dataset |
| 2 Accuracy | Per-feeder-type models; XGBoost and Random Forest on the same test period; longer calibration | Phase 1 |
| 3 Service | FastAPI endpoints for forecast and alerts, PostgreSQL storage, scheduled re-forecast | Phase 1 |
| 4 Operations | Sign-in, saved acknowledgements and thresholds per feeder, notification of new alerts | Phase 3 |
| 5 Adaptability | Rolling evaluation, drift check, automatic retraining | Phase 3 |
| 6 Research | LSTM / CNN hybrids, transfer learning between regions, Leaflet feeder map | Phase 2 |

## 9. How to run

See `README.md`.
