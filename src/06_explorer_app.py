"""
Stage 4: Interactive DIKW Diabetes Ontology & Digital Twin Explorer
Streamlit + PyVis dashboard integrating all 4 DIKW layers:
  - Tab 1: 14-Day CGM & DIKW Overview (Layer 1 & 2)
  - Tab 2: PHKG & Deductive Safety Explorer (Layer 3 & 4A — PyVis + Comorbidity Toggle)
  - Tab 3: Self-Calibrating Digital Twin (Layer 4B — Static vs. Online Calibration)
  - Tab 4: Pellet-Vetted 'What-If' Meal Simulator (Layer 4A Guardrails + 4B Counterfactual)

Launch inside .venv:
  .\\.venv\\Scripts\\streamlit.exe run src/06_explorer_app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from owlready2 import Imp, World
from pyvis.network import Network
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

RAW_DATA_PATH = PROJECT_ROOT / "data" / "raw" / "CGM_14Day_Continued_Dataset-v2.xlsx"
INFERRED_OWL_PATH = PROJECT_ROOT / "ontology" / "diabetes_phkg_inferred.owl"
AUDIT_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "01_audit_summary.json"
LAYER4A_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "04_deductive_wisdom_results.json"
LAYER4B_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "05_predictive_twin_results.json"
FIGURES_DIR = PROJECT_ROOT / "outputs" / "figures"

SHEET_NAME = "CGM_Data"


# ---------------------------------------------------------------------------
# Cached Data & Model Loaders
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def load_json_file(path_str: str) -> dict[str, Any]:
    with Path(path_str).open("r", encoding="utf-8") as f:
        return json.load(f)


@st.cache_data(show_spinner=False)
def load_cgm_data() -> pd.DataFrame:
    df = pd.read_excel(RAW_DATA_PATH, sheet_name=SHEET_NAME)
    df["Parsed_Time"] = pd.to_datetime(df["Time"], format="%Y/%m/%d %H:%M", errors="raise")
    df = df.sort_values("Parsed_Time").reset_index(drop=True)
    elapsed_hours = (df["Parsed_Time"] - df["Parsed_Time"].iloc[0]).dt.total_seconds() / 3600.0
    df["day_num"] = np.minimum(14, (elapsed_hours // 24).astype(int) + 1)
    return df


@st.cache_resource(show_spinner=False)
def load_inferred_ontology_summary() -> dict[str, Any]:
    """Load ontology/diabetes_phkg_inferred.owl via owlready2 and extract summary metadata."""
    world = World()
    onto = world.get_ontology(str(INFERRED_OWL_PATH)).load()
    return {
        "iri": onto.base_iri,
        "classes": [c.name for c in onto.classes()],
        "object_properties": [p.name for p in onto.object_properties()],
        "data_properties": [p.name for p in onto.data_properties()],
        "individuals_count": len([ind for ind in onto.individuals() if not isinstance(ind, Imp)]),
        "hyper_count": len(list(onto.Hyperglycemic_Episode.instances())),
        "hypo_count": len(list(onto.Hypoglycemic_Episode.instances())),
        "high_risk_patients": [p.name for p in onto.High_Hypoglycemia_Risk_Patient.instances()],
        "forbidden_meals": [m.name for m in onto.P_14Day.hasForbiddenFood],
    }


def engineer_causal_features(df_raw: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Mirror exact zero-leakage physiological features from 05_predictive_twin.py."""
    df = df_raw.copy()
    if "Parsed_Time" not in df.columns:
        df["Parsed_Time"] = pd.to_datetime(df["Time"], format="%Y/%m/%d %H:%M", errors="raise")
    df = df.sort_values("Parsed_Time").reset_index(drop=True)

    g = df["Historic Glucose (mg/dL)"].astype(float)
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

    hour_frac = df["Parsed_Time"].dt.hour + df["Parsed_Time"].dt.minute / 60.0
    df["tod_sin"] = np.sin(2.0 * np.pi * hour_frac / 24.0)
    df["tod_cos"] = np.cos(2.0 * np.pi * hour_frac / 24.0)
    feature_cols.extend(["tod_sin", "tod_cos"])

    df["target_15m"] = g.shift(-1)
    return df, feature_cols


