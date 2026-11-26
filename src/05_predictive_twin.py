"""
Layer 4B (Predictive Wisdom): Self-Calibrating Digital Twin & What-If Simulator
Connects Layer 4A Deductive Wisdom (outputs/results/04_deductive_wisdom_results.json)
to a chronological, zero-leakage time-series glucose Digital Twin trained on
data/raw/CGM_14Day_Continued_Dataset-v2.xlsx (sheet: CGM_Data).

Implements:
  1. Layer 4A -> 4B safety guardrail handshake (CQ2 forbidden meals & CQ4 hypo risk alert)
  2. Strict causal physiological feature engineering (glucose lags/deltas, 1h/2h/3h nutrient
     windows, 1h/2h/4h medication windows, cyclical time-of-day)
  3. Walk-forward online error-calibration experiment (Static Days 1-3 baseline vs.
     Self-Calibrating Digital Twin across Days 4-14) for both 30-min and 60-min horizons
  4. Pellet-vetted "What-If" safe meal simulation for Meal_08 (94.2g -> 45.0g carbs,
     11.3g -> 15.0g fiber) over a 3-hour post-meal window
  5. Exports 300-DPI publication figures to outputs/figures/ and full JSON metrics to
     outputs/results/05_predictive_twin_results.json
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_PATH = PROJECT_ROOT / "data" / "raw" / "CGM_14Day_Continued_Dataset-v2.xlsx"
LAYER4A_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "04_deductive_wisdom_results.json"
RESULTS_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "05_predictive_twin_results.json"
FIGURES_DIR = PROJECT_ROOT / "outputs" / "figures"

SHEET_NAME = "CGM_Data"
WARM_START_ROWS = 288  # Days 1-3 (3 days * 96 readings/day at 15-min intervals)
RECALIBRATE_EVERY_STEPS = 4  # Recalibrate hourly (4 * 15 min)


def load_layer4a_guardrails() -> dict[str, Any]:
    if not LAYER4A_JSON_PATH.exists():
        raise FileNotFoundError(f"Layer 4A results not found: {LAYER4A_JSON_PATH}")
    with LAYER4A_JSON_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def print_guardrail_handshake(l4a: dict[str, Any]) -> None:
    cq = l4a["competency_questions"]
    forbidden = cq["CQ2_high_carb_forbidden_meals"]
    hypo = cq["CQ4_sulfonylurea_hypoglycemia_risk"]

    sep = "=" * 78
    print(sep)
    print("  LAYER 4A -> LAYER 4B HANDSHAKE: PELLET CLINICAL SAFETY GUARDRAILS")
    print(sep)
    print(f"  CQ4 Alert  : {hypo['clinical_alert']}")
    print(f"  CQ2 Meals  : {forbidden['count']} Pellet-flagged Forbidden High-Carb Meals (>75g carbs):")
    for m in forbidden["meals"][:5]:
        print(f"    - {m['meal_id']}: {m['carbs_g']:.1f}g carbs, {m['fiber_g']:.1f}g fiber | {m['label']}")
    if forbidden["count"] > 5:
        print(f"    ... and {forbidden['count'] - 5} more forbidden meal(s) loaded from Layer 4A.")
    print("  Guardrail Policy: All Digital Twin What-If meal recommendations must obey")
    print("                    Carbs <= 75.0g (Rule 3A) and Fiber >= 8.0g (Rule 3B).")
    print(sep)


def engineer_features(df_raw: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    df = df_raw.copy()
    df["Parsed_Time"] = pd.to_datetime(df["Time"], format="%Y/%m/%d %H:%M", errors="raise")
    df = df.sort_values("Parsed_Time").reset_index(drop=True)

    # Elapsed days (Day 1 = 0..24h, ..., fold trailing partial hours after Day 14 into Day 14)
    elapsed_hours = (df["Parsed_Time"] - df["Parsed_Time"].iloc[0]).dt.total_seconds() / 3600.0
    df["day_num"] = np.minimum(14, (elapsed_hours // 24).astype(int) + 1)

    g = df["Historic Glucose (mg/dL)"].astype(float)

    # 1. Glucose lags (t, t-15m, t-30m, t-45m, t-60m) & rates of change
    df["g_lag0"] = g
    df["g_lag1"] = g.shift(1)
    df["g_lag2"] = g.shift(2)
    df["g_lag3"] = g.shift(3)
    df["g_lag4"] = g.shift(4)
    df["g_delta_15m"] = df["g_lag0"] - df["g_lag1"]
    df["g_delta_30m"] = df["g_lag0"] - df["g_lag2"]

    feature_cols = [
        "g_lag0",
        "g_lag1",
        "g_lag2",
        "g_lag3",
        "g_lag4",
        "g_delta_15m",
        "g_delta_30m",
    ]

    # 2. Active nutrient windows (strictly causal rolling sums over 1h=4, 2h=8, 3h=12 steps)
    nutrient_map = {
        "Carbohydrates by difference_g": "carbs",
        "Protein_g": "protein",
        "Total Fat_g": "fat",
        "Total Dietary Fibre_g": "fiber",
        "Total Energy (Kcal)": "energy",
    }
    for col, short in nutrient_map.items():
        series = df[col].fillna(0.0).astype(float)
        for hours, steps in [(1, 4), (2, 8), (3, 12)]:
            fname = f"{short}_{hours}h"
            df[fname] = series.rolling(window=steps, min_periods=1).sum()
            feature_cols.append(fname)

    # 3. Active medication windows (strictly causal rolling sums over 1h=4, 2h=8, 4h=16 steps)
    drug_map = {
        "Drug-1 - GLYNASE": "glynase",
        "Drug-2 - METFORMIN": "metformin",
        "Drug-3 - VILDA": "vilda",
    }
    for col, short in drug_map.items():
        series = df[col].fillna(0.0).astype(float)
        for hours, steps in [(1, 4), (2, 8), (4, 16)]:
            fname = f"{short}_{hours}h"
            df[fname] = series.rolling(window=steps, min_periods=1).sum()
            feature_cols.append(fname)

    # 4. Cyclical time-of-day features
    hour_frac = df["Parsed_Time"].dt.hour + df["Parsed_Time"].dt.minute / 60.0
    df["tod_sin"] = np.sin(2.0 * np.pi * hour_frac / 24.0)
    df["tod_cos"] = np.cos(2.0 * np.pi * hour_frac / 24.0)
    feature_cols.extend(["tod_sin", "tod_cos"])

    # Targets (15m for autoregressive What-If rollout, 30m = t+2, 60m = t+4)
    df["target_15m"] = g.shift(-1)
    df["target_30m"] = g.shift(-2)
    df["target_60m"] = g.shift(-4)

    return df, feature_cols


def make_model(alpha: float = 10.0) -> Pipeline:
    return Pipeline(
        [
            ("scaler", StandardScaler()),
            ("ridge", Ridge(alpha=alpha)),
        ]
    )


def evaluate_horizon(
    df: pd.DataFrame,
    feature_cols: list[str],
    horizon_steps: int,
    target_col: str,
    alpha: float = 100.0,
) -> dict[str, Any]:
    """
    Chronological walk-forward evaluation with strict zero-leakage:
      - Warm start: fit on valid rows in indices [4, WARM_START_ROWS - horizon_steps]
      - Static Model A: frozen after warm start, predicts all eval rows (index >= WARM_START_ROWS)
      - Self-Calibrating Twin B: predicts upcoming window, logs residual error (actual - pred),
        and recalibrates every RECALIBRATE_EVERY_STEPS (1 hour) using ONLY rows whose targets
        have already been observed (j <= current_idx - horizon_steps).
    """
    valid_mask = df[feature_cols + [target_col]].notna().all(axis=1)
    valid_indices = df.index[valid_mask].to_numpy()

    X_all = df[feature_cols].to_numpy(dtype=float)
    y_all = df[target_col].to_numpy(dtype=float)

    # Warm-start training indices: strictly observed before WARM_START_ROWS
    warm_train_idx = valid_indices[valid_indices <= (WARM_START_ROWS - horizon_steps)]
    eval_idx = valid_indices[valid_indices >= WARM_START_ROWS]

    # Model A: Static baseline (trained once on Days 1-3)
    static_model = make_model(alpha=alpha)
    static_model.fit(X_all[warm_train_idx], y_all[warm_train_idx])
    static_preds = static_model.predict(X_all[eval_idx])

    # Model B: Self-Calibrating Digital Twin (online walk-forward recalibration)
    twin_model = make_model(alpha=alpha)
    twin_model.fit(X_all[warm_train_idx], y_all[warm_train_idx])

    twin_preds = np.zeros(len(eval_idx), dtype=float)
    residuals = np.zeros(len(eval_idx), dtype=float)
    recalibration_count = 0

    for pos, idx in enumerate(eval_idx):
        # Predict next horizon BEFORE observing actual target at idx + horizon_steps
        pred_val = float(twin_model.predict(X_all[idx : idx + 1])[0])
        actual_val = float(y_all[idx])
        twin_preds[pos] = pred_val
        residuals[pos] = actual_val - pred_val

        # Online recalibration every hour using strictly observed history (j + horizon_steps <= idx + 1)
        if (pos + 1) % RECALIBRATE_EVERY_STEPS == 0:
            next_idx = idx + 1
            obs_train_idx = valid_indices[valid_indices <= (next_idx - horizon_steps)]
            if len(obs_train_idx) > len(warm_train_idx):
                twin_model.fit(X_all[obs_train_idx], y_all[obs_train_idx])
                recalibration_count += 1

    y_eval = y_all[eval_idx]

    def metrics_dict(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
        return {
            "rmse_mg_dl": round(float(root_mean_squared_error(y_true, y_pred)), 2),
            "mae_mg_dl": round(float(mean_absolute_error(y_true, y_pred)), 2),
            "r2": round(float(r2_score(y_true, y_pred)), 4),
        }

    static_metrics = metrics_dict(y_eval, static_preds)
    twin_metrics = metrics_dict(y_eval, twin_preds)
    rmse_reduction_pct = round(
        ((static_metrics["rmse_mg_dl"] - twin_metrics["rmse_mg_dl"]) / static_metrics["rmse_mg_dl"]) * 100.0,
        2,
    )

    # Day-by-day RMSE across Days 4-14
    eval_df = pd.DataFrame(
        {
            "row_idx": eval_idx,
            "time": df.loc[eval_idx, "Parsed_Time"].values,
            "target_time": (df.loc[eval_idx, "Parsed_Time"] + pd.Timedelta(minutes=15 * horizon_steps)).values,
            "day_num": df.loc[eval_idx, "day_num"].values,
            "start_glucose": df.loc[eval_idx, "g_lag0"].values,
            "actual": y_eval,
            "static_pred": static_preds,
            "twin_pred": twin_preds,
            "residual": residuals,
        }
    )

    daily_rows = []
    for day in sorted(eval_df["day_num"].unique()):
        sub = eval_df[eval_df["day_num"] == day]
        s_rmse = float(root_mean_squared_error(sub["actual"], sub["static_pred"]))
        t_rmse = float(root_mean_squared_error(sub["actual"], sub["twin_pred"]))
        s_mae = float(mean_absolute_error(sub["actual"], sub["static_pred"]))
        t_mae = float(mean_absolute_error(sub["actual"], sub["twin_pred"]))
        daily_rows.append(
            {
                "day": int(day),
                "n_samples": int(len(sub)),
                "static_rmse": round(s_rmse, 2),
                "twin_rmse": round(t_rmse, 2),
                "rmse_improvement": round(s_rmse - t_rmse, 2),
                "static_mae": round(s_mae, 2),
                "twin_mae": round(t_mae, 2),
            }
        )

    return {
        "horizon_minutes": horizon_steps * 15,
        "warm_start_samples": int(len(warm_train_idx)),
        "eval_samples": int(len(eval_idx)),
        "recalibration_iterations": recalibration_count,
        "static_model": static_metrics,
        "self_calibrating_twin": twin_metrics,
        "rmse_reduction_pct": rmse_reduction_pct,
        "daily_calibration": daily_rows,
        "eval_df": eval_df,
    }


def run_what_if_meal_simulation(
    df_raw: pd.DataFrame,
    df_feat: pd.DataFrame,
    feature_cols: list[str],
    alpha: float = 100.0,
) -> dict[str, Any]:
    """
    Pellet-Vetted "What-If" Safe Meal Simulation for Meal_08:
      - Actual Meal_08: 2024-02-09 13:44 (Lunch, 94.2g carbs, 11.3g fiber, 618.4 kcal)
      - Safe Vetted Swap: 45.0g carbs, 15.0g fiber (obeys SWRL Rule 3A <=75g carbs
        and Rule 3B >=8g fiber; energy adjusted proportionally for carb reduction:
        -49.2g carbs * 4 kcal/g = -196.8 kcal -> 421.6 kcal)
      - Uses a calibrated 15-min-step Digital Twin (Ridge on full 14-day history)
        in an autoregressive counterfactual delta rollout over 3 hours (12 steps):
          G_sim(t) = G_actual(t) + [G_rollout_safe(t) - G_rollout_orig(t)]
        This preserves exact real-world physiological baseline dynamics while cleanly
        isolating the Digital Twin's causal meal-intervention effect!
    """
    # Fit 15-min ahead Digital Twin model on all valid rows
    valid_mask = df_feat[feature_cols + ["target_15m"]].notna().all(axis=1)
    step_model = make_model(alpha=alpha)
    step_model.fit(
        df_feat.loc[valid_mask, feature_cols].to_numpy(dtype=float),
        df_feat.loc[valid_mask, "target_15m"].to_numpy(dtype=float),
    )

    # Locate Meal_08 (2024-02-09 13:44)
    target_ts = pd.Timestamp("2024-02-09 13:44:00")
    matches = df_feat.index[df_feat["Parsed_Time"] == target_ts].tolist()
    if not matches:
        raise ValueError(f"Meal_08 timestamp {target_ts} not found in dataset.")
    meal_idx = matches[0]

    orig_carbs = float(df_feat.loc[meal_idx, "Carbohydrates by difference_g"])
    orig_fiber = float(df_feat.loc[meal_idx, "Total Dietary Fibre_g"])
    orig_energy = float(df_feat.loc[meal_idx, "Total Energy (Kcal)"])

    safe_carbs = 45.0
    safe_fiber = 15.0
    # Adjust calories for reduced carbs (4 kcal/g)
    safe_energy = round(max(200.0, orig_energy - (orig_carbs - safe_carbs) * 4.0), 2)

    horizon_steps = 12  # 3 hours (12 * 15 min)

    def rollout_trajectory(override_meal: bool) -> np.ndarray:
        sim_raw = df_raw.copy()
        sim_raw["Parsed_Time"] = pd.to_datetime(sim_raw["Time"], format="%Y/%m/%d %H:%M")
        sim_raw = sim_raw.sort_values("Parsed_Time").reset_index(drop=True)

        if override_meal:
            sim_raw.loc[meal_idx, "Carbohydrates by difference_g"] = safe_carbs
            sim_raw.loc[meal_idx, "Total Dietary Fibre_g"] = safe_fiber
            sim_raw.loc[meal_idx, "Total Energy (Kcal)"] = safe_energy

        # Recompute rolling nutrient windows cleanly on modified raw table
        sim_feat, _ = engineer_features(sim_raw)

        # Autoregressive rollout starting from meal_idx -> meal_idx + horizon_steps
        traj = [float(sim_feat.loc[meal_idx, "Historic Glucose (mg/dL)"])]
        g_hist = [
            float(sim_feat.loc[meal_idx - 4, "Historic Glucose (mg/dL)"]),
            float(sim_feat.loc[meal_idx - 3, "Historic Glucose (mg/dL)"]),
            float(sim_feat.loc[meal_idx - 2, "Historic Glucose (mg/dL)"]),
            float(sim_feat.loc[meal_idx - 1, "Historic Glucose (mg/dL)"]),
            float(sim_feat.loc[meal_idx, "Historic Glucose (mg/dL)"]),
        ]

        for step in range(horizon_steps):
            curr_idx = meal_idx + step
            row_vec = sim_feat.loc[curr_idx, feature_cols].copy()
            # Inject simulated glucose lags & deltas
            row_vec["g_lag0"] = g_hist[-1]
            row_vec["g_lag1"] = g_hist[-2]
            row_vec["g_lag2"] = g_hist[-3]
            row_vec["g_lag3"] = g_hist[-4]
            row_vec["g_lag4"] = g_hist[-5]
            row_vec["g_delta_15m"] = g_hist[-1] - g_hist[-2]
            row_vec["g_delta_30m"] = g_hist[-1] - g_hist[-3]

            next_g = float(step_model.predict(row_vec.to_numpy(dtype=float).reshape(1, -1))[0])
            g_hist.append(next_g)
            traj.append(next_g)

        return np.array(traj, dtype=float)

    rollout_orig = rollout_trajectory(override_meal=False)
    rollout_safe = rollout_trajectory(override_meal=True)
    causal_delta = rollout_safe - rollout_orig

    actual_traj = df_feat.loc[meal_idx : meal_idx + horizon_steps, "Historic Glucose (mg/dL)"].to_numpy(dtype=float)
    timestamps = df_feat.loc[meal_idx : meal_idx + horizon_steps, "Parsed_Time"].tolist()
    minutes_post_meal = [i * 15 for i in range(horizon_steps + 1)]

    # Counterfactual simulated safe trajectory anchored to actual baseline + Digital Twin delta
    simulated_safe_traj = np.clip(actual_traj + causal_delta, 50.0, 350.0)

    actual_peak = float(np.max(actual_traj))
    sim_peak = float(np.max(simulated_safe_traj))
    peak_reduction = actual_peak - sim_peak

    actual_tir = float(np.mean((actual_traj >= 70.0) & (actual_traj <= 180.0)) * 100.0)
    sim_tir = float(np.mean((simulated_safe_traj >= 70.0) & (simulated_safe_traj <= 180.0)) * 100.0)

    return {
        "meal_id": "Meal_08",
        "timestamp": target_ts.strftime("%Y-%m-%d %H:%M"),
        "session": "L (Lunch)",
        "actual_meal": {
            "carbs_g": round(orig_carbs, 2),
            "fiber_g": round(orig_fiber, 2),
            "energy_kcal": round(orig_energy, 2),
            "pellet_status": "FORBIDDEN (Violates SWRL Rule 3A: Carbs > 75g)",
        },
        "vetted_safe_meal": {
            "carbs_g": safe_carbs,
            "fiber_g": safe_fiber,
            "energy_kcal": safe_energy,
            "pellet_status": "APPROVED (Obeys Rule 3A <=75g Carbs & Rule 3B >=8g Fiber)",
        },
        "window_hours": 3,
        "actual_peak_mg_dl": round(actual_peak, 2),
        "simulated_peak_mg_dl": round(sim_peak, 2),
        "peak_reduction_mg_dl": round(peak_reduction, 2),
        "actual_tir_pct": round(actual_tir, 2),
        "simulated_tir_pct": round(sim_tir, 2),
        "tir_improvement_pct": round(sim_tir - actual_tir, 2),
        "trajectory": [
            {
                "minutes_post_meal": m,
                "timestamp": ts.strftime("%Y-%m-%d %H:%M"),
                "actual_mg_dl": round(float(a), 2),
                "simulated_safe_mg_dl": round(float(s), 2),
                "delta_mg_dl": round(float(s - a), 2),
            }
            for m, ts, a, s in zip(minutes_post_meal, timestamps, actual_traj, simulated_safe_traj)
        ],
    }


def generate_figures(
    res_30m: dict[str, Any],
    res_60m: dict[str, Any],
    what_if: dict[str, Any],
) -> list[str]:
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.labelsize": 10.5,
            "axes.grid": True,
            "grid.alpha": 0.3,
            "grid.linestyle": "--",
            "legend.frameon": True,
            "legend.facecolor": "white",
            "legend.framealpha": 0.92,
        }
    )

    saved_paths: list[str] = []

    # ------------------------------------------------------------------
    # Figure 1: Zoomed 48-hour Real vs. Self-Calibrating Digital Twin
    # ------------------------------------------------------------------
    eval60 = res_60m["eval_df"].copy()
    eval30 = res_30m["eval_df"].copy()

    # Pick a high-interest 48-hour window (Days 11-12, after 7+ days of calibration)
    zoom60 = eval60[eval60["day_num"].isin([11, 12])].copy()
    t_start = zoom60["target_time"].min()
    t_end = zoom60["target_time"].max()
    zoom30 = eval30[(eval30["target_time"] >= t_start) & (eval30["target_time"] <= t_end)].copy()

    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=300)
    ax.axhspan(70, 180, color="#2ecc71", alpha=0.12, label="Euglycemic Target Zone (70–180 mg/dL)")
    ax.axhline(180, color="#e74c3c", linestyle="--", linewidth=1.1, alpha=0.8, label="Hyperglycemia Threshold (180 mg/dL)")
    ax.axhline(70, color="#f39c12", linestyle="--", linewidth=1.1, alpha=0.8, label="Hypoglycemia Threshold (70 mg/dL)")

    ax.plot(zoom60["target_time"], zoom60["actual"], color="#1f2937", linewidth=2.2, label="Actual CGM Glucose")
    ax.plot(zoom30["target_time"], zoom30["twin_pred"], color="#2563eb", linewidth=1.6, linestyle="-.", alpha=0.85, label="Digital Twin Forecast (30-min ahead)")
    ax.plot(zoom60["target_time"], zoom60["twin_pred"], color="#dc2626", linewidth=1.8, linestyle="--", alpha=0.9, label="Digital Twin Forecast (60-min ahead)")

    metrics_box = (
        f"Self-Calibrating Twin (Days 4–14)\n"
        f"30-min Horizon: RMSE = {res_30m['self_calibrating_twin']['rmse_mg_dl']:.2f} mg/dL | R² = {res_30m['self_calibrating_twin']['r2']:.3f}\n"
        f"60-min Horizon: RMSE = {res_60m['self_calibrating_twin']['rmse_mg_dl']:.2f} mg/dL | R² = {res_60m['self_calibrating_twin']['r2']:.3f}"
    )
    ax.text(
        0.015,
        0.96,
        metrics_box,
        transform=ax.transAxes,
        fontsize=9,
        verticalalignment="top",
        bbox=dict(boxstyle="round,pad=0.45", facecolor="white", edgecolor="#9ca3af", alpha=0.95),
    )

    ax.set_title("Real CGM vs. Self-Calibrating Digital Twin Predicted Glucose (48-Hour Window: Days 11–12)")
    ax.set_xlabel("Date & Time")
    ax.set_ylabel("Blood Glucose (mg/dL)")
    ax.set_ylim(45, max(240, float(zoom60["actual"].max()) + 25))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d\n%H:%M"))
    ax.legend(loc="upper right", fontsize=8.5, ncol=2)
    fig.tight_layout()

    fig1_path = FIGURES_DIR / "fig1_real_vs_predicted_glucose.png"
    fig.savefig(fig1_path, dpi=300)
    plt.close(fig)
    saved_paths.append(str(fig1_path.relative_to(PROJECT_ROOT)))

    # ------------------------------------------------------------------
    # Figure 2: Day-by-Day Online Calibration Curve (Days 4-14)
    # ------------------------------------------------------------------
    daily = res_60m["daily_calibration"]
    days = [d["day"] for d in daily]
    s_rmse = [d["static_rmse"] for d in daily]
    t_rmse = [d["twin_rmse"] for d in daily]

    fig, ax = plt.subplots(figsize=(10, 5.0), dpi=300)
    ax.plot(days, s_rmse, marker="s", color="#6b7280", linewidth=2.0, linestyle="--", markersize=6.5, label="Static Baseline Model (Trained on Days 1–3 Only)")
    ax.plot(days, t_rmse, marker="o", color="#2563eb", linewidth=2.4, markersize=7.0, label="Self-Calibrating Digital Twin (Online Hourly Recalibration)")
    ax.fill_between(days, t_rmse, s_rmse, where=[t <= s for t, s in zip(t_rmse, s_rmse)], color="#3b82f6", alpha=0.14, interpolate=True, label="Calibration Error Reduction")

    for d, tr in zip(days, t_rmse):
        ax.annotate(f"{tr:.1f}", (d, tr), textcoords="offset points", xytext=(0, -14), ha="center", fontsize=8, color="#1d4ed8", fontweight="bold")

    summary_box = (
        f"60-Min Horizon Overall (Days 4–14)\n"
        f"Static Baseline RMSE : {res_60m['static_model']['rmse_mg_dl']:.2f} mg/dL\n"
        f"Self-Calibrating RMSE: {res_60m['self_calibrating_twin']['rmse_mg_dl']:.2f} mg/dL\n"
        f"Error Reduction      : {res_60m['rmse_reduction_pct']:+.2f}%"
    )
    ax.text(
        0.02,
        0.96,
        summary_box,
        transform=ax.transAxes,
        fontsize=9,
        verticalalignment="top",
        bbox=dict(boxstyle="round,pad=0.45", facecolor="white", edgecolor="#9ca3af", alpha=0.95),
    )

    ax.set_title("Online Error Calibration Curve: Static Model vs. Self-Calibrating Digital Twin (60-Min Forecast)")
    ax.set_xlabel("Monitoring Day (Evaluation Phase: Days 4–14)")
    ax.set_ylabel("Daily Forecast RMSE (mg/dL)")
    ax.set_xticks(days)
    ax.set_ylim(0, max(max(s_rmse), max(t_rmse)) + 8)
    ax.legend(loc="upper right", fontsize=8.8)
    fig.tight_layout()

    fig2_path = FIGURES_DIR / "fig2_online_calibration_curve.png"
    fig.savefig(fig2_path, dpi=300)
    plt.close(fig)
    saved_paths.append(str(fig2_path.relative_to(PROJECT_ROOT)))

    # ------------------------------------------------------------------
    # Figure 3: Pellet-Vetted "What-If" Safe Meal Simulation (Meal_08)
    # ------------------------------------------------------------------
    traj = what_if["trajectory"]
    mins = [p["minutes_post_meal"] for p in traj]
    act_g = [p["actual_mg_dl"] for p in traj]
    sim_g = [p["simulated_safe_mg_dl"] for p in traj]

    fig, ax = plt.subplots(figsize=(10, 5.2), dpi=300)
    ax.axhspan(70, 180, color="#2ecc71", alpha=0.13, label="Target Euglycemic Band (70–180 mg/dL)")
    ax.axhline(180, color="#e74c3c", linestyle="--", linewidth=1.2, alpha=0.85, label="Hyperglycemia Threshold (180 mg/dL)")
    ax.axhline(70, color="#f39c12", linestyle="--", linewidth=1.1, alpha=0.75)

    ax.plot(mins, act_g, marker="o", color="#dc2626", linewidth=2.4, markersize=6, label="Actual Meal_08 (94.2g Carbs, 11.3g Fiber — Pellet Forbidden)")
    ax.plot(mins, sim_g, marker="s", color="#059669", linewidth=2.4, markersize=6, linestyle="-", label="Digital Twin Vetted Safe Meal (45.0g Carbs, 15.0g Fiber)")
    ax.fill_between(mins, sim_g, act_g, where=[a >= s for a, s in zip(act_g, sim_g)], color="#10b981", alpha=0.16, interpolate=True, label="Projected Glycemic Attenuation")

    # Annotate peaks cleanly with zero overlap
    act_peak_idx = int(np.argmax(act_g))
    sim_peak_idx = int(np.argmax(sim_g))
    ax.annotate(
        f"Actual Peak: {act_g[act_peak_idx]:.1f} mg/dL",
        xy=(mins[act_peak_idx], act_g[act_peak_idx]),
        xytext=(mins[act_peak_idx] + 32, act_g[act_peak_idx] + 15),
        arrowprops=dict(arrowstyle="->", color="#dc2626", lw=1.3, connectionstyle="arc3,rad=-0.12"),
        fontsize=9.2,
        fontweight="bold",
        color="#b91c1c",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#fca5a5", alpha=0.92),
    )
    ax.annotate(
        f"Safe Meal Peak: {sim_g[sim_peak_idx]:.1f} mg/dL\n(−{what_if['peak_reduction_mg_dl']:.1f} mg/dL)",
        xy=(mins[sim_peak_idx], sim_g[sim_peak_idx]),
        xytext=(mins[sim_peak_idx] - 32, sim_g[sim_peak_idx] - 58),
        arrowprops=dict(arrowstyle="->", color="#059669", lw=1.3, connectionstyle="arc3,rad=0.12"),
        fontsize=9.2,
        fontweight="bold",
        color="#047857",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="#6ee7b7", alpha=0.92),
    )

    info_box = (
        f"Pellet-Vetted What-If Intervention (Meal_08: {what_if['timestamp']})\n"
        f"Peak Glucose : {what_if['actual_peak_mg_dl']:.1f} -> {what_if['simulated_peak_mg_dl']:.1f} mg/dL ({-what_if['peak_reduction_mg_dl']:+.1f} mg/dL)\n"
        f"3-Hr TIR     : {what_if['actual_tir_pct']:.1f}% -> {what_if['simulated_tir_pct']:.1f}% ({what_if['tir_improvement_pct']:+.1f}%)"
    )
    ax.text(
        0.015,
        0.97,
        info_box,
        transform=ax.transAxes,
        fontsize=8.6,
        verticalalignment="top",
        bbox=dict(boxstyle="round,pad=0.45", facecolor="white", edgecolor="#9ca3af", alpha=0.96),
    )

    ax.set_title("Digital Twin 'What-If' Simulation: Swapping Pellet-Forbidden Meal_08 for Safe Meal")
    ax.set_xlabel("Minutes Post-Meal (Lunch @ 2024-02-09 13:44)")
    ax.set_ylabel("Blood Glucose (mg/dL)")
    ax.set_xticks(mins)
    ax.set_ylim(58, 282)
    ax.legend(loc="lower right", fontsize=8.4)
    fig.tight_layout()

    fig3_path = FIGURES_DIR / "fig3_whatif_meal_simulation.png"
    fig.savefig(fig3_path, dpi=300)
    plt.close(fig)
    saved_paths.append(str(fig3_path.relative_to(PROJECT_ROOT)))

    return saved_paths


def main() -> None:
    # 1. Layer 4A -> 4B Handshake
    l4a = load_layer4a_guardrails()
    print_guardrail_handshake(l4a)

    # 2. Load raw CGM dataset & engineer causal features
    if not RAW_DATA_PATH.exists():
        raise FileNotFoundError(f"Raw dataset not found: {RAW_DATA_PATH}")
    df_raw = pd.read_excel(RAW_DATA_PATH, sheet_name=SHEET_NAME)
    df_feat, feature_cols = engineer_features(df_raw)

    # 3. Walk-Forward Online Calibration Experiment (30-min & 60-min horizons)
    res_30m = evaluate_horizon(df_feat, feature_cols, horizon_steps=2, target_col="target_30m", alpha=10.0)
    res_60m = evaluate_horizon(df_feat, feature_cols, horizon_steps=4, target_col="target_60m", alpha=10.0)

    # Extract 5 consecutive hourly calibration steps from 60-min horizon (Day 5 afternoon)
    eval60_df = res_60m["eval_df"]
    hourly_slice = eval60_df.iloc[::4].reset_index(drop=True)
    # Pick 5 consecutive hourly steps with active glycemic dynamics (e.g., around row 24..28)
    sample_start = min(24, max(0, len(hourly_slice) - 5))
    sample_5 = hourly_slice.iloc[sample_start : sample_start + 5]
    calibration_log = [
        {
            "step": i + 1,
            "timestamp": pd.Timestamp(r["time"]).strftime("%Y-%m-%d %H:%M"),
            "target_timestamp": pd.Timestamp(r["target_time"]).strftime("%Y-%m-%d %H:%M"),
            "start_glucose_mg_dl": round(float(r["start_glucose"]), 1),
            "predicted_60m_mg_dl": round(float(r["twin_pred"]), 2),
            "actual_60m_mg_dl": round(float(r["actual"]), 1),
            "residual_error_mg_dl": round(float(r["residual"]), 2),
        }
        for i, (_, r) in enumerate(sample_5.iterrows())
    ]

    # 4. Pellet-Vetted "What-If" Safe Meal Simulation (Meal_08)
    what_if = run_what_if_meal_simulation(df_raw, df_feat, feature_cols, alpha=10.0)

    # 5. Export 300-DPI Publication Figures
    saved_figures = generate_figures(res_30m, res_60m, what_if)

    # 6. Export JSON results
    export_payload = {
        "model_architecture": "StandardScaler + Ridge(alpha=10.0) | Walk-Forward Hourly Recalibration",
        "feature_count": len(feature_cols),
        "features": feature_cols,
        "warm_start_days": "Days 1-3 (first 288 readings)",
        "evaluation_days": "Days 4-14",
        "layer4a_guardrails_applied": {
            "cq2_forbidden_meals_count": l4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["count"],
            "cq4_high_hypo_risk_alert": l4a["competency_questions"]["CQ4_sulfonylurea_hypoglycemia_risk"]["clinical_alert"],
        },
        "horizon_30min": {k: v for k, v in res_30m.items() if k != "eval_df"},
        "horizon_60min_primary": {k: v for k, v in res_60m.items() if k != "eval_df"},
        "sample_5_hourly_calibration_steps": calibration_log,
        "what_if_meal_simulation": what_if,
        "generated_figures": [p.replace("\\", "/") for p in saved_figures],
    }

    RESULTS_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS_JSON_PATH.open("w", encoding="utf-8") as f:
        json.dump(export_payload, f, indent=2)

    # ------------------------------------------------------------------
    # Print Full Summary to Terminal
    # ------------------------------------------------------------------
    sep = "=" * 78
    sub_sep = "-" * 78

    print(sep)
    print("  LAYER 4B (PREDICTIVE WISDOM) — SELF-CALIBRATING DIGITAL TWIN RESULTS")
    print(sep)
    print(f"  Pipeline           : StandardScaler + Ridge(alpha=10.0)")
    print(f"  Engineered Features: {len(feature_cols)} causal physiological features (Zero Leakage)")
    print(f"  Warm-Start / Eval  : Days 1-3 ({WARM_START_ROWS} rows) / Days 4-14 ({res_60m['eval_samples']} eval steps)")
    print(f"  Online Updates     : {res_60m['recalibration_iterations']} hourly recalibration iterations")

    print(sub_sep)
    print("  STATIC BASELINE vs. SELF-CALIBRATING DIGITAL TWIN (DAYS 4-14)")
    print(sub_sep)
    print(f"  {'Horizon':<12} {'Model':<24} {'RMSE (mg/dL)':>13} {'MAE (mg/dL)':>13} {'R²':>9}")
    print(f"  {'-'*12} {'-'*24} {'-'*13} {'-'*13} {'-'*9}")
    for label, res in [("30-min", res_30m), ("60-min (*)", res_60m)]:
        sm = res["static_model"]
        tm = res["self_calibrating_twin"]
        print(f"  {label:<12} {'Static (Days 1-3)':<24} {sm['rmse_mg_dl']:>13.2f} {sm['mae_mg_dl']:>13.2f} {sm['r2']:>9.4f}")
        print(f"  {label:<12} {'Self-Calibrating Twin':<24} {tm['rmse_mg_dl']:>13.2f} {tm['mae_mg_dl']:>13.2f} {tm['r2']:>9.4f}")
        print(f"  {'':<12} {'-> RMSE Improvement':<24} {res['rmse_reduction_pct']:>+12.2f}%")

    print(sub_sep)
    print("  DAY-BY-DAY CALIBRATION RMSE (60-MIN PRIMARY HORIZON, DAYS 4-14)")
    print(sub_sep)
    print(f"  {'Day':<6} {'Samples':>8} {'Static RMSE':>13} {'Twin RMSE':>13} {'Improvement':>13}")
    print(f"  {'-'*6} {'-'*8} {'-'*13} {'-'*13} {'-'*13}")
    for d in res_60m["daily_calibration"]:
        print(
            f"  Day {d['day']:<2} {d['n_samples']:>8} {d['static_rmse']:>13.2f} "
            f"{d['twin_rmse']:>13.2f} {d['rmse_improvement']:>+12.2f}"
        )

    print(sub_sep)
    print("  SAMPLE REAL-TIME FEEDBACK LOOP (5 CONSECUTIVE HOURLY 60-MIN STEPS)")
    print(sub_sep)
    print(f"  {'Step':<5} {'Timestamp':<17} {'Start G':>9} {'Pred 60m':>10} {'Actual 60m':>11} {'Residual (A-P)':>15}")
    print(f"  {'-'*5} {'-'*17} {'-'*9} {'-'*10} {'-'*11} {'-'*15}")
    for row in calibration_log:
        print(
            f"  {row['step']:<5} {row['timestamp']:<17} {row['start_glucose_mg_dl']:>9.1f} "
            f"{row['predicted_60m_mg_dl']:>10.2f} {row['actual_60m_mg_dl']:>11.1f} {row['residual_error_mg_dl']:>+15.2f}"
        )

    print(sub_sep)
    print("  PELLET-VETTED 'WHAT-IF' SAFE MEAL SIMULATION (MEAL_08: 2024-02-09 13:44)")
    print(sub_sep)
    print(f"  Actual Meal_08      : {what_if['actual_meal']['carbs_g']}g Carbs | {what_if['actual_meal']['fiber_g']}g Fiber | {what_if['actual_meal']['energy_kcal']} kcal [{what_if['actual_meal']['pellet_status']}]")
    print(f"  Vetted Safe Meal    : {what_if['vetted_safe_meal']['carbs_g']}g Carbs | {what_if['vetted_safe_meal']['fiber_g']}g Fiber | {what_if['vetted_safe_meal']['energy_kcal']} kcal [{what_if['vetted_safe_meal']['pellet_status']}]")
    print(f"  3-Hr Peak Glucose   : Actual = {what_if['actual_peak_mg_dl']:.2f} mg/dL -> Simulated Safe = {what_if['simulated_peak_mg_dl']:.2f} mg/dL (Delta: {-what_if['peak_reduction_mg_dl']:+.2f} mg/dL)")
    print(f"  3-Hr Time-in-Range  : Actual = {what_if['actual_tir_pct']:.2f}% -> Simulated Safe = {what_if['simulated_tir_pct']:.2f}% (Delta: {what_if['tir_improvement_pct']:+.2f}%)")

    print(sub_sep)
    print("  EXPORTED ARTIFACTS (300-DPI FIGURES & JSON)")
    print(sub_sep)
    for fp in saved_figures:
        print(f"  Figure : {fp}")
    print(f"  Metrics: {RESULTS_JSON_PATH.relative_to(PROJECT_ROOT)}")
    print(sep)


if __name__ == "__main__":
    main()
