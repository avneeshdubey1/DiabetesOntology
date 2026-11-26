"""
Layer 1 (Data): Raw CGM 14-Day Dataset Audit
Reads data/raw/CGM_14Day_Continued_Dataset-v2.xlsx (sheet: CGM_Data) in read-only mode,
validates timestamps, missing values, and outliers, computes glycemic, nutrition, and
medication baseline metrics, prints a formatted summary table, and exports JSON results
to outputs/results/01_audit_summary.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_PATH = PROJECT_ROOT / "data" / "raw" / "CGM_14Day_Continued_Dataset-v2.xlsx"
OUTPUT_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "01_audit_summary.json"

SHEET_NAME = "CGM_Data"

SESSION_LABELS = {
    "B": "Breakfast",
    "L": "Lunch",
    "E": "Evening Snack",
    "D": "Dinner",
}

DRUG_COLUMNS = [
    "Drug-1 - GLYNASE",
    "Drug-2 - METFORMIN",
    "Drug-3 - VILDA",
]


def run_audit() -> dict[str, Any]:
    if not RAW_DATA_PATH.exists():
        raise FileNotFoundError(f"Raw dataset not found: {RAW_DATA_PATH}")

    df = pd.read_excel(RAW_DATA_PATH, sheet_name=SHEET_NAME)

    # Parse Time column strictly
    parsed_time = pd.to_datetime(df["Time"], format="%Y/%m/%d %H:%M", errors="coerce")
    invalid_timestamps = int(parsed_time.isna().sum())
    df["Parsed_Time"] = parsed_time

    # Missing values audit per column
    missing_values = {col: int(df[col].isna().sum()) for col in df.columns if col != "Parsed_Time"}

    # Timestamp ordering & interval audit
    time_diffs_min = df["Parsed_Time"].diff().dropna().dt.total_seconds() / 60.0
    duplicate_timestamps = int(df["Parsed_Time"].duplicated().sum())
    non_15min_gaps = int((time_diffs_min != 15.0).sum())
    max_gap_minutes = float(time_diffs_min.max()) if len(time_diffs_min) else 0.0

    # Glucose statistics & glycemic thresholds
    glucose = df["Historic Glucose (mg/dL)"].dropna().astype(float)
    total_readings = int(len(glucose))

    g_min = float(glucose.min())
    g_max = float(glucose.max())
    g_mean = float(glucose.mean())
    g_median = float(glucose.median())
    g_std = float(glucose.std(ddof=1))

    # Glycemic ranges (ADA standard: TIR 70-180 inclusive, Hyper >180, Hypo <70)
    tir_mask = (glucose >= 70.0) & (glucose <= 180.0)
    hyper_mask = glucose > 180.0
    hypo_mask = glucose < 70.0

    tir_count = int(tir_mask.sum())
    hyper_count = int(hyper_mask.sum())
    hypo_count = int(hypo_mask.sum())

    tir_pct = round((tir_count / total_readings) * 100.0, 2)
    hyper_pct = round((hyper_count / total_readings) * 100.0, 2)
    hypo_pct = round((hypo_count / total_readings) * 100.0, 2)

    # Outlier detection (IQR method + clinical extreme thresholds <54 or >250 mg/dL)
    q1 = float(glucose.quantile(0.25))
    q3 = float(glucose.quantile(0.75))
    iqr = q3 - q1
    iqr_lower = q1 - 1.5 * iqr
    iqr_upper = q3 + 1.5 * iqr
    iqr_outliers = int(((glucose < iqr_lower) | (glucose > iqr_upper)).sum())
    level2_hypo_count = int((glucose < 54.0).sum())
    level2_hyper_count = int((glucose > 250.0).sum())

    # Date range
    start_dt = df["Parsed_Time"].min()
    end_dt = df["Parsed_Time"].max()
    duration_days = round((end_dt - start_dt).total_seconds() / 86400.0, 2)

    # Meal session audit
    meals_df = df[df["session"].notna()].copy()
    total_meals = int(len(meals_df))

    session_breakdown: dict[str, dict[str, Any]] = {}
    for code in ["B", "L", "E", "D"]:
        sub = meals_df[meals_df["session"] == code]
        session_breakdown[code] = {
            "label": SESSION_LABELS[code],
            "count": int(len(sub)),
            "avg_energy_kcal": round(float(sub["Total Energy (Kcal)"].mean()), 2) if len(sub) else 0.0,
            "avg_carbs_g": round(float(sub["Carbohydrates by difference_g"].mean()), 2) if len(sub) else 0.0,
            "avg_protein_g": round(float(sub["Protein_g"].mean()), 2) if len(sub) else 0.0,
            "avg_fat_g": round(float(sub["Total Fat_g"].mean()), 2) if len(sub) else 0.0,
            "avg_fiber_g": round(float(sub["Total Dietary Fibre_g"].mean()), 2) if len(sub) else 0.0,
        }

    overall_meal_averages = {
        "avg_energy_kcal": round(float(meals_df["Total Energy (Kcal)"].mean()), 2),
        "avg_carbs_g": round(float(meals_df["Carbohydrates by difference_g"].mean()), 2),
        "avg_protein_g": round(float(meals_df["Protein_g"].mean()), 2),
        "avg_fat_g": round(float(meals_df["Total Fat_g"].mean()), 2),
        "avg_fiber_g": round(float(meals_df["Total Dietary Fibre_g"].mean()), 2),
    }

    # Check if any non-meal rows have non-zero nutrients
    non_meal_df = df[df["session"].isna()]
    non_meal_nonzero_nutrients = int((non_meal_df["Total Energy (Kcal)"] > 0).sum())

    # Medication dose audit
    medication_audit: dict[str, dict[str, Any]] = {}
    for col in DRUG_COLUMNS:
        nonzero = df[df[col] > 0][col]
        medication_audit[col] = {
            "nonzero_dose_count": int(len(nonzero)),
            "unique_nonzero_doses_mg": [float(v) for v in sorted(nonzero.unique().tolist())],
            "total_dose_mg": float(nonzero.sum()),
        }

    summary: dict[str, Any] = {
        "dataset": {
            "file": str(RAW_DATA_PATH.relative_to(PROJECT_ROOT)).replace("\\", "/"),
            "sheet": SHEET_NAME,
            "total_rows": int(len(df)),
            "total_cgm_readings": total_readings,
            "date_range": {
                "start": start_dt.strftime("%Y-%m-%d %H:%M"),
                "end": end_dt.strftime("%Y-%m-%d %H:%M"),
                "duration_days": duration_days,
            },
        },
        "data_quality": {
            "invalid_timestamps": invalid_timestamps,
            "duplicate_timestamps": duplicate_timestamps,
            "non_15min_intervals": non_15min_gaps,
            "max_interval_minutes": round(max_gap_minutes, 2),
            "missing_values_by_column": missing_values,
            "non_meal_rows_with_nonzero_energy": non_meal_nonzero_nutrients,
            "glucose_outliers": {
                "iqr_bounds_mg_dl": [round(iqr_lower, 2), round(iqr_upper, 2)],
                "iqr_outlier_count": iqr_outliers,
                "level2_hypo_lt_54_count": level2_hypo_count,
                "level2_hyper_gt_250_count": level2_hyper_count,
            },
        },
        "glucose_metrics_mg_dl": {
            "min": round(g_min, 2),
            "max": round(g_max, 2),
            "mean": round(g_mean, 2),
            "median": round(g_median, 2),
            "std_dev": round(g_std, 2),
            "time_in_range_70_180": {"count": tir_count, "percent": tir_pct},
            "hyperglycemia_gt_180": {"count": hyper_count, "percent": hyper_pct},
            "hypoglycemia_lt_70": {"count": hypo_count, "percent": hypo_pct},
        },
        "meal_sessions": {
            "total_meals": total_meals,
            "overall_averages": overall_meal_averages,
            "by_session": session_breakdown,
        },
        "medications": medication_audit,
    }

    OUTPUT_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_JSON_PATH.open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    return summary


def print_summary(summary: dict[str, Any]) -> None:
    ds = summary["dataset"]
    dq = summary["data_quality"]
    gm = summary["glucose_metrics_mg_dl"]
    ms = summary["meal_sessions"]
    meds = summary["medications"]

    sep = "=" * 72
    sub_sep = "-" * 72

    print(sep)
    print("  LAYER 1 (DATA) AUDIT SUMMARY — 14-DAY CGM DATASET")
    print(sep)
    print(f"  Source File         : {ds['file']} (Sheet: {ds['sheet']})")
    print(f"  Total CGM Readings  : {ds['total_cgm_readings']:,}")
    print(f"  Date Range          : {ds['date_range']['start']} to {ds['date_range']['end']} ({ds['date_range']['duration_days']} days)")
    print(f"  Invalid Timestamps  : {dq['invalid_timestamps']} | Duplicates: {dq['duplicate_timestamps']}")
    print(f"  Non-15min Intervals : {dq['non_15min_intervals']} (Max gap: {dq['max_interval_minutes']} min)")

    print(sub_sep)
    print("  GLUCOSE STATISTICS (mg/dL)")
    print(sub_sep)
    print(f"  {'Metric':<32} {'Value':>14} {'Count / Notes':>20}")
    print(f"  {'-'*32} {'-'*14} {'-'*20}")
    print(f"  {'Min Glucose':<32} {gm['min']:>14.2f}")
    print(f"  {'Max Glucose':<32} {gm['max']:>14.2f}")
    print(f"  {'Mean Glucose':<32} {gm['mean']:>14.2f} {'SD = ' + str(gm['std_dev']):>20}")
    print(f"  {'Median Glucose':<32} {gm['median']:>14.2f}")
    print(f"  {'Time-in-Range (70-180 mg/dL)':<32} {gm['time_in_range_70_180']['percent']:>13.2f}% {gm['time_in_range_70_180']['count']:>14,} rows")
    print(f"  {'Hyperglycemia (>180 mg/dL)':<32} {gm['hyperglycemia_gt_180']['percent']:>13.2f}% {gm['hyperglycemia_gt_180']['count']:>14,} rows")
    print(f"  {'Hypoglycemia (<70 mg/dL)':<32} {gm['hypoglycemia_lt_70']['percent']:>13.2f}% {gm['hypoglycemia_lt_70']['count']:>14,} rows")
    out = dq["glucose_outliers"]
    print(f"  {'IQR Outliers ' + str(out['iqr_bounds_mg_dl']):<32} {out['iqr_outlier_count']:>14,} {'<54: ' + str(out['level2_hypo_lt_54_count']) + ', >250: ' + str(out['level2_hyper_gt_250_count']):>20}")

    print(sub_sep)
    print(f"  MEAL SESSIONS (Total: {ms['total_meals']})")
    print(sub_sep)
    print(f"  {'Session':<18} {'Count':>7} {'Avg Carbs (g)':>15} {'Avg Fiber (g)':>15} {'Avg Kcal':>11}")
    print(f"  {'-'*18} {'-'*7} {'-'*15} {'-'*15} {'-'*11}")
    for code in ["B", "L", "E", "D"]:
        s = ms["by_session"][code]
        name = f"{code} ({s['label']})"
        print(f"  {name:<18} {s['count']:>7} {s['avg_carbs_g']:>15.2f} {s['avg_fiber_g']:>15.2f} {s['avg_energy_kcal']:>11.2f}")
    oa = ms["overall_averages"]
    print(f"  {'-'*18} {'-'*7} {'-'*15} {'-'*15} {'-'*11}")
    print(f"  {'OVERALL AVG':<18} {ms['total_meals']:>7} {oa['avg_carbs_g']:>15.2f} {oa['avg_fiber_g']:>15.2f} {oa['avg_energy_kcal']:>11.2f}")

    print(sub_sep)
    print("  MEDICATION DOSES (Non-Zero Administrations)")
    print(sub_sep)
    print(f"  {'Medication Column':<26} {'Dose Count':>12} {'Dose Values (mg)':>18} {'Total (mg)':>12}")
    print(f"  {'-'*26} {'-'*12} {'-'*18} {'-'*12}")
    for col, info in meds.items():
        doses_str = ", ".join(str(int(v) if v.is_integer() else v) for v in info["unique_nonzero_doses_mg"])
        print(f"  {col:<26} {info['nonzero_dose_count']:>12} {doses_str:>18} {info['total_dose_mg']:>12.1f}")

    print(sub_sep)
    missing_nonzero = {k: v for k, v in dq["missing_values_by_column"].items() if v > 0}
    print(f"  Columns with Missing Values: {missing_nonzero if missing_nonzero else 'None'}")
    print(f"  Saved Audit JSON           : {OUTPUT_JSON_PATH.relative_to(PROJECT_ROOT)}")
    print(sep)


if __name__ == "__main__":
    audit_summary = run_audit()
    print_summary(audit_summary)
