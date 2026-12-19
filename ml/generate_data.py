"""
GridPulse AI - sample data generator.

Creates a realistic *synthetic* 15-minute feeder dataset for eight Odisha feeders,
including the data problems the pipeline has to handle (missing readings,
duplicate timestamps, spikes, dropouts and stuck sensors).

Replace the CSVs this script writes with the real hackathon dataset (same
columns) and run pipeline.py unchanged.

Usage:
    python ml/generate_data.py --out /tmp/gridpulse/raw
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
START = "2026-04-01 00:00"
NOW = "2026-06-30 10:00"  # first interval that is NOT yet observed
HORIZON_STEPS = 96  # 24 hours of 15-minute intervals
MONSOON_ONSET = pd.Timestamp("2026-06-12")

FEEDERS = [
    # id, name, district, type, base MW
    ("F01", "Saheed Nagar", "Bhubaneswar", "residential", 46.0),
    ("F02", "Badambadi", "Cuttack", "mixed", 38.0),
    ("F03", "Industrial Estate", "Rourkela", "industrial", 58.0),
    ("F04", "Smelter Belt", "Angul", "industrial", 66.0),
    ("F05", "Grand Road", "Puri", "commercial", 24.0),
    ("F06", "Remuna", "Balasore", "agricultural", 21.0),
    ("F07", "Burla", "Sambalpur", "mixed", 29.0),
    ("F08", "Gopalpur", "Berhampur", "residential", 22.0),
]

# Sample calendar of public holidays / special events in the window.
HOLIDAYS = {
    "2026-04-01": "Utkal Divas",
    "2026-04-14": "Maha Vishuba Sankranti",
    "2026-05-01": "May Day",
    "2026-06-14": "Raja Parba",
    "2026-06-15": "Raja Parba",
    "2026-06-16": "Raja Parba",
}

DISTRICT_TEMP_OFFSET = {
    "Bhubaneswar": 0.0,
    "Cuttack": 0.3,
    "Rourkela": 1.2,
    "Angul": 1.8,
    "Puri": -1.6,
    "Balasore": -0.8,
    "Sambalpur": 1.5,
    "Berhampur": -1.2,
}

COOLING = {"residential": 0.036, "mixed": 0.030, "commercial": 0.028, "industrial": 0.006, "agricultural": 0.010}


def bump(hour: np.ndarray, centre: float, width: float) -> np.ndarray:
    d = np.abs(hour - centre)
    d = np.minimum(d, 24 - d)
    return np.exp(-0.5 * (d / width) ** 2)


def profile(kind: str, hour: np.ndarray) -> np.ndarray:
    res = 0.55 + 0.22 * bump(hour, 8, 1.5) + 0.45 * bump(hour, 20.5, 2.0) + 0.15 * bump(hour, 14, 2.5)
    com = 0.45 + 0.50 * bump(hour, 13, 3.5) + 0.35 * bump(hour, 19.5, 2.0)
    if kind == "residential":
        return res
    if kind == "commercial":
        return com
    if kind == "mixed":
        return 0.5 * (res + com)
    if kind == "industrial":
        return 0.86 + 0.10 * bump(hour, 11, 4.0) + 0.05 * bump(hour, 22, 2.0)
    if kind == "agricultural":
        return 0.35 + 0.60 * bump(hour, 6.5, 1.5) + 0.50 * bump(hour, 18, 1.5)
    raise ValueError(kind)


def ar1(rng: np.random.Generator, n: int, phi: float, sigma: float) -> np.ndarray:
    eps = rng.normal(0, sigma, n)
    out = np.empty(n)
    out[0] = eps[0]
    for i in range(1, n):
        out[i] = phi * out[i - 1] + eps[i]
    return out


def make_weather(rng: np.random.Generator, idx: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    n = len(idx)
    days = idx.normalize().unique()
    hour = (idx.hour + idx.minute / 60).to_numpy()
    day_pos = np.searchsorted(days, idx.normalize())
    doy = np.arange(len(days))

    # Regional seasonal curve: warms through April-May, eases after monsoon onset.
    seasonal = 31.0 + 4.5 * np.sin(np.pi * np.clip(doy / 70, 0, 1))
    seasonal = np.where(days >= MONSOON_ONSET, seasonal - 4.0, seasonal)
    daily_anom = ar1(rng, len(days), 0.7, 0.9)

    rain_prob = np.where(days >= MONSOON_ONSET, 0.60, 0.13)
    regional_rain_day = rng.random(len(days)) < rain_prob

    out: dict[str, pd.DataFrame] = {}
    for district, offset in DISTRICT_TEMP_OFFSET.items():
        local_rain_day = regional_rain_day & (rng.random(len(days)) < 0.85)
        local_rain_day |= rng.random(len(days)) < 0.04
        rain = np.zeros(n)
        for d in np.flatnonzero(local_rain_day):
            monsoon = days[d] >= MONSOON_ONSET
            centre = rng.uniform(10, 20) if monsoon else rng.uniform(15.5, 19.5)
            width = rng.uniform(2.0, 4.0) if monsoon else rng.uniform(0.6, 1.4)
            peak = rng.gamma(2.0, 1.6) if monsoon else rng.gamma(2.0, 2.4)
            mask = day_pos == d
            rain[mask] += peak * bump(hour[mask], centre, width)
        rain = np.where(rain < 0.15, 0.0, rain)

        # Rain cools the following hours.
        cooling = pd.Series(rain).rolling(16, min_periods=1).mean().to_numpy()
        temp = (
            seasonal[day_pos]
            + offset
            + daily_anom[day_pos]
            + 5.5 * np.cos((hour - 14.5) / 24 * 2 * np.pi)
            - 1.6 * np.minimum(cooling, 3.0)
            + ar1(rng, n, 0.9, 0.18)
        )
        humidity = np.clip(92 - 2.4 * (temp - 24) + 6 * np.minimum(cooling, 3.0) + rng.normal(0, 2, n), 25, 100)
        out[district] = pd.DataFrame(
            {"timestamp": idx, "district": district, "temp_c": temp.round(2), "humidity_pct": humidity.round(1), "rain_mm": rain.round(2)}
        )
    return out


def observed_clean_tail(clean: pd.Series, now: pd.Timestamp) -> pd.Series:
    return clean[(clean.index < now) & (clean.index >= now - pd.Timedelta(days=28))]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="ml/.work/raw")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(SEED)
    now = pd.Timestamp(NOW)
    idx = pd.date_range(START, now + pd.Timedelta(minutes=15 * (HORIZON_STEPS - 1)), freq="15min")
    n = len(idx)
    hour = (idx.hour + idx.minute / 60).to_numpy()
    date_str = idx.strftime("%Y-%m-%d")
    is_holiday = np.isin(date_str, list(HOLIDAYS)).astype(float)
    is_weekend = (idx.dayofweek >= 5).astype(float)
    is_sunday = (idx.dayofweek == 6).astype(float)
    growth = 1 + 0.03 * np.arange(n) / n

    weather = make_weather(rng, idx)

    readings, truth, feeder_rows = [], [], []
    for fid, name, district, kind, base in FEEDERS:
        w = weather[district]
        temp = w["temp_c"].to_numpy()
        rain = w["rain_mm"].to_numpy()
        rain_24h = pd.Series(rain).rolling(96, min_periods=1).sum().to_numpy()

        load = base * profile(kind, hour) * growth
        load *= 1 + COOLING[kind] * np.maximum(temp - 27.0, 0)
        if kind == "industrial":
            load *= 1 - 0.07 * is_weekend - 0.06 * is_sunday - 0.16 * is_holiday
        elif kind == "agricultural":
            load *= 1 - 0.35 * np.clip(rain_24h / 12.0, 0, 1)
            load *= 1 - 0.05 * is_holiday
        elif kind == "commercial":
            load *= 1 + 0.08 * is_weekend + 0.22 * is_holiday  # pilgrim / tourist rush
        else:
            load *= 1 + 0.03 * is_weekend + 0.05 * is_holiday
        load *= 1 - 0.04 * (rain > 1.0)
        load *= 1 + ar1(rng, n, 0.92, 0.012)
        load += rng.normal(0, base * 0.006, n)
        load = np.maximum(load, base * 0.1)

        clean = pd.Series(load, index=idx)
        observed = clean[clean.index < now].copy()
        m = len(observed)
        flag = pd.Series("ok", index=observed.index)

        # --- inject realistic data problems ---
        spikes = rng.choice(m, size=int(m * 0.0025), replace=False)
        observed.iloc[spikes] *= rng.choice([1.6, 1.9, 2.4, 0.35, 0.2], size=len(spikes))
        flag.iloc[spikes] = "spike"

        dropouts = rng.choice(m, size=int(m * 0.0010), replace=False)
        observed.iloc[dropouts] = 0.0
        flag.iloc[dropouts] = "dropout"

        for _ in range(3):  # stuck sensor: value repeats for 3-6 hours
            s = int(rng.integers(200, m - 400))
            length = int(rng.integers(12, 25))
            observed.iloc[s : s + length] = observed.iloc[s]
            flag.iloc[s + 1 : s + length] = "stuck"

        missing = rng.random(m) < 0.006
        for _ in range(4):  # communication outages of 1-5 hours
            s = int(rng.integers(200, m - 400))
            missing[s : s + int(rng.integers(4, 21))] = True
        flag[missing] = "missing"

        frame = pd.DataFrame({"timestamp": observed.index, "feeder_id": fid, "load_mw": observed.round(3).to_numpy()})
        frame = frame[~missing]
        dupes = frame.sample(frac=0.004, random_state=int(rng.integers(1_000_000)))
        frame = pd.concat([frame, dupes]).sort_values("timestamp", kind="stable")
        readings.append(frame)

        truth.append(pd.DataFrame({"timestamp": observed.index, "feeder_id": fid, "true_load_mw": clean[observed.index].round(3).to_numpy(), "injected": flag.to_numpy()}))

        # Rated capacity: just above the highest loads of the last four weeks.
        capacity = float(np.ceil(observed_clean_tail(clean, now).quantile(0.995) * 1.04))
        feeder_rows.append({"feeder_id": fid, "name": name, "district": district, "type": kind, "capacity_mw": capacity})

    pd.concat(readings).to_csv(out / "readings.csv", index=False)
    pd.concat(truth).to_csv(out / "ground_truth.csv", index=False)
    pd.concat(weather.values()).to_csv(out / "weather.csv", index=False)
    pd.DataFrame(feeder_rows).to_csv(out / "feeders.csv", index=False)
    pd.DataFrame([{"date": d, "name": nme} for d, nme in HOLIDAYS.items()]).to_csv(out / "holidays.csv", index=False)
    print(f"wrote sample data to {out} ({sum(len(r) for r in readings):,} readings, now={NOW})")


if __name__ == "__main__":
    main()
