"""
Quick DuckDB profiler for the TPCODL Statement 1 dataset.

Inspects schema, row counts, coverage by month, circle/division breakdown,
multiplying_factor verification, zero/outage taxonomy, and candidate
high-coverage feeders for the prototype pipeline.

Usage:
    .venv/Scripts/python.exe ml/profile_dataset.py --root ml/.work/dataset/statement_1
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="ml/.work/dataset/statement_1")
    args = parser.parse_args()
    root = Path(args.root)

    con = duckdb.connect()
    master_p = (root / "reference" / "feeder_master.parquet").as_posix()
    train_glob = (root / "train" / "feeder_load_survey" / "*.parquet").as_posix()
    val_glob = (root / "val" / "feeder_load_survey" / "*.parquet").as_posix()
    test_p = (root / "test" / "feeder_load_survey" / "2026-10.parquet").as_posix()

    print("=== FEEDER MASTER ===")
    print(con.sql(f"SELECT COUNT(*) AS rows, COUNT(DISTINCT METER_CODE) AS meters, COUNT(DISTINCT feeder_mask_id) AS feeders, COUNT(DISTINCT circle) AS circles, COUNT(DISTINCT division) AS divisions, COUNT(DISTINCT substation) AS substations FROM '{master_p}'").df().to_string(index=False))
    print("\nBy circle:")
    print(con.sql(f"SELECT circle, COUNT(*) AS feeders, COUNT(DISTINCT division) AS divisions, COUNT(DISTINCT substation) AS substations, MIN(multiplying_factor) AS mf_min, MEDIAN(multiplying_factor) AS mf_med, MAX(multiplying_factor) AS mf_max FROM '{master_p}' GROUP BY 1 ORDER BY feeders DESC").df().to_string(index=False))

    print("\nMultiplying factor distribution:")
    print(con.sql(f"SELECT multiplying_factor, COUNT(*) AS n FROM '{master_p}' GROUP BY 1 ORDER BY 1").df().to_string(index=False))

    print("\n=== TRAIN + VAL COVERAGE BY MONTH ===")
    con.sql(f"""
        CREATE TEMP VIEW all_obs AS
        SELECT * FROM read_parquet(['{train_glob}', '{val_glob}'], filename=true)
    """)
    print(con.sql("""
        SELECT
            strftime(INTERVAL_END_TIME - INTERVAL 15 MINUTE, '%Y-%m') AS start_month,
            COUNT(*) AS rows,
            COUNT(DISTINCT METER_CODE) AS meters,
            MIN(INTERVAL_END_TIME) AS min_ts,
            MAX(INTERVAL_END_TIME) AS max_ts,
            ROUND(AVG("Int-kWh-I"), 3) AS avg_kwh_raw,
            ROUND(AVG(CASE WHEN "Int-kWh-I" = 0 THEN 1.0 ELSE 0.0 END)*100, 1) AS zero_pct,
            ROUND(AVG(CASE WHEN "Int-kWh-I" < 0 THEN 1.0 ELSE 0.0 END)*100, 3) AS neg_pct,
            ROUND(AVG(CASE WHEN "Int-kWh-E" > 0 THEN 1.0 ELSE 0.0 END)*100, 2) AS exp_pct,
            ROUND(AVG(TermTemp), 1) AS avg_temp
        FROM all_obs
        GROUP BY 1
        ORDER BY 1
    """).df().to_string(index=False))

    print("\n=== AUGUST & SEPTEMBER 2026 DAILY COVERAGE ===")
    print(con.sql(f"""
        SELECT
            CAST(INTERVAL_END_TIME - INTERVAL 15 MINUTE AS DATE) AS d,
            COUNT(*) AS rows,
            COUNT(DISTINCT METER_CODE) AS meters
        FROM '{val_glob}'
        GROUP BY 1
        ORDER BY 1
    """).df().to_string(index=False))

    print("\n=== TEST FILE (2026-10) ===")
    print(con.sql(f"""
        SELECT COUNT(*) AS rows, COUNT(DISTINCT METER_CODE) AS meters, MIN(INTERVAL_END_TIME) AS min_ts, MAX(INTERVAL_END_TIME) AS max_ts
        FROM '{test_p}'
    """).df().to_string(index=False))

    print("\n=== MULTIPLYING FACTOR VERIFICATION (on 2026-06) ===")
    june_p = (root / "train" / "feeder_load_survey" / "2026-06.parquet").as_posix()
    print(con.sql(f"""
        SELECT
            m.multiplying_factor AS mf,
            COUNT(DISTINCT l.METER_CODE) AS meters,
            ROUND(MEDIAN(l."Int-kWh-I"), 3) AS med_raw_kwh,
            ROUND(MEDIAN(l."Int-kWh-I" * 4 / 1000.0), 5) AS med_unscaled_mw,
            ROUND(MEDIAN(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0), 3) AS med_scaled_mw,
            ROUND(MEDIAN((l.IR + l.IY + l.IB)/3.0), 3) AS med_i_sec,
            ROUND(MEDIAN((l.IR + l.IY + l.IB)/3.0 * m.multiplying_factor), 1) AS med_i_pri,
            ROUND(MEDIAN((l.VR + l.VY + l.VB)/3.0), 0) AS med_v_phase
        FROM '{june_p}' l
        JOIN '{master_p}' m USING (METER_CODE)
        WHERE l."Int-kWh-I" > 0 AND l.VR > 1000
        GROUP BY 1
        HAVING COUNT(DISTINCT l.METER_CODE) >= 5
        ORDER BY 1
    """).df().to_string(index=False))

    print("\n=== ZERO & ANOMALY TAXONOMY (on 2026-06) ===")
    print(con.sql(f"""
        SELECT
            CASE
                WHEN "Int-kWh-I" < 0 THEN 'negative_kwh'
                WHEN "Int-kWh-I" = 0 AND (VR + VY + VB) < 100 THEN 'zero_deenergized_or_dead'
                WHEN "Int-kWh-I" = 0 AND (VR + VY + VB) >= 100 THEN 'zero_energized_noload'
                WHEN "Int-kWh-I" > 0 AND (VR + VY + VB) < 100 THEN 'pos_kwh_zero_v'
                ELSE 'normal_pos'
            END AS state,
            COUNT(*) AS rows,
            ROUND(COUNT(*)*100.0 / SUM(COUNT(*)) OVER (), 2) AS pct
        FROM '{june_p}'
        GROUP BY 1
        ORDER BY rows DESC
    """).df().to_string(index=False))

    print("\n=== POWER CALCULATION SANITY CHECK (on 2026-06 sample) ===")
    print(con.sql(f"""
        SELECT
            ROUND(MEDIAN(ABS("Int-kVAh-I" - ((VR*IR + VY*IY + VB*IB) * 0.25 / 1000.0)) / NULLIF("Int-kVAh-I", 0))*100, 2) AS med_kvah_vs_vi_err_pct,
            ROUND(MEDIAN("Int-kWh-I" / NULLIF("Int-kVAh-I", 0)), 3) AS med_pf,
            ROUND(QUANTILE_CONT("Int-kWh-I" * m.multiplying_factor * 4 / 1000.0, 0.99), 2) AS p99_scaled_mw,
            ROUND(MAX("Int-kWh-I" * m.multiplying_factor * 4 / 1000.0), 2) AS max_scaled_mw
        FROM '{june_p}' l
        JOIN '{master_p}' m USING (METER_CODE)
        WHERE l."Int-kVAh-I" > 0.1 AND l.VR > 1000 AND l.IR > 0.01
    """).df().to_string(index=False))

    print("\n=== DUPLICATE CHECK (METER_CODE, INTERVAL_END_TIME) ===")
    print(con.sql("""
        SELECT COUNT(*) AS total_rows, COUNT(*) - COUNT(DISTINCT (METER_CODE, INTERVAL_END_TIME)) AS duplicate_rows
        FROM all_obs
    """).df().to_string(index=False))

    print("\n=== TOP METERS WITH COMPLETE COVERAGE IN TRAIN+VAL ===")
    print(con.sql(f"""
        WITH m_cov AS (
            SELECT
                l.METER_CODE,
                COUNT(*) AS obs_rows,
                COUNT(*) FILTER (WHERE l.INTERVAL_END_TIME >= TIMESTAMP '2026-08-01 00:15:00' AND l.INTERVAL_END_TIME <= TIMESTAMP '2026-09-01 00:00:00') AS aug_rows,
                AVG(CASE WHEN l."Int-kWh-I" = 0 THEN 1.0 ELSE 0.0 END) AS zero_frac,
                QUANTILE_CONT(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0, 0.99) AS p99_mw,
                MEDIAN(l."Int-kWh-I" * m.multiplying_factor * 4 / 1000.0) AS med_mw
            FROM all_obs l
            JOIN '{master_p}' m USING (METER_CODE)
            GROUP BY 1
        )
        SELECT m.circle, COUNT(*) AS active_meters,
            COUNT(*) FILTER (WHERE c.obs_rows >= 30000 AND c.aug_rows >= 2900 AND c.zero_frac < 0.05) AS clean_high_cov
        FROM m_cov c
        JOIN '{master_p}' m USING (METER_CODE)
        GROUP BY 1
        ORDER BY active_meters DESC
    """).df().to_string(index=False))


if __name__ == "__main__":
    main()