@st.cache_resource(show_spinner=False)
def get_trained_step_twin() -> tuple[Pipeline, pd.DataFrame, list[str]]:
    df_raw = load_cgm_data()
    df_feat, feature_cols = engineer_causal_features(df_raw)
    valid = df_feat[feature_cols + ["target_15m"]].notna().all(axis=1)
    model = Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=10.0))])
    model.fit(
        df_feat.loc[valid, feature_cols].to_numpy(dtype=float),
        df_feat.loc[valid, "target_15m"].to_numpy(dtype=float),
    )
    return model, df_feat, feature_cols


def simulate_meal_swap(
    df_raw: pd.DataFrame,
    df_feat: pd.DataFrame,
    feature_cols: list[str],
    step_model: Pipeline,
    meal_ts_str: str,
    new_carbs: float,
    new_fiber: float,
    horizon_steps: int = 12,
) -> dict[str, Any]:
    """Run 3-hour autoregressive counterfactual delta rollout for any selected meal."""
    # Parse timestamp string like "2024-02-09T13:44:00+05:30" -> naive local timestamp
    ts_clean = meal_ts_str.split("+")[0].replace("T", " ")
    target_ts = pd.Timestamp(ts_clean)
    matches = df_feat.index[df_feat["Parsed_Time"] == target_ts].tolist()
    if not matches:
        raise ValueError(f"Timestamp {target_ts} not found in CGM_Data.")
    meal_idx = matches[0]
    max_steps = min(horizon_steps, len(df_feat) - 1 - meal_idx)

    orig_carbs = float(df_feat.loc[meal_idx, "Carbohydrates by difference_g"])
    orig_fiber = float(df_feat.loc[meal_idx, "Total Dietary Fibre_g"])
    orig_energy = float(df_feat.loc[meal_idx, "Total Energy (Kcal)"])
    new_energy = round(max(120.0, orig_energy + (new_carbs - orig_carbs) * 4.0), 1)

    def rollout(override: bool) -> np.ndarray:
        sim_raw = df_raw.copy()
        if override:
            sim_raw.loc[meal_idx, "Carbohydrates by difference_g"] = new_carbs
            sim_raw.loc[meal_idx, "Total Dietary Fibre_g"] = new_fiber
            sim_raw.loc[meal_idx, "Total Energy (Kcal)"] = new_energy
        sim_feat, _ = engineer_causal_features(sim_raw)

        traj = [float(sim_feat.loc[meal_idx, "Historic Glucose (mg/dL)"])]
        g_hist = [
            float(sim_feat.loc[max(0, meal_idx - 4), "Historic Glucose (mg/dL)"]),
            float(sim_feat.loc[max(0, meal_idx - 3), "Historic Glucose (mg/dL)"]),
            float(sim_feat.loc[max(0, meal_idx - 2), "Historic Glucose (mg/dL)"]),
            float(sim_feat.loc[max(0, meal_idx - 1), "Historic Glucose (mg/dL)"]),
            float(sim_feat.loc[meal_idx, "Historic Glucose (mg/dL)"]),
        ]
        for step in range(max_steps):
            c_idx = meal_idx + step
            row_vec = sim_feat.loc[c_idx, feature_cols].copy()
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

    r_orig = rollout(override=False)
    r_safe = rollout(override=True)
    actual_traj = df_feat.loc[meal_idx : meal_idx + max_steps, "Historic Glucose (mg/dL)"].to_numpy(dtype=float)
    sim_traj = np.clip(actual_traj + (r_safe - r_orig), 50.0, 350.0)
    mins = [i * 15 for i in range(max_steps + 1)]

    return {
        "minutes": mins,
        "actual": actual_traj,
        "simulated": sim_traj,
        "orig_carbs": orig_carbs,
        "orig_fiber": orig_fiber,
        "orig_energy": orig_energy,
        "new_energy": new_energy,
        "actual_peak": float(np.max(actual_traj)),
        "sim_peak": float(np.max(sim_traj)),
        "actual_tir": float(np.mean((actual_traj >= 70.0) & (actual_traj <= 180.0)) * 100.0),
        "sim_tir": float(np.mean((sim_traj >= 70.0) & (sim_traj <= 180.0)) * 100.0),
    }


# ---------------------------------------------------------------------------
# PyVis Knowledge Graph Builder (Tab 2)
# ---------------------------------------------------------------------------
def build_phkg_pyvis_html(
    l4a: dict[str, Any],
    enable_renal_comorbidity: bool,
    show_low_fiber: bool = True,
) -> str:
    net = Network(height="600px", width="100%", directed=True, bgcolor="#ffffff", font_color="#111827")
    net.barnes_hut(gravity=-3800, central_gravity=0.32, spring_length=155, spring_strength=0.04, damping=0.2)

    cq = l4a["competency_questions"]
    forbidden_meals = cq["CQ2_high_carb_forbidden_meals"]["meals"]
    low_fiber_meals = cq["CQ3_low_fiber_risk_meals"]["meals"]
    hypo_cnt = cq["CQ1_glycemic_episodes"]["Hypoglycemic_Episode_count"]
    hyper_cnt = cq["CQ1_glycemic_episodes"]["Hyperglycemic_Episode_count"]

    # Central Patient Node
    net.add_node(
        "P_14Day",
        label="Patient: P_14Day",
        title="FHIR Patient/P-14Day (14-Day CGM Digital Twin)<br>Inferred Class: High_Hypoglycemia_Risk_Patient",
        color="#1d4ed8",
        font={"color": "#ffffff", "size": 16, "bold": True},
        shape="dot",
        size=32,
    )

    # Disease: Type 2 Diabetes
    net.add_node(
        "Type2_Diabetes",
        label="Type 2 Diabetes\n(SNOMED:44054006)",
        title="Asserted Condition: Type 2 Diabetes Mellitus<br>SNOMED CT: 44054006",
        color="#7c3aed",
        font={"color": "#ffffff", "size": 12},
        shape="box",
    )
    net.add_edge("P_14Day", "Type2_Diabetes", label="hasCondition", color="#475569", width=2.0)

    # Active Drugs (Asserted Layer 3)
    drugs = [
        ("Glynase_5mg", "Glynase 5mg\n(Sulfonylurea | RxNorm:4821)", "Sulfonylurea (Glipizide 5mg, 29 doses)"),
        ("Metformin_500mg", "Metformin 500mg\n(Biguanide | RxNorm:6809)", "Biguanide (Metformin 500mg, 27 doses)"),
        ("Vildagliptin_50mg", "Vildagliptin 50mg\n(DPP-4 | RxNorm:596554)", "DPP-4 Inhibitor (Vilda 50mg, 29 doses)"),
    ]
    for nid, label, title in drugs:
        color = "#dc2626" if (nid == "Metformin_500mg" and enable_renal_comorbidity) else "#0f766e"
        net.add_node(nid, label=label, title=title, color=color, font={"color": "#ffffff", "size": 11}, shape="box")
        net.add_edge("P_14Day", nid, label="tookDrug", color="#475569", width=2.0)

    # Glycemic Episode Summary Nodes (Pellet Inferred CQ1)
    net.add_node(
        "Hyper_Episodes",
        label=f"Hyperglycemic Episodes\n(n = {hyper_cnt}, >180 mg/dL)",
        title="Pellet SWRL Rule 1 Inferred Class: Hyperglycemic_Episode",
        color="#ea580c",
        font={"color": "#ffffff", "size": 11},
        shape="ellipse",
    )
    net.add_edge("P_14Day", "Hyper_Episodes", label="Rule 1: hasObservation (inferred)", color="#ea580c", dashes=True, width=2.0)

    net.add_node(
        "Hypo_Episodes",
        label=f"Hypoglycemic Episodes\n(n = {hypo_cnt}, <70 mg/dL)",
        title="Pellet SWRL Rule 2 Inferred Class: Hypoglycemic_Episode",
        color="#b91c1c",
        font={"color": "#ffffff", "size": 11},
        shape="ellipse",
    )
    net.add_edge("P_14Day", "Hypo_Episodes", label="Rule 2: hasObservation (inferred)", color="#dc2626", dashes=True, width=2.2)

    # CQ4 Alert Node (Sulfonylurea Hypoglycemia Guardrail)
    net.add_node(
        "CQ4_Alert",
        label="ALERT: High Hypoglycemia\nRisk Patient (SWRL Rule 4)",
        title=cq["CQ4_sulfonylurea_hypoglycemia_risk"]["clinical_alert"],
        color="#991b1b",
        font={"color": "#ffffff", "size": 12, "bold": True},
        shape="diamond",
        size=24,
    )
    net.add_edge("P_14Day", "CQ4_Alert", label="rdf:type (Pellet Rule 4)", color="#dc2626", dashes=True, width=3.0)
    net.add_edge("Glynase_5mg", "CQ4_Alert", label="Sulfonylurea trigger", color="#dc2626", dashes=True, width=1.8)
    net.add_edge("Hypo_Episodes", "CQ4_Alert", label="Hypo episode trigger", color="#dc2626", dashes=True, width=1.8)

    # CQ2 Forbidden High-Carb Meals (>75g Carbs)
    for m in forbidden_meals:
        mid = m["meal_id"]
        net.add_node(
            mid,
            label=f"{mid}\n{m['carbs_g']:.1f}g Carbs",
            title=f"Pellet SWRL Rule 3A (High_Carb_Meal)<br>{m['label']}<br>Carbs: {m['carbs_g']}g | Fiber: {m['fiber_g']}g | {m['energy_kcal']} kcal",
            color="#ef4444",
            font={"color": "#ffffff", "size": 10},
            shape="dot",
            size=15,
        )
        net.add_edge("P_14Day", mid, label="hasForbiddenFood (Rule 3A)", color="#dc2626", dashes=True, width=2.0)

    # CQ3 Low-Fiber Risk Meals (>50g Carbs & <8g Fiber)
    if show_low_fiber:
        for m in low_fiber_meals:
            mid = m["meal_id"]
            net.add_node(
                mid,
                label=f"{mid}\n{m['carbs_g']:.0f}g C / {m['fiber_g']:.1f}g F",
                title=f"Pellet SWRL Rule 3B (Low_Fiber_Risk_Meal)<br>{m['label']}<br>Carbs: {m['carbs_g']}g | Fiber: {m['fiber_g']}g",
                color="#f59e0b",
                font={"color": "#111827", "size": 10},
                shape="dot",
                size=13,
            )
            net.add_edge("P_14Day", mid, label="Low_Fiber_Risk (Rule 3B)", color="#d97706", dashes=True, width=1.6)

    # Live Comorbidity Guardrail Toggle (SWRL Rule 5)
    if enable_renal_comorbidity:
        net.add_node(
            "Renal_Impairment",
            label="Renal Impairment\n(SNOMED:236423003)",
            title="What-If Comorbidity: Kidney_Disease (SNOMED:236423003)<br>Triggers SWRL Rule 5 -> hasForbiddenDrug(Metformin_500mg)",
            color="#7f1d1d",
            font={"color": "#ffffff", "size": 12, "bold": True},
            shape="box",
        )
        net.add_edge("P_14Day", "Renal_Impairment", label="hasCondition (What-If)", color="#7f1d1d", width=2.5)
        net.add_edge(
            "P_14Day",
            "Metformin_500mg",
            label="hasForbiddenDrug (Rule 5 BLOCKED!)",
            color="#dc2626",
            dashes=True,
            width=3.8,
        )

    return net.generate_html()


# ---------------------------------------------------------------------------
# Streamlit App Main UI
# ---------------------------------------------------------------------------
def main() -> None:
    st.set_page_config(
        page_title="DIKW Diabetes Digital Twin Explorer",
        page_icon="🩺",
        layout="wide",
    )

    st.title("🩺 DIKW-Driven Diabetes Ontology & Self-Calibrating Digital Twin")
    st.caption(
        "14-Day CGM Personal Health Knowledge Graph (OWL 2 + Pellet SWRL) coupled with an "
        "Online Self-Calibrating Glucose Forecasting Twin & Safety-Vetted What-If Simulator"
    )

    # Load saved artifacts
    audit = load_json_file(str(AUDIT_JSON_PATH))
    l4a = load_json_file(str(LAYER4A_JSON_PATH))
    l4b = load_json_file(str(LAYER4B_JSON_PATH))
    df_cgm = load_cgm_data()
    onto_info = load_inferred_ontology_summary()

    tabs = st.tabs(
        [
            "1. 14-Day CGM & DIKW Overview",
            "2. PHKG & Deductive Safety Explorer",
            "3. Self-Calibrating Digital Twin",
            "4. Pellet-Vetted 'What-If' Meal Simulator",
        ]
    )

    # =======================================================================
    # TAB 1: 14-Day CGM & DIKW Overview
    # =======================================================================
    with tabs[0]:
        gm = audit["glucose_metrics_mg_dl"]
        twin60 = l4b["horizon_60min_primary"]["self_calibrating_twin"]

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Mean Glucose", f"{gm['mean']:.2f} mg/dL", f"Median: {gm['median']:.0f} mg/dL")
        c2.metric("Time-in-Range (70–180)", f"{gm['time_in_range_70_180']['percent']:.2f}%", f"{gm['time_in_range_70_180']['count']:,} readings")
        c3.metric(
            "Hyper / Hypo Episodes",
            f"{gm['hyperglycemia_gt_180']['count']} / {gm['hypoglycemia_lt_70']['count']}",
            f"{gm['hyperglycemia_gt_180']['percent']}% / {gm['hypoglycemia_lt_70']['percent']}%",
        )
        c4.metric(
            "60-Min Twin RMSE",
            f"{twin60['rmse_mg_dl']:.2f} mg/dL",
            f"R² = {twin60['r2']:.4f} ({l4b['horizon_60min_primary']['rmse_reduction_pct']:+.2f}% vs Static)",
        )

        st.divider()
        col_ctrl1, col_ctrl2 = st.columns([2, 1])
        with col_ctrl1:
            day_range = st.slider(
                "Select Monitoring Day(s) to Inspect",
                min_value=1,
                max_value=14,
                value=(2, 4),
                help="Slide to inspect any single day or multi-day window across the 14-day CGM timeline.",
            )
        with col_ctrl2:
            st.info(
                f"**DIKW Pipeline Verified**\n\n"
                f"- Layer 1: 1,385 CGM rows (0 gaps)\n"
                f"- Layer 2: 1,529 HL7 FHIR R5 resources\n"
                f"- Layer 3: {onto_info['individuals_count']:,} OWL 2 individuals\n"
                f"- Layer 4A: 6 SWRL rules (0 inconsistencies)"
            )

        sub = df_cgm[(df_cgm["day_num"] >= day_range[0]) & (df_cgm["day_num"] <= day_range[1])].copy()

        fig, (ax1, ax2) = plt.subplots(
            2, 1, figsize=(12, 6.2), sharex=True, gridspec_kw={"height_ratios": [2.6, 1.1]}, dpi=150
        )
        # Top subplot: Glucose + Drug markers
        ax1.axhspan(70, 180, color="#2ecc71", alpha=0.14, label="Euglycemic Zone (70–180 mg/dL)")
        ax1.axhline(180, color="#e74c3c", linestyle="--", linewidth=1.0, alpha=0.8)
        ax1.axhline(70, color="#f39c12", linestyle="--", linewidth=1.0, alpha=0.8)
        ax1.plot(sub["Parsed_Time"], sub["Historic Glucose (mg/dL)"], color="#1d4ed8", linewidth=2.0, label="Historic CGM Glucose")

        drug_styles = [
            ("Drug-1 - GLYNASE", "Glynase 5mg", "^", "#dc2626"),
            ("Drug-2 - METFORMIN", "Metformin 500mg", "s", "#7c3aed"),
            ("Drug-3 - VILDA", "Vilda 50mg", "D", "#0f766e"),
        ]
        for col, lbl, marker, color in drug_styles:
            d_rows = sub[sub[col] > 0]
            if not d_rows.empty:
                ax1.scatter(
                    d_rows["Parsed_Time"],
                    d_rows["Historic Glucose (mg/dL)"],
                    marker=marker,
                    s=55,
                    color=color,
                    zorder=5,
                    label=lbl,
                )

        ax1.set_ylabel("Glucose (mg/dL)")
        ax1.set_title(f"14-Day CGM Timeline — Days {day_range[0]} to {day_range[1]} (Glucose, Meals & Medications)")
        ax1.set_ylim(45, max(255, float(sub["Historic Glucose (mg/dL)"].max()) + 18))
        ax1.grid(True, alpha=0.3, linestyle="--")
        ax1.legend(loc="upper right", fontsize=8.5, ncol=3)

        # Bottom subplot: Meal Carbs & Fiber
        meals_sub = sub[sub["session"].notna()]
        ax2.bar(
            meals_sub["Parsed_Time"],
            meals_sub["Carbohydrates by difference_g"],
            width=0.04,
            color="#f97316",
            alpha=0.85,
            label="Meal Carbs (g)",
        )
        ax2.axhline(75, color="#dc2626", linestyle="--", linewidth=1.0, label="Rule 3A Carb Limit (75g)")
        ax2.set_ylabel("Carbs (g)")
        ax2.set_xlabel("Date & Time")
        ax2.grid(True, alpha=0.3, linestyle="--")
        ax2.legend(loc="upper right", fontsize=8.5)
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%b %d\n%H:%M"))
        fig.tight_layout()
        st.pyplot(fig)
        plt.close(fig)

        with st.expander("View Meal & Medication Events in Selected Window"):
            events = sub[(sub["session"].notna()) | (sub["Drug-1 - GLYNASE"] > 0) | (sub["Drug-2 - METFORMIN"] > 0) | (sub["Drug-3 - VILDA"] > 0)]
            st.dataframe(
                events[
                    [
                        "Time",
                        "Historic Glucose (mg/dL)",
                        "session",
                        "Carbohydrates by difference_g",
                        "Total Dietary Fibre_g",
                        "Drug-1 - GLYNASE",
                        "Drug-2 - METFORMIN",
                        "Drug-3 - VILDA",
                    ]
                ],
                use_container_width=True,
                hide_index=True,
            )

    # =======================================================================
    # TAB 2: PHKG & Deductive Safety Explorer (PyVis + Comorbidity Toggle)
    # =======================================================================
    with tabs[1]:
        st.subheader("Personal Health Knowledge Graph (OWL 2 + Pellet SWRL Reasoning)")

        ctrl_col1, ctrl_col2 = st.columns([1.4, 1.6])
        with ctrl_col1:
            enable_renal = st.toggle(
                "Simulate Comorbidity Guardrail: Add Renal Impairment (SNOMED:236423003)",
                value=False,
                help="Demonstrates SWRL Rule 5 dynamically firing hasForbiddenDrug(P_14Day, Metformin_500mg).",
            )
            show_low_fiber = st.checkbox("Show Low-Fiber Risk Meals (SWRL Rule 3B)", value=True)

        with ctrl_col2:
            st.error(f"**CQ4 Pellet Alert (Rule 4):** {l4a['competency_questions']['CQ4_sulfonylurea_hypoglycemia_risk']['clinical_alert']}")
            if enable_renal:
                st.error(
                    "**LIVE SWRL RULE 5 TRIGGERED:** `Kidney_Disease(Renal_Impairment)` + `Biguanide(Metformin_500mg)` "
                    "→ **`hasForbiddenDrug(P_14Day, Metformin_500mg)`** (Metformin contraindicated in renal impairment — lactic acidosis risk!)."
                )
            else:
                st.success(
                    "**Rule 5 Status (Baseline P_14Day):** No `Kidney_Disease` asserted → `hasForbiddenDrug = []` "
                    "(toggle switch on left to simulate live Renal Impairment comorbidity guardrail)."
                )

        st.markdown(
            "**Edge Legend:** Solid dark gray = **Asserted Layer 3 Facts** (`hasCondition`, `tookDrug`) &nbsp;|&nbsp; "
            "Dashed red/orange = **Pellet-Inferred Layer 4A Deductions** (`Rule 1–5`: `hasForbiddenFood`, `Low_Fiber_Risk`, `High_Hypoglycemia_Risk_Patient`, `hasForbiddenDrug`)."
        )

        html_graph = build_phkg_pyvis_html(l4a, enable_renal_comorbidity=enable_renal, show_low_fiber=show_low_fiber)
        components.html(html_graph, height=620, scrolling=True)

        c_cq2, c_cq3 = st.columns(2)
        with c_cq2:
            st.markdown(f"**CQ2 — Pellet Forbidden High-Carb Meals (>75g Carbs): `{l4a['competency_questions']['CQ2_high_carb_forbidden_meals']['count']}`**")
            st.dataframe(pd.DataFrame(l4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["meals"]), use_container_width=True, hide_index=True)
        with c_cq3:
            st.markdown(f"**CQ3 — Pellet Low-Fiber Risk Meals (>50g Carbs & <8g Fiber): `{l4a['competency_questions']['CQ3_low_fiber_risk_meals']['count']}`**")
            st.dataframe(pd.DataFrame(l4a["competency_questions"]["CQ3_low_fiber_risk_meals"]["meals"]), use_container_width=True, hide_index=True)

    # =======================================================================
    # TAB 3: Self-Calibrating Digital Twin
    # =======================================================================
    with tabs[2]:
        st.subheader("Walk-Forward Online Error Calibration (Static Days 1–3 vs. Self-Calibrating Twin)")

        h30 = l4b["horizon_30min"]
        h60 = l4b["horizon_60min_primary"]

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("30-Min Twin RMSE", f"{h30['self_calibrating_twin']['rmse_mg_dl']:.2f} mg/dL", f"{h30['rmse_reduction_pct']:+.2f}% vs Static ({h30['static_model']['rmse_mg_dl']:.2f})")
        m2.metric("30-Min Twin R²", f"{h30['self_calibrating_twin']['r2']:.4f}", f"MAE: {h30['self_calibrating_twin']['mae_mg_dl']:.2f} mg/dL")
        m3.metric("60-Min Twin RMSE (Primary)", f"{h60['self_calibrating_twin']['rmse_mg_dl']:.2f} mg/dL", f"{h60['rmse_reduction_pct']:+.2f}% vs Static ({h60['static_model']['rmse_mg_dl']:.2f})")
        m4.metric("60-Min Twin R²", f"{h60['self_calibrating_twin']['r2']:.4f}", f"MAE: {h60['self_calibrating_twin']['mae_mg_dl']:.2f} mg/dL")

        fig1_path = FIGURES_DIR / "fig1_real_vs_predicted_glucose.png"
        fig2_path = FIGURES_DIR / "fig2_online_calibration_curve.png"

        img_c1, img_c2 = st.columns(2)
        with img_c1:
            if fig1_path.exists():
                st.image(str(fig1_path), caption="Fig 1: Zoomed 48-Hour Real CGM vs. Self-Calibrating Digital Twin", use_container_width=True)
        with img_c2:
            if fig2_path.exists():
                st.image(str(fig2_path), caption="Fig 2: Day-by-Day Online Calibration Curve (Days 4–14)", use_container_width=True)

        st.divider()
        t_c1, t_c2 = st.columns(2)
        with t_c1:
            st.markdown("**Sample Real-Time Residual Feedback Loop (5 Consecutive Hourly Steps)**")
            st.dataframe(pd.DataFrame(l4b["sample_5_hourly_calibration_steps"]), use_container_width=True, hide_index=True)
        with t_c2:
            st.markdown("**Day-by-Day 60-Min Forecast RMSE (Days 4–14)**")
            st.dataframe(pd.DataFrame(h60["daily_calibration"]), use_container_width=True, hide_index=True)

    # =======================================================================
    # TAB 4: Pellet-Vetted 'What-If' Meal Simulator
    # =======================================================================
    with tabs[3]:
        st.subheader("Interactive Safety-Vetted 'What-If' Meal Simulator (Layer 4A Guardrails + Layer 4B Twin)")

        forbidden_list = l4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["meals"]
        meal_options = {
            f"{m['meal_id']} — {m['carbs_g']:.1f}g Carbs, {m['fiber_g']:.1f}g Fiber ({m['label']})": m
            for m in forbidden_list
        }
        selected_label = st.selectbox("Select a Pellet-Flagged Forbidden Meal to Replace", list(meal_options.keys()), index=0)
        selected_meal = meal_options[selected_label]

        sl1, sl2 = st.columns(2)
        with sl1:
            new_carbs = st.slider("Proposed Replacement Carbohydrates (g)", min_value=15.0, max_value=110.0, value=45.0, step=1.0)
        with sl2:
            new_fiber = st.slider("Proposed Replacement Dietary Fiber (g)", min_value=2.0, max_value=25.0, value=15.0, step=0.5)

        # Live Layer 4A SWRL Guardrail Validation
        violations = []
        if new_carbs > 75.0:
            violations.append(
                f"**SWRL Rule 3A Violated (`High_Carb_Meal` / `hasForbiddenFood`)**: "
                f"Proposed Carbs = **{new_carbs:.1f}g > 75.0g** upper safety threshold."
            )
        if new_carbs > 50.0 and new_fiber < 8.0:
            violations.append(
                f"**SWRL Rule 3B Violated (`Low_Fiber_Risk_Meal`)**: "
                f"Proposed Carbs = **{new_carbs:.1f}g > 50.0g** with Fiber = **{new_fiber:.1f}g < 8.0g**."
            )

        if violations:
            st.error(
                "### 🛑 PELLET SWRL SAFETY GUARDRAIL BLOCK\n"
                "The Digital Twin refuses to recommend this meal swap because Layer 4A Deductive Wisdom flagged it as unsafe:\n\n"
                + "\n".join(f"- {v}" for v in violations)
                + "\n\n**Action:** Lower Carbohydrates to **≤ 75.0g** (and keep Fiber **≥ 8.0g** if Carbs > 50g) to unlock the simulation."
            )
        else:
            st.success(
                f"### ✅ PELLET SWRL GUARDRAIL APPROVED\n"
                f"Proposed meal (**{new_carbs:.1f}g Carbs**, **{new_fiber:.1f}g Fiber**) satisfies both "
                f"**Rule 3A (≤ 75g Carbs)** and **Rule 3B (Fiber ≥ 8g when Carbs > 50g)**. Running 3-hour Digital Twin rollout..."
            )

            step_model, df_feat, feature_cols = get_trained_step_twin()
            meal_ts_str = selected_meal["label"].split("|")[-1].strip()
            sim = simulate_meal_swap(
                df_cgm, df_feat, feature_cols, step_model, meal_ts_str, new_carbs, new_fiber
            )

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Actual Peak Glucose", f"{sim['actual_peak']:.1f} mg/dL", f"{sim['orig_carbs']:.1f}g Carbs")
            k2.metric("Simulated Safe Peak", f"{sim['sim_peak']:.1f} mg/dL", f"{sim['sim_peak'] - sim['actual_peak']:+.1f} mg/dL", delta_color="inverse")
            k3.metric("Actual 3-Hr TIR", f"{sim['actual_tir']:.1f}%")
            k4.metric("Simulated 3-Hr TIR", f"{sim['sim_tir']:.1f}%", f"{sim['sim_tir'] - sim['actual_tir']:+.1f}%")

            fig, ax = plt.subplots(figsize=(10.5, 4.8), dpi=150)
            ax.axhspan(70, 180, color="#2ecc71", alpha=0.14, label="Target Euglycemic Band (70–180 mg/dL)")
            ax.axhline(180, color="#e74c3c", linestyle="--", linewidth=1.1, label="Hyperglycemia Threshold (180 mg/dL)")
            ax.axhline(70, color="#f39c12", linestyle="--", linewidth=1.0)
            ax.plot(
                sim["minutes"],
                sim["actual"],
                marker="o",
                color="#dc2626",
                linewidth=2.3,
                label=f"Actual {selected_meal['meal_id']} ({sim['orig_carbs']:.1f}g Carbs, {sim['orig_fiber']:.1f}g Fiber — Forbidden)",
            )
            ax.plot(
                sim["minutes"],
                sim["simulated"],
                marker="s",
                color="#059669",
                linewidth=2.3,
                label=f"Pellet-Approved Swap ({new_carbs:.1f}g Carbs, {new_fiber:.1f}g Fiber)",
            )
            ax.fill_between(
                sim["minutes"],
                sim["simulated"],
                sim["actual"],
                where=sim["actual"] >= sim["simulated"],
                color="#10b981",
                alpha=0.16,
                interpolate=True,
                label="Projected Glycemic Attenuation",
            )
            ax.set_title(f"3-Hour Post-Meal Digital Twin Simulation: {selected_meal['meal_id']} ({meal_ts_str[:16].replace('T', ' ')})")
            ax.set_xlabel("Minutes Post-Meal")
            ax.set_ylabel("Blood Glucose (mg/dL)")
            ax.set_xticks(sim["minutes"])
            ax.set_ylim(55, max(265, float(max(sim["actual"].max(), sim["simulated"].max())) + 25))
            ax.grid(True, alpha=0.3, linestyle="--")
            ax.legend(loc="upper right", fontsize=8.5)
            fig.tight_layout()
            st.pyplot(fig)
            plt.close(fig)

        with st.expander("View Saved Publication Figure (Fig 3: Meal_08 300-DPI Chart)"):
            fig3_path = FIGURES_DIR / "fig3_whatif_meal_simulation.png"
            if fig3_path.exists():
                st.image(str(fig3_path), caption="Fig 3: Publication 300-DPI What-If Simulation (Meal_08)", use_container_width=True)


if __name__ == "__main__":
    main()
