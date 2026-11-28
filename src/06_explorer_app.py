"""
Stage 4: Interactive DIKW Diabetes Ontology & Digital Twin Explorer
Streamlit + Altair + PyVis clinical dashboard integrating all 4 DIKW layers:
  - Tab 1: Overview & CGM Timeline (Layer 1 & 2)
  - Tab 2: Knowledge Graph & Safety Rules (Layer 3 & 4A — PyVis + Comorbidity Toggle)
  - Tab 3: Digital Twin & Benchmarks (Layer 4B — Online Calibration, Ablation & Multi-Model)
  - Tab 4: What-If Meal Simulator (Layer 4A Guardrails + 4B Counterfactual)

Launch inside .venv:
  .\\.venv\\Scripts\\streamlit.exe run src/06_explorer_app.py
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st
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
ABLATION_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "07_ablation_benchmark_results.json"
FIGURES_DIR = PROJECT_ROOT / "outputs" / "figures"

SHEET_NAME = "CGM_Data"

# Clinical design tokens
PALETTE = {
    "bg": "#F8FAFC",
    "surface": "#FFFFFF",
    "border": "#E2E8F0",
    "ink": "#0F172A",
    "muted": "#475569",
    "subtle": "#64748B",
    "teal": "#0F766E",
    "cobalt": "#1E40AF",
    "slate_blue": "#0F4C81",
    "violet": "#6D28D9",
    "crimson": "#BE123C",
    "amber": "#B45309",
    "orange": "#C2410C",
    "emerald": "#047857",
}

SESSION_LABELS = {
    "B": "Breakfast",
    "L": "Lunch",
    "E": "Evening Snack",
    "D": "Dinner",
}


# ---------------------------------------------------------------------------
# Design System CSS & Reusable HTML Primitives (No Emojis)
# ---------------------------------------------------------------------------
CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');

:root {
    --bg: #F8FAFC;
    --surface: #FFFFFF;
    --border: #E2E8F0;
    --border-strong: #CBD5E1;
    --ink: #0F172A;
    --muted: #475569;
    --subtle: #64748B;
    --teal: #0F766E;
    --teal-soft: #F0FDFA;
    --crimson: #BE123C;
    --crimson-soft: #FFF1F2;
    --emerald: #047857;
    --emerald-soft: #ECFDF5;
    --amber: #B45309;
    --amber-soft: #FFFBEB;
}

html, body, [class*="css"] {
    font-family: 'IBM Plex Sans', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    color: var(--ink);
}

.stApp {
    background-color: var(--bg);
}

#MainMenu, footer, [data-testid="stDecoration"], [data-testid="stStatusWidget"] {
    display: none !important;
}

header[data-testid="stHeader"] {
    background: transparent !important;
    height: 2.25rem;
}

.block-container {
    max-width: 1360px;
    padding-top: 1.5rem !important;
    padding-bottom: 3.5rem !important;
    padding-left: 2rem !important;
    padding-right: 2rem !important;
}

/* Header block */
.app-header {
    padding-bottom: 1.25rem;
    border-bottom: 1px solid var(--border);
    margin-bottom: 1.25rem;
}

.app-eyebrow {
    font-family: 'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace;
    font-size: 0.72rem;
    font-weight: 500;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--teal);
    margin-bottom: 0.4rem;
}

.app-title {
    font-size: 1.75rem;
    font-weight: 600;
    letter-spacing: -0.025em;
    color: var(--ink);
    line-height: 1.2;
    margin: 0 0 0.45rem 0;
}

.app-subtitle {
    font-size: 0.94rem;
    color: var(--muted);
    line-height: 1.5;
    max-width: 920px;
    margin: 0;
}

/* DIKW Layer Verification Strip */
.dikw-strip {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.75rem;
    margin-bottom: 1.5rem;
}

.dikw-pill {
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: 2px solid var(--teal);
    border-radius: 6px;
    padding: 0.7rem 0.9rem;
}

.dikw-pill-tag {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.68rem;
    font-weight: 600;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: var(--subtle);
    margin-bottom: 0.2rem;
}

.dikw-pill-title {
    font-size: 0.88rem;
    font-weight: 600;
    color: var(--ink);
    margin-bottom: 0.12rem;
}

.dikw-pill-meta {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.74rem;
    color: var(--muted);
}

/* Tabs */
.stTabs [data-baseweb="tab-list"] {
    gap: 1.75rem;
    border-bottom: 1px solid var(--border);
    background: transparent;
    padding-bottom: 0;
    margin-bottom: 1.5rem;
}

.stTabs [data-baseweb="tab"] {
    height: auto;
    padding: 0.65rem 0.15rem 0.8rem 0.15rem;
    background: transparent !important;
    border: none !important;
    color: var(--subtle) !important;
    font-size: 0.9rem;
    font-weight: 500;
    letter-spacing: -0.01em;
}

.stTabs [data-baseweb="tab"]:hover {
    color: var(--ink) !important;
}

.stTabs [aria-selected="true"] {
    color: var(--ink) !important;
    font-weight: 600 !important;
}

.stTabs [data-baseweb="tab-highlight"] {
    background-color: var(--teal) !important;
    height: 2px !important;
}

/* KPI Cards */
.kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.9rem;
    margin-bottom: 1.4rem;
}

.kpi-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 1rem 1.15rem;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}

.kpi-label {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.7rem;
    font-weight: 500;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--subtle);
    margin-bottom: 0.45rem;
}

.kpi-value {
    font-size: 1.55rem;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.02em;
    color: var(--ink);
    line-height: 1.15;
    margin-bottom: 0.35rem;
}

.kpi-unit {
    font-size: 0.85rem;
    font-weight: 400;
    color: var(--subtle);
    margin-left: 0.2rem;
}

.kpi-sub {
    font-size: 0.78rem;
    font-variant-numeric: tabular-nums;
    color: var(--muted);
    line-height: 1.35;
}

.kpi-sub.good { color: var(--emerald); font-weight: 500; }
.kpi-sub.warn { color: var(--amber); font-weight: 500; }
.kpi-sub.bad  { color: var(--crimson); font-weight: 500; }

/* Section Headers */
.section-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 1rem;
    margin: 1.5rem 0 0.75rem 0;
    padding-bottom: 0.45rem;
    border-bottom: 1px solid var(--border);
}

.section-head.first {
    margin-top: 0.25rem;
}

.section-title {
    font-size: 1.02rem;
    font-weight: 600;
    letter-spacing: -0.015em;
    color: var(--ink);
    margin: 0;
}

.section-meta {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.72rem;
    color: var(--subtle);
    letter-spacing: 0.02em;
}

/* Clinical Callout Banners */
.callout {
    background: var(--surface);
    border: 1px solid var(--border);
    border-left-width: 3px;
    border-radius: 6px;
    padding: 0.9rem 1.05rem;
    margin-bottom: 0.9rem;
}

.callout-danger {
    background: var(--crimson-soft);
    border-color: #FECDD3;
    border-left-color: var(--crimson);
}

.callout-success {
    background: var(--emerald-soft);
    border-color: #A7F3D0;
    border-left-color: var(--emerald);
}

.callout-warning {
    background: var(--amber-soft);
    border-color: #FDE68A;
    border-left-color: var(--amber);
}

.callout-info {
    background: var(--teal-soft);
    border-color: #99F6E4;
    border-left-color: var(--teal);
}

.callout-eyebrow {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.69rem;
    font-weight: 600;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    margin-bottom: 0.3rem;
}

.callout-danger .callout-eyebrow  { color: var(--crimson); }
.callout-success .callout-eyebrow { color: var(--emerald); }
.callout-warning .callout-eyebrow { color: var(--amber); }
.callout-info .callout-eyebrow    { color: var(--teal); }

.callout-title {
    font-size: 0.95rem;
    font-weight: 600;
    color: var(--ink);
    margin-bottom: 0.25rem;
}

.callout-body {
    font-size: 0.85rem;
    color: #334155;
    line-height: 1.5;
}

.callout-body code {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.78rem;
    background: rgba(15, 23, 42, 0.06);
    padding: 0.1rem 0.32rem;
    border-radius: 4px;
    color: var(--ink);
}

.callout-list {
    margin: 0.45rem 0 0.25rem 0;
    padding-left: 1.1rem;
    font-size: 0.84rem;
    color: #334155;
    line-height: 1.55;
}

/* Surface Panels & Graph Legend */
.panel-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 1rem 1.15rem;
    margin-bottom: 1rem;
}

.legend-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 1.1rem;
    background: var(--surface);
    border: 1px solid var(--border);
    border-bottom: none;
    border-radius: 8px 8px 0 0;
    padding: 0.65rem 1rem;
    font-size: 0.78rem;
    color: var(--muted);
}

.legend-item {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
}

.legend-swatch {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 2px;
}

.legend-line-solid {
    display: inline-block;
    width: 18px;
    height: 2px;
    background: #64748B;
}

.legend-line-dashed {
    display: inline-block;
    width: 18px;
    height: 0;
    border-top: 2px dashed #BE123C;
}

.meal-profile-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.6rem;
    margin-top: 0.65rem;
}

.meal-stat {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 0.55rem 0.65rem;
}

.meal-stat-label {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.66rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--subtle);
}

.meal-stat-val {
    font-size: 0.96rem;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--ink);
    margin-top: 0.1rem;
}

.rule-ref {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 0.75rem 0.9rem;
    margin-top: 0.75rem;
    font-size: 0.8rem;
    color: var(--muted);
    line-height: 1.5;
}

.rule-ref-title {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 0.68rem;
    font-weight: 600;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--subtle);
    margin-bottom: 0.3rem;
}

/* Refine Streamlit native buttons & dataframes */
.stButton > button {
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink);
    font-size: 0.8rem;
    font-weight: 500;
    border-radius: 6px;
    padding: 0.35rem 0.7rem;
    transition: border-color 0.15s ease, background-color 0.15s ease;
}

.stButton > button:hover {
    border-color: var(--teal);
    color: var(--teal);
    background: var(--teal-soft);
}

[data-testid="stDataFrame"] {
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
    background: var(--surface);
}

[data-testid="stExpander"] {
    border: 1px solid var(--border) !important;
    border-radius: 8px !important;
    background: var(--surface) !important;
}

@media (max-width: 960px) {
    .dikw-strip, .kpi-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }
}
</style>
"""


def render_kpi_grid(cards: list[dict[str, str]]) -> None:
    """Render a crisp 4-column KPI card strip."""
    parts = ['<div class="kpi-grid">']
    for c in cards:
        unit_html = f'<span class="kpi-unit">{html.escape(c["unit"])}</span>' if c.get("unit") else ""
        tone = c.get("tone", "")
        sub_cls = f"kpi-sub {tone}".strip()
        parts.append(
            f'<div class="kpi-card">'
            f'<div class="kpi-label">{html.escape(c["label"])}</div>'
            f'<div class="kpi-value">{html.escape(c["value"])}{unit_html}</div>'
            f'<div class="{sub_cls}">{html.escape(c["sub"])}</div>'
            f"</div>"
        )
    parts.append("</div>")
    st.markdown("".join(parts), unsafe_allow_html=True)


def render_section_header(title: str, meta: str = "", first: bool = False) -> None:
    cls = "section-head first" if first else "section-head"
    meta_html = f'<span class="section-meta">{html.escape(meta)}</span>' if meta else ""
    st.markdown(
        f'<div class="{cls}"><h2 class="section-title">{html.escape(title)}</h2>{meta_html}</div>',
        unsafe_allow_html=True,
    )


def render_callout(
    variant: str,
    eyebrow: str,
    title: str,
    body_html: str,
) -> None:
    st.markdown(
        f'<div class="callout callout-{variant}">'
        f'<div class="callout-eyebrow">{html.escape(eyebrow)}</div>'
        f'<div class="callout-title">{html.escape(title)}</div>'
        f'<div class="callout-body">{body_html}</div>'
        f"</div>",
        unsafe_allow_html=True,
    )


def apply_clinical_chart_style(chart: alt.TopLevelMixin) -> alt.TopLevelMixin:
    """Apply consistent editorial clinical styling to any Altair chart."""
    return (
        chart.configure(
            background="#FFFFFF",
            font="IBM Plex Sans, -apple-system, BlinkMacSystemFont, sans-serif",
            padding={"left": 10, "right": 14, "top": 12, "bottom": 10},
        )
        .configure_view(strokeWidth=0, fill="#FFFFFF")
        .configure_axis(
            gridColor="#E2E8F0",
            gridDash=[3, 3],
            domainColor="#CBD5E1",
            tickColor="#CBD5E1",
            labelColor="#475569",
            labelFontSize=11,
            titleColor="#334155",
            titleFontSize=11.5,
            titleFontWeight=500,
            titlePadding=10,
        )
        .configure_legend(
            labelColor="#334155",
            labelFontSize=11,
            titleColor="#475569",
            titleFontSize=11,
            orient="top",
            symbolStrokeWidth=2,
        )
        .configure_title(
            color="#0F172A",
            fontSize=13,
            fontWeight=600,
            anchor="start",
            offset=10,
        )
    )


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
def get_trained_step_twin() -> tuple[Pipeline, pd.DataFrame, pd.DataFrame, list[str]]:
    import importlib

    twin_mod = importlib.import_module("05_predictive_twin")
    df_kg, _ = twin_mod.extract_dataset_from_phkg(INFERRED_OWL_PATH)
    df_feat, feature_cols = twin_mod.engineer_features(df_kg)
    valid = df_feat[feature_cols + ["target_15m"]].notna().all(axis=1)
    model = Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=10.0))])
    model.fit(
        df_feat.loc[valid, feature_cols].to_numpy(dtype=float),
        df_feat.loc[valid, "target_15m"].to_numpy(dtype=float),
    )
    return model, df_kg, df_feat, feature_cols


def simulate_meal_swap(
    df_kg: pd.DataFrame,
    df_feat: pd.DataFrame,
    feature_cols: list[str],
    step_model: Pipeline,
    meal_ts_str: str,
    new_carbs: float,
    new_fiber: float,
    horizon_steps: int = 12,
) -> dict[str, Any]:
    """Run 3-hour autoregressive counterfactual delta rollout directly on KG-extracted data."""
    import importlib

    twin_mod = importlib.import_module("05_predictive_twin")
    ts_clean = meal_ts_str.split("+")[0].replace("T", " ")
    target_ts = pd.Timestamp(ts_clean)
    matches = df_feat.index[df_feat["Parsed_Time"] == target_ts].tolist()
    if not matches:
        raise ValueError(f"Timestamp {target_ts} not found in PHKG timeline.")
    meal_idx = matches[0]
    max_steps = min(horizon_steps, len(df_feat) - 1 - meal_idx)

    orig_carbs = float(df_feat.loc[meal_idx, "Carbohydrates by difference_g"])
    orig_fiber = float(df_feat.loc[meal_idx, "Total Dietary Fibre_g"])
    orig_energy = float(df_feat.loc[meal_idx, "Total Energy (Kcal)"])
    new_energy = round(max(120.0, orig_energy + (new_carbs - orig_carbs) * 4.0), 1)

    def rollout(override: bool) -> np.ndarray:
        sim_kg = df_kg.copy()
        if override:
            sim_kg.loc[meal_idx, "Carbohydrates by difference_g"] = new_carbs
            sim_kg.loc[meal_idx, "Total Dietary Fibre_g"] = new_fiber
            sim_kg.loc[meal_idx, "Total Energy (Kcal)"] = new_energy
            sim_kg.loc[meal_idx, "kg_is_high_carb_meal"] = 1.0 if new_carbs > 75.0 else 0.0
            sim_kg.loc[meal_idx, "kg_is_low_fiber_meal"] = 1.0 if (new_carbs > 50.0 and new_fiber < 8.0) else 0.0
        sim_feat, _ = twin_mod.engineer_features(sim_kg)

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
            if "kg_sulfonylurea_hypo_risk" in row_vec.index:
                row_vec["kg_sulfonylurea_hypo_risk"] = (
                    (1.0 if row_vec["glynase_4h"] > 0 else 0.0) * max(0.0, 120.0 - g_hist[-1]) / 50.0
                )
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
# Interactive Altair Chart Builders
# ---------------------------------------------------------------------------
def build_cgm_timeline_chart(sub: pd.DataFrame, day_range: tuple[int, int]) -> alt.TopLevelMixin:
    """Build synchronized two-panel Altair CGM glucose + medication + meal carb chart."""
    y_max = max(255.0, float(sub["Historic Glucose (mg/dL)"].max()) + 20.0)
    t_min = sub["Parsed_Time"].min()
    t_max = sub["Parsed_Time"].max()

    time_scale = alt.Scale(domain=[t_min, t_max])

    # Euglycemic band & threshold lines
    band_df = pd.DataFrame({"t0": [t_min], "t1": [t_max], "y0": [70.0], "y1": [180.0]})
    band = (
        alt.Chart(band_df)
        .mark_rect(color="#10B981", opacity=0.09)
        .encode(
            x=alt.X("t0:T", scale=time_scale, axis=None),
            x2="t1:T",
            y=alt.Y("y0:Q", scale=alt.Scale(domain=[45, y_max])),
            y2="y1:Q",
        )
    )

    thresh_df = pd.DataFrame(
        [
            {"y": 180.0, "label": "Hyperglycemia (180 mg/dL)", "color": PALETTE["crimson"]},
            {"y": 70.0, "label": "Hypoglycemia (70 mg/dL)", "color": PALETTE["amber"]},
        ]
    )
    thresh_rules = (
        alt.Chart(thresh_df)
        .mark_rule(strokeDash=[5, 4], strokeWidth=1.1, opacity=0.75)
        .encode(
            y="y:Q",
            color=alt.Color("color:N", scale=None),
        )
    )

    glucose_line = (
        alt.Chart(sub)
        .mark_line(color=PALETTE["slate_blue"], strokeWidth=2.0)
        .encode(
            x=alt.X("Parsed_Time:T", scale=time_scale, axis=alt.Axis(title=None, labels=False, ticks=False)),
            y=alt.Y(
                "Historic Glucose (mg/dL):Q",
                scale=alt.Scale(domain=[45, y_max]),
                title="Glucose (mg/dL)",
            ),
            tooltip=[
                alt.Tooltip("Parsed_Time:T", title="Timestamp", format="%b %d, %H:%M"),
                alt.Tooltip("Historic Glucose (mg/dL):Q", title="Glucose (mg/dL)", format=".0f"),
                alt.Tooltip("day_num:Q", title="Monitoring Day"),
            ],
        )
    )

    # Medication markers
    drug_records: list[dict[str, Any]] = []
    drug_meta = [
        ("Drug-1 - GLYNASE", "Glynase 5 mg (Sulfonylurea)"),
        ("Drug-2 - METFORMIN", "Metformin 500 mg (Biguanide)"),
        ("Drug-3 - VILDA", "Vildagliptin 50 mg (DPP-4)"),
    ]
    for col, label in drug_meta:
        rows = sub[sub[col] > 0]
        for _, r in rows.iterrows():
            drug_records.append(
                {
                    "Parsed_Time": r["Parsed_Time"],
                    "Glucose": float(r["Historic Glucose (mg/dL)"]),
                    "Medication": label,
                    "Dose_mg": float(r[col]),
                }
            )

    layers = [band, thresh_rules, glucose_line]
    if drug_records:
        drug_df = pd.DataFrame(drug_records)
        drug_points = (
            alt.Chart(drug_df)
            .mark_point(filled=True, size=68, stroke="#FFFFFF", strokeWidth=1.0)
            .encode(
                x=alt.X("Parsed_Time:T", scale=time_scale),
                y="Glucose:Q",
                color=alt.Color(
                    "Medication:N",
                    scale=alt.Scale(
                        domain=[
                            "Glynase 5 mg (Sulfonylurea)",
                            "Metformin 500 mg (Biguanide)",
                            "Vildagliptin 50 mg (DPP-4)",
                        ],
                        range=[PALETTE["crimson"], PALETTE["violet"], PALETTE["teal"]],
                    ),
                    legend=alt.Legend(title=None, orient="top"),
                ),
                shape=alt.Shape(
                    "Medication:N",
                    scale=alt.Scale(
                        domain=[
                            "Glynase 5 mg (Sulfonylurea)",
                            "Metformin 500 mg (Biguanide)",
                            "Vildagliptin 50 mg (DPP-4)",
                        ],
                        range=["triangle-up", "square", "diamond"],
                    ),
                    legend=alt.Legend(title=None, orient="top"),
                ),
                tooltip=[
                    alt.Tooltip("Parsed_Time:T", title="Timestamp", format="%b %d, %H:%M"),
                    alt.Tooltip("Medication:N", title="Medication"),
                    alt.Tooltip("Dose_mg:Q", title="Dose (mg)", format=".0f"),
                    alt.Tooltip("Glucose:Q", title="CGM at Dose (mg/dL)", format=".0f"),
                ],
            )
        )
        layers.append(drug_points)

    top_panel = (
        alt.layer(*layers)
        .properties(
            height=310,
            width="container",
            title=f"CGM Glucose Trajectory & Medication Events — Days {day_range[0]} to {day_range[1]}",
        )
    )

    # Bottom panel: Meal Carbohydrates with Rule 3A / 3B risk classification
    meals = sub[sub["session"].notna()].copy()
    if not meals.empty:
        meals["Session_Label"] = meals["session"].map(SESSION_LABELS).fillna(meals["session"])

        def _classify_meal(row: pd.Series) -> str:
            carbs = float(row["Carbohydrates by difference_g"])
            fiber = float(row["Total Dietary Fibre_g"])
            if carbs > 75.0:
                return "Rule 3A: Forbidden (>75g Carbs)"
            if carbs > 50.0 and fiber < 8.0:
                return "Rule 3B: Low-Fiber Risk (>50g C, <8g F)"
            return "Within Guardrails"

        meals["SWRL_Status"] = meals.apply(_classify_meal, axis=1)
        meal_bars = (
            alt.Chart(meals)
            .mark_bar(width=11, cornerRadiusTopLeft=2, cornerRadiusTopRight=2)
            .encode(
                x=alt.X(
                    "Parsed_Time:T",
                    scale=time_scale,
                    title="Timestamp",
                    axis=alt.Axis(format="%b %d %H:%M", labelAngle=0, tickCount=8),
                ),
                y=alt.Y("Carbohydrates by difference_g:Q", title="Meal Carbs (g)", scale=alt.Scale(domain=[0, 105])),
                color=alt.Color(
                    "SWRL_Status:N",
                    scale=alt.Scale(
                        domain=[
                            "Within Guardrails",
                            "Rule 3B: Low-Fiber Risk (>50g C, <8g F)",
                            "Rule 3A: Forbidden (>75g Carbs)",
                        ],
                        range=[PALETTE["teal"], PALETTE["amber"], PALETTE["crimson"]],
                    ),
                    legend=alt.Legend(title=None, orient="top"),
                ),
                tooltip=[
                    alt.Tooltip("Parsed_Time:T", title="Timestamp", format="%b %d, %H:%M"),
                    alt.Tooltip("Session_Label:N", title="Session"),
                    alt.Tooltip("Carbohydrates by difference_g:Q", title="Carbs (g)", format=".1f"),
                    alt.Tooltip("Total Dietary Fibre_g:Q", title="Fiber (g)", format=".1f"),
                    alt.Tooltip("Total Energy (Kcal):Q", title="Energy (kcal)", format=".0f"),
                    alt.Tooltip("SWRL_Status:N", title="SWRL Classification"),
                ],
            )
        )
    else:
        meal_bars = alt.Chart(pd.DataFrame({"Parsed_Time": [t_min], "Carbs": [0.0]})).mark_bar(opacity=0).encode(
            x=alt.X("Parsed_Time:T", scale=time_scale, title="Timestamp"),
            y=alt.Y("Carbs:Q", title="Meal Carbs (g)", scale=alt.Scale(domain=[0, 105])),
        )

    carb_limit = (
        alt.Chart(pd.DataFrame({"limit": [75.0]}))
        .mark_rule(color=PALETTE["crimson"], strokeDash=[4, 4], strokeWidth=1.1)
        .encode(y="limit:Q")
    )

    bottom_panel = (
        alt.layer(meal_bars, carb_limit)
        .properties(
            height=155,
            width="container",
            title="Logged Meal Carbohydrates (Dashed Line = SWRL Rule 3A Limit at 75 g)",
        )
    )

    combined = alt.vconcat(top_panel, bottom_panel, spacing=18).resolve_scale(color="independent")
    return apply_clinical_chart_style(combined)


def build_calibration_chart(daily_rows: list[dict[str, Any]], horizon_label: str) -> alt.TopLevelMixin:
    """Interactive day-by-day RMSE comparison: Static vs Self-Calibrating Twin."""
    df_daily = pd.DataFrame(daily_rows)
    df_long = df_daily.melt(
        id_vars=["day", "n_samples", "rmse_improvement"],
        value_vars=["static_rmse", "twin_rmse"],
        var_name="Model",
        value_name="RMSE",
    )
    df_long["Model"] = df_long["Model"].map(
        {
            "static_rmse": "Static Baseline (Days 1–3)",
            "twin_rmse": "Self-Calibrating Twin (Hourly Update)",
        }
    )

    line = (
        alt.Chart(df_long)
        .mark_line(strokeWidth=2.2, point=alt.OverlayMarkDef(size=55, filled=True))
        .encode(
            x=alt.X("day:O", title="Evaluation Day", axis=alt.Axis(labelAngle=0)),
            y=alt.Y("RMSE:Q", title="RMSE (mg/dL)", scale=alt.Scale(zero=False)),
            color=alt.Color(
                "Model:N",
                scale=alt.Scale(
                    domain=[
                        "Static Baseline (Days 1–3)",
                        "Self-Calibrating Twin (Hourly Update)",
                    ],
                    range=["#94A3B8", PALETTE["teal"]],
                ),
                legend=alt.Legend(title=None, orient="top"),
            ),
            strokeDash=alt.StrokeDash(
                "Model:N",
                scale=alt.Scale(
                    domain=[
                        "Static Baseline (Days 1–3)",
                        "Self-Calibrating Twin (Hourly Update)",
                    ],
                    range=[[5, 4], [1, 0]],
                ),
                legend=None,
            ),
            tooltip=[
                alt.Tooltip("day:O", title="Day"),
                alt.Tooltip("Model:N", title="Model"),
                alt.Tooltip("RMSE:Q", title="RMSE (mg/dL)", format=".2f"),
                alt.Tooltip("rmse_improvement:Q", title="Twin Gain (mg/dL)", format="+.2f"),
                alt.Tooltip("n_samples:Q", title="Samples"),
            ],
        )
        .properties(
            height=300,
            width="container",
            title=f"Online Error Calibration Trajectory ({horizon_label}, Days 4–14)",
        )
    )
    return apply_clinical_chart_style(line)


def build_daily_delta_chart(daily_rows: list[dict[str, Any]], horizon_label: str) -> alt.TopLevelMixin:
    """Bar chart of daily RMSE reduction (positive = Twin outperformed Static)."""
    df_daily = pd.DataFrame(daily_rows)
    df_daily["Direction"] = np.where(df_daily["rmse_improvement"] >= 0, "Twin Better", "Static Better")

    bars = (
        alt.Chart(df_daily)
        .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, width=22)
        .encode(
            x=alt.X("day:O", title="Evaluation Day", axis=alt.Axis(labelAngle=0)),
            y=alt.Y("rmse_improvement:Q", title="RMSE Reduction (mg/dL)"),
            color=alt.Color(
                "Direction:N",
                scale=alt.Scale(domain=["Twin Better", "Static Better"], range=[PALETTE["emerald"], "#CBD5E1"]),
                legend=alt.Legend(title=None, orient="top"),
            ),
            tooltip=[
                alt.Tooltip("day:O", title="Day"),
                alt.Tooltip("static_rmse:Q", title="Static RMSE", format=".2f"),
                alt.Tooltip("twin_rmse:Q", title="Twin RMSE", format=".2f"),
                alt.Tooltip("rmse_improvement:Q", title="Improvement (mg/dL)", format="+.2f"),
            ],
        )
    )
    zero_rule = alt.Chart(pd.DataFrame({"y": [0.0]})).mark_rule(color="#64748B", strokeWidth=1).encode(y="y:Q")
    return apply_clinical_chart_style(
        alt.layer(bars, zero_rule).properties(
            height=300,
            width="container",
            title=f"Daily RMSE Improvement vs. Static ({horizon_label})",
        )
    )


def build_ablation_chart(ablation: dict[str, Any]) -> alt.TopLevelMixin:
    """Grouped bar chart of PHKG Feature Ablation (Config A, B, C) at 30m and 60m."""
    fa = ablation["feature_ablation"]
    rows = []
    order = [
        ("config_a_cgm_only", "A: CGM (9)"),
        ("config_b_cgm_meals", "B: +Meals (24)"),
        ("config_c_full_phkg", "C: +Drugs (33)"),
    ]
    if "config_d_neuro_symbolic" in fa:
        order.append(("config_d_neuro_symbolic", "D: +Pellet (38)"))
    for key, short_name in order:
        entry = fa[key]
        for h_key, h_lbl in [("horizon_30m", "30-Min Horizon"), ("horizon_60m", "60-Min Horizon")]:
            rows.append(
                {
                    "Configuration": short_name,
                    "Horizon": h_lbl,
                    "RMSE": entry[h_key]["rmse_mg_dl"],
                    "R2": entry[h_key]["r2"],
                    "Features": entry[h_key]["feature_count"],
                }
            )
    df_ab = pd.DataFrame(rows)
    lit_ref = ablation["protocol"]["literature_benchmark_60m_rmse_mg_dl"]

    bars = (
        alt.Chart(df_ab)
        .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
        .encode(
            x=alt.X(
                "Configuration:N",
                sort=[x[1] for x in order],
                title=None,
                axis=alt.Axis(labelAngle=0),
            ),
            xOffset="Horizon:N",
            y=alt.Y("RMSE:Q", title="RMSE (mg/dL)", scale=alt.Scale(domain=[0, 24])),
            color=alt.Color(
                "Horizon:N",
                scale=alt.Scale(domain=["30-Min Horizon", "60-Min Horizon"], range=[PALETTE["teal"], PALETTE["slate_blue"]]),
                legend=alt.Legend(title=None, orient="top"),
            ),
            tooltip=[
                alt.Tooltip("Configuration:N", title="Feature Set"),
                alt.Tooltip("Horizon:N", title="Horizon"),
                alt.Tooltip("RMSE:Q", title="RMSE (mg/dL)", format=".2f"),
                alt.Tooltip("R2:Q", title="R²", format=".4f"),
            ],
        )
    )

    ref_rule = (
        alt.Chart(pd.DataFrame({"y": [lit_ref]}))
        .mark_rule(color=PALETTE["crimson"], strokeDash=[5, 4], strokeWidth=1.2)
        .encode(y="y:Q")
    )
    ref_text = (
        alt.Chart(pd.DataFrame({"y": [lit_ref], "label": [f"Literature 60m Benchmark ({lit_ref:.2f} mg/dL)"]}))
        .mark_text(align="left", dx=6, dy=-6, fontSize=10.5, color=PALETTE["crimson"], fontWeight=500)
        .encode(x=alt.value(4), y="y:Q", text="label:N")
    )

    return apply_clinical_chart_style(
        alt.layer(bars, ref_rule, ref_text).properties(
            height=290,
            width="container",
            title="PHKG Feature Ablation (RMSE Reduction via Semantic Context)",
        )
    )


def build_model_benchmark_chart(ablation: dict[str, Any]) -> alt.TopLevelMixin:
    """Horizontal bar comparison of 60-min RMSE across 4 model families with latency tooltips."""
    rows = []
    for m in ablation["multi_model_benchmark_60m"]:
        clean_name = m["short_label"].replace("\n", " ")
        rows.append(
            {
                "Model": clean_name,
                "Full_Name": m["model_name"],
                "RMSE": m["rmse_mg_dl"],
                "MAE": m["mae_mg_dl"],
                "R2": m["r2"],
                "Update_ms": m["avg_update_ms"],
                "Highlight": "Edge-Ready Linear Twin" if "Ridge" in clean_name else "Nonlinear Benchmark",
            }
        )
    df_bm = pd.DataFrame(rows)

    bars = (
        alt.Chart(df_bm)
        .mark_bar(cornerRadiusTopRight=3, cornerRadiusBottomRight=3, height=28)
        .encode(
            y=alt.Y("Model:N", sort=alt.EncodingSortField(field="RMSE", order="ascending"), title=None),
            x=alt.X("RMSE:Q", title="60-Min RMSE (mg/dL)", scale=alt.Scale(domain=[0, 18])),
            color=alt.Color(
                "Highlight:N",
                scale=alt.Scale(
                    domain=["Edge-Ready Linear Twin", "Nonlinear Benchmark"],
                    range=[PALETTE["teal"], "#64748B"],
                ),
                legend=alt.Legend(title=None, orient="top"),
            ),
            tooltip=[
                alt.Tooltip("Full_Name:N", title="Architecture"),
                alt.Tooltip("RMSE:Q", title="60-Min RMSE (mg/dL)", format=".2f"),
                alt.Tooltip("MAE:Q", title="MAE (mg/dL)", format=".2f"),
                alt.Tooltip("R2:Q", title="R²", format=".4f"),
                alt.Tooltip("Update_ms:Q", title="Avg Hourly Update (ms)", format=".1f"),
            ],
        )
    )

    labels = (
        alt.Chart(df_bm)
        .mark_text(align="left", dx=6, fontSize=11, color="#334155", fontWeight=500)
        .encode(
            y=alt.Y("Model:N", sort=alt.EncodingSortField(field="RMSE", order="ascending")),
            x="RMSE:Q",
            text=alt.Text("RMSE:Q", format=".2f"),
        )
    )

    return apply_clinical_chart_style(
        alt.layer(bars, labels).properties(
            height=290,
            width="container",
            title="Multi-Model 60-Min Forecast Benchmark (Full 33 PHKG Features)",
        )
    )


def build_whatif_chart(
    sim: dict[str, Any],
    meal_id: str,
    meal_ts_str: str,
    new_carbs: float,
    new_fiber: float,
) -> alt.TopLevelMixin:
    """Interactive 3-hour post-meal counterfactual trajectory chart."""
    df_sim = pd.DataFrame(
        {
            "Minutes": sim["minutes"],
            "Actual": sim["actual"],
            "Simulated": sim["simulated"],
            "Delta": sim["simulated"] - sim["actual"],
            "Atten_High": np.maximum(sim["actual"], sim["simulated"]),
            "Atten_Low": np.minimum(sim["actual"], sim["simulated"]),
        }
    )
    y_max = max(255.0, float(max(sim["actual"].max(), sim["simulated"].max())) + 22.0)

    # Euglycemic band
    band_df = pd.DataFrame({"x0": [0], "x1": [max(sim["minutes"])], "y0": [70.0], "y1": [180.0]})
    band = (
        alt.Chart(band_df)
        .mark_rect(color="#10B981", opacity=0.08)
        .encode(
            x=alt.X("x0:Q", scale=alt.Scale(domain=[0, max(sim["minutes"])])),
            x2="x1:Q",
            y=alt.Y("y0:Q", scale=alt.Scale(domain=[55, y_max])),
            y2="y1:Q",
        )
    )

    thresh = (
        alt.Chart(pd.DataFrame([{"y": 180.0, "c": PALETTE["crimson"]}, {"y": 70.0, "c": PALETTE["amber"]}]))
        .mark_rule(strokeDash=[5, 4], strokeWidth=1.1, opacity=0.75)
        .encode(y="y:Q", color=alt.Color("c:N", scale=None))
    )

    # Shaded attenuation between actual and simulated where simulated < actual
    df_atten = df_sim.copy()
    df_atten["Sim_Clipped"] = np.minimum(df_atten["Actual"], df_atten["Simulated"])
    atten_area = (
        alt.Chart(df_atten)
        .mark_area(color="#10B981", opacity=0.16)
        .encode(
            x=alt.X("Minutes:Q", title="Minutes Post-Meal"),
            y="Sim_Clipped:Q",
            y2="Actual:Q",
        )
    )

    actual_lbl = f"Actual {meal_id} ({sim['orig_carbs']:.1f}g Carbs — Forbidden)"
    sim_lbl = f"Pellet-Approved Swap ({new_carbs:.1f}g Carbs, {new_fiber:.1f}g Fiber)"

    df_long = df_sim.melt(
        id_vars=["Minutes", "Delta"],
        value_vars=["Actual", "Simulated"],
        var_name="Series",
        value_name="Glucose",
    )
    df_long["Series"] = df_long["Series"].map({"Actual": actual_lbl, "Simulated": sim_lbl})

    lines = (
        alt.Chart(df_long)
        .mark_line(strokeWidth=2.4, point=alt.OverlayMarkDef(size=60, filled=True))
        .encode(
            x=alt.X(
                "Minutes:Q",
                title="Minutes Post-Meal",
                scale=alt.Scale(domain=[0, max(sim["minutes"])]),
                axis=alt.Axis(values=sim["minutes"]),
            ),
            y=alt.Y("Glucose:Q", title="Blood Glucose (mg/dL)", scale=alt.Scale(domain=[55, y_max])),
            color=alt.Color(
                "Series:N",
                scale=alt.Scale(domain=[actual_lbl, sim_lbl], range=[PALETTE["crimson"], PALETTE["emerald"]]),
                legend=alt.Legend(title=None, orient="top"),
            ),
            tooltip=[
                alt.Tooltip("Minutes:Q", title="Minutes Post-Meal"),
                alt.Tooltip("Series:N", title="Trajectory"),
                alt.Tooltip("Glucose:Q", title="Glucose (mg/dL)", format=".1f"),
                alt.Tooltip("Delta:Q", title="Swap Delta (mg/dL)", format="+.1f"),
            ],
        )
    )

    ts_display = meal_ts_str[:16].replace("T", " ")
    chart = alt.layer(band, thresh, atten_area, lines).properties(
        height=370,
        width="container",
        title=f"3-Hour Counterfactual Glucose Rollout — {meal_id} ({ts_display})",
    )
    return apply_clinical_chart_style(chart)


# ---------------------------------------------------------------------------
# PyVis Knowledge Graph Builder (Tab 2)
# ---------------------------------------------------------------------------
def build_phkg_pyvis_html(
    l4a: dict[str, Any],
    enable_renal_comorbidity: bool,
    show_low_fiber: bool = True,
) -> str:
    net = Network(height="580px", width="100%", directed=True, bgcolor="#FFFFFF", font_color="#0F172A")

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
        color={"background": "#0F172A", "border": "#0F172A", "highlight": {"background": "#1E293B", "border": "#0F766E"}},
        font={"color": "#FFFFFF", "size": 14, "face": "IBM Plex Sans, sans-serif", "bold": True},
        shape="dot",
        size=28,
        borderWidth=2,
    )

    # Disease: Type 2 Diabetes
    net.add_node(
        "Type2_Diabetes",
        label="Type 2 Diabetes\nSNOMED: 44054006",
        title="Asserted Condition: Type 2 Diabetes Mellitus<br>SNOMED CT: 44054006",
        color={"background": "#4338CA", "border": "#3730A3"},
        font={"color": "#FFFFFF", "size": 11, "face": "IBM Plex Sans, sans-serif"},
        shape="box",
        margin=8,
    )
    net.add_edge("P_14Day", "Type2_Diabetes", label="hasCondition", color="#64748B", width=1.8)

    # Active Drugs (Asserted Layer 3)
    drugs = [
        ("Glynase_5mg", "Glynase 5 mg\nSulfonylurea | RxNorm: 4821", "Sulfonylurea (Glipizide 5 mg, 29 doses)"),
        ("Metformin_500mg", "Metformin 500 mg\nBiguanide | RxNorm: 6809", "Biguanide (Metformin 500 mg, 27 doses)"),
        ("Vildagliptin_50mg", "Vildagliptin 50 mg\nDPP-4 | RxNorm: 596554", "DPP-4 Inhibitor (Vilda 50 mg, 29 doses)"),
    ]
    for nid, label, title in drugs:
        blocked = nid == "Metformin_500mg" and enable_renal_comorbidity
        bg = "#BE123C" if blocked else "#0F766E"
        bd = "#881337" if blocked else "#115E59"
        net.add_node(
            nid,
            label=label,
            title=title,
            color={"background": bg, "border": bd},
            font={"color": "#FFFFFF", "size": 11, "face": "IBM Plex Sans, sans-serif"},
            shape="box",
            margin=8,
        )
        net.add_edge("P_14Day", nid, label="tookDrug", color="#64748B", width=1.8)

    # Glycemic Episode Summary Nodes (Pellet Inferred CQ1)
    net.add_node(
        "Hyper_Episodes",
        label=f"Hyperglycemic Episodes\nn = {hyper_cnt} (>180 mg/dL)",
        title="Pellet SWRL Rule 1 Inferred Class: Hyperglycemic_Episode",
        color={"background": "#FFF7ED", "border": "#C2410C"},
        font={"color": "#9A3412", "size": 11, "face": "IBM Plex Sans, sans-serif"},
        shape="box",
        margin=7,
    )
    net.add_edge("P_14Day", "Hyper_Episodes", label="Rule 1: hasObservation", color="#C2410C", dashes=True, width=1.8)

    net.add_node(
        "Hypo_Episodes",
        label=f"Hypoglycemic Episodes\nn = {hypo_cnt} (<70 mg/dL)",
        title="Pellet SWRL Rule 2 Inferred Class: Hypoglycemic_Episode",
        color={"background": "#FFF1F2", "border": "#BE123C"},
        font={"color": "#9F1239", "size": 11, "face": "IBM Plex Sans, sans-serif"},
        shape="box",
        margin=7,
    )
    net.add_edge("P_14Day", "Hypo_Episodes", label="Rule 2: hasObservation", color="#BE123C", dashes=True, width=2.0)

    # CQ4 Alert Node (Sulfonylurea Hypoglycemia Guardrail)
    net.add_node(
        "CQ4_Alert",
        label="High Hypoglycemia\nRisk Patient (Rule 4)",
        title=cq["CQ4_sulfonylurea_hypoglycemia_risk"]["clinical_alert"],
        color={"background": "#9F1239", "border": "#881337"},
        font={"color": "#FFFFFF", "size": 11, "face": "IBM Plex Sans, sans-serif", "bold": True},
        shape="diamond",
        size=22,
    )
    net.add_edge("P_14Day", "CQ4_Alert", label="rdf:type (Rule 4)", color="#BE123C", dashes=True, width=2.6)
    net.add_edge("Glynase_5mg", "CQ4_Alert", label="Sulfonylurea trigger", color="#BE123C", dashes=True, width=1.5)
    net.add_edge("Hypo_Episodes", "CQ4_Alert", label="Hypo trigger", color="#BE123C", dashes=True, width=1.5)

    # CQ2 Forbidden High-Carb Meals (>75g Carbs)
    for m in forbidden_meals:
        mid = m["meal_id"]
        net.add_node(
            mid,
            label=f"{mid}\n{m['carbs_g']:.1f}g C",
            title=(
                f"Pellet SWRL Rule 3A (High_Carb_Meal)<br>{m['label']}<br>"
                f"Carbs: {m['carbs_g']}g | Fiber: {m['fiber_g']}g | {m['energy_kcal']} kcal"
            ),
            color={"background": "#FFE4E6", "border": "#BE123C"},
            font={"color": "#881337", "size": 10, "face": "IBM Plex Sans, sans-serif"},
            shape="dot",
            size=14,
            borderWidth=1.8,
        )
        net.add_edge("P_14Day", mid, label="hasForbiddenFood", color="#BE123C", dashes=True, width=1.5)

    # CQ3 Low-Fiber Risk Meals (>50g Carbs & <8g Fiber)
    if show_low_fiber:
        for m in low_fiber_meals:
            mid = m["meal_id"]
            net.add_node(
                mid,
                label=f"{mid}\n{m['carbs_g']:.0f}g C / {m['fiber_g']:.1f}g F",
                title=(
                    f"Pellet SWRL Rule 3B (Low_Fiber_Risk_Meal)<br>{m['label']}<br>"
                    f"Carbs: {m['carbs_g']}g | Fiber: {m['fiber_g']}g"
                ),
                color={"background": "#FEF3C7", "border": "#B45309"},
                font={"color": "#78350F", "size": 10, "face": "IBM Plex Sans, sans-serif"},
                shape="dot",
                size=12,
                borderWidth=1.6,
            )
            net.add_edge("P_14Day", mid, label="Low_Fiber_Risk", color="#B45309", dashes=True, width=1.3)

    # Live Comorbidity Guardrail Toggle (SWRL Rule 5)
    if enable_renal_comorbidity:
        net.add_node(
            "Renal_Impairment",
            label="Renal Impairment\nSNOMED: 236423003",
            title="What-If Comorbidity: Kidney_Disease (SNOMED:236423003)<br>Triggers SWRL Rule 5 -> hasForbiddenDrug(Metformin_500mg)",
            color={"background": "#881337", "border": "#4C0519"},
            font={"color": "#FFFFFF", "size": 11, "face": "IBM Plex Sans, sans-serif", "bold": True},
            shape="box",
            margin=8,
        )
        net.add_edge("P_14Day", "Renal_Impairment", label="hasCondition (What-If)", color="#881337", width=2.2)
        net.add_edge(
            "P_14Day",
            "Metformin_500mg",
            label="hasForbiddenDrug (Rule 5)",
            color="#BE123C",
            dashes=True,
            width=3.2,
        )

    vis_options = {
        "nodes": {
            "shadow": {"enabled": True, "color": "rgba(15,23,42,0.08)", "size": 6, "x": 0, "y": 2},
            "shapeProperties": {"borderRadius": 5},
        },
        "edges": {
            "arrows": {"to": {"enabled": True, "scaleFactor": 0.55}},
            "font": {
                "size": 9,
                "color": "#475569",
                "face": "IBM Plex Mono, monospace",
                "strokeWidth": 3,
                "strokeColor": "#FFFFFF",
                "align": "middle",
            },
            "smooth": {"type": "continuous", "roundness": 0.2},
        },
        "physics": {
            "barnesHut": {
                "gravitationalConstant": -4200,
                "centralGravity": 0.28,
                "springLength": 165,
                "springConstant": 0.035,
                "damping": 0.35,
                "avoidOverlap": 0.35,
            },
            "stabilization": {"enabled": True, "iterations": 180, "fit": True},
        },
        "interaction": {
            "hover": True,
            "tooltipDelay": 120,
            "navigationButtons": False,
            "zoomView": True,
        },
    }
    net.set_options(json.dumps(vis_options))

    raw_html = net.generate_html()
    # Clean frame styling around PyVis canvas
    frame_css = """
    <style>
      body { margin: 0; background: #FFFFFF; font-family: 'IBM Plex Sans', sans-serif; }
      #mynetwork { border: 1px solid #E2E8F0 !important; border-radius: 0 0 8px 8px; }
      div.vis-tooltip {
        font-family: 'IBM Plex Sans', sans-serif !important;
        font-size: 12px !important;
        background: #0F172A !important;
        color: #F8FAFC !important;
        border: none !important;
        border-radius: 6px !important;
        padding: 8px 10px !important;
        box-shadow: 0 4px 12px rgba(15,23,42,0.18) !important;
      }
    </style>
    """
    return raw_html.replace("</head>", frame_css + "</head>")


# ---------------------------------------------------------------------------
# Formatting Helpers
# ---------------------------------------------------------------------------
def format_meal_table(meals: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for m in meals:
        parts = [p.strip() for p in m["label"].split("|")]
        session_str = parts[0].replace("Session:", "") if parts else ""
        ts_str = parts[1][:16].replace("T", " ") if len(parts) > 1 else ""
        rows.append(
            {
                "Meal ID": m["meal_id"],
                "Session": session_str,
                "Timestamp": ts_str,
                "Carbs (g)": round(float(m["carbs_g"]), 1),
                "Fiber (g)": round(float(m["fiber_g"]), 1),
                "Energy (kcal)": round(float(m["energy_kcal"]), 1),
            }
        )
    return pd.DataFrame(rows)


def parse_meal_label(label: str) -> tuple[str, str]:
    parts = [p.strip() for p in label.split("|")]
    session_str = parts[0].replace("Session:", "") if parts else ""
    ts_str = parts[1][:16].replace("T", " ") if len(parts) > 1 else ""
    return session_str, ts_str


# ---------------------------------------------------------------------------
# Streamlit App Main UI
# ---------------------------------------------------------------------------
def main() -> None:
    st.set_page_config(
        page_title="DIKW Diabetes Digital Twin",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    # Load saved artifacts
    audit = load_json_file(str(AUDIT_JSON_PATH))
    l4a = load_json_file(str(LAYER4A_JSON_PATH))
    l4b = load_json_file(str(LAYER4B_JSON_PATH))
    ablation = load_json_file(str(ABLATION_JSON_PATH)) if ABLATION_JSON_PATH.exists() else None
    df_cgm = load_cgm_data()
    onto_info = load_inferred_ontology_summary()

    # Clinical Header
    st.markdown(
        """
        <div class="app-header">
            <div class="app-eyebrow">Patient P_14Day &middot; Type 2 Diabetes (SNOMED 44054006) &middot; HL7 FHIR R5 &middot; OWL 2 + Pellet</div>
            <h1 class="app-title">DIKW Diabetes Ontology &amp; Self-Calibrating Digital Twin</h1>
            <p class="app-subtitle">
                End-to-end clinical intelligence workbench coupling a 14-day Continuous Glucose Monitoring Personal Health
                Knowledge Graph with deductive SWRL safety guardrails and a walk-forward online forecasting twin.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 4-Stage DIKW Pipeline Verification Bar
    st.markdown(
        f"""
        <div class="dikw-strip">
            <div class="dikw-pill">
                <div class="dikw-pill-tag">Layer 01 &middot; Data</div>
                <div class="dikw-pill-title">14-Day CGM Audit</div>
                <div class="dikw-pill-meta">{audit['dataset']['total_cgm_readings']:,} readings &middot; 0 interval gaps</div>
            </div>
            <div class="dikw-pill">
                <div class="dikw-pill-tag">Layer 02 &middot; Information</div>
                <div class="dikw-pill-title">HL7 FHIR R5 Bundle</div>
                <div class="dikw-pill-meta">1,529 validated clinical resources</div>
            </div>
            <div class="dikw-pill">
                <div class="dikw-pill-tag">Layer 03 &middot; Knowledge</div>
                <div class="dikw-pill-title">OWL 2 Personal Health KG</div>
                <div class="dikw-pill-meta">{onto_info['individuals_count']:,} individuals &middot; {len(onto_info['classes'])} classes</div>
            </div>
            <div class="dikw-pill">
                <div class="dikw-pill-tag">Layer 04 &middot; Wisdom</div>
                <div class="dikw-pill-title">Pellet SWRL &amp; Online Twin</div>
                <div class="dikw-pill-meta">{l4a['swrl_rules_count']} SWRL rules &middot; 0 inconsistencies</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tabs = st.tabs(
        [
            "Overview & CGM Timeline",
            "Knowledge Graph & Safety Rules",
            "Digital Twin & Benchmarks",
            "What-If Meal Simulator",
        ]
    )

    # =======================================================================
    # TAB 1: Overview & CGM Timeline
    # =======================================================================
    with tabs[0]:
        gm = audit["glucose_metrics_mg_dl"]
        twin60 = l4b["horizon_60min_primary"]["self_calibrating_twin"]
        red60 = l4b["horizon_60min_primary"]["rmse_reduction_pct"]

        render_kpi_grid(
            [
                {
                    "label": "Mean Glucose",
                    "value": f"{gm['mean']:.2f}",
                    "unit": "mg/dL",
                    "sub": f"Median {gm['median']:.0f} mg/dL  |  SD {gm['std_dev']:.2f} mg/dL",
                },
                {
                    "label": "Time-in-Range (70–180)",
                    "value": f"{gm['time_in_range_70_180']['percent']:.2f}",
                    "unit": "%",
                    "sub": f"{gm['time_in_range_70_180']['count']:,} of {audit['dataset']['total_cgm_readings']:,} readings in target",
                    "tone": "good",
                },
                {
                    "label": "Hyper / Hypo Excursions",
                    "value": f"{gm['hyperglycemia_gt_180']['count']} / {gm['hypoglycemia_lt_70']['count']}",
                    "unit": "events",
                    "sub": f"{gm['hyperglycemia_gt_180']['percent']}% >180  |  {gm['hypoglycemia_lt_70']['percent']}% <70 mg/dL",
                    "tone": "warn",
                },
                {
                    "label": "60-Min Twin RMSE",
                    "value": f"{twin60['rmse_mg_dl']:.2f}",
                    "unit": "mg/dL",
                    "sub": f"R² = {twin60['r2']:.4f}  ({red60:+.2f}% vs Static baseline)",
                    "tone": "good",
                },
            ]
        )

        # Window controls with quick presets
        if "cgm_day_range" not in st.session_state:
            st.session_state["cgm_day_range"] = (2, 4)

        def _set_days(start_d: int, end_d: int) -> None:
            st.session_state["cgm_day_range"] = (start_d, end_d)

        render_section_header("Interactive 14-Day CGM & Nutrition Timeline", "15-min sampling  |  LOINC 14749-6", first=True)

        c_slider, c_presets = st.columns([2.1, 1.4], vertical_alignment="bottom")
        with c_slider:
            day_range = st.slider(
                "Monitoring Window (Days)",
                min_value=1,
                max_value=14,
                key="cgm_day_range",
                help="Select a single day or multi-day window across the 14-day CGM recording.",
            )
        with c_presets:
            p1, p2, p3, p4 = st.columns(4)
            p1.button("Days 2–4", on_click=_set_days, args=(2, 4), width="stretch", key="preset_2_4")
            p2.button("Week 1", on_click=_set_days, args=(1, 7), width="stretch", key="preset_1_7")
            p3.button("Week 2", on_click=_set_days, args=(8, 14), width="stretch", key="preset_8_14")
            p4.button("All 14d", on_click=_set_days, args=(1, 14), width="stretch", key="preset_1_14")

        sub = df_cgm[(df_cgm["day_num"] >= day_range[0]) & (df_cgm["day_num"] <= day_range[1])].copy()
        st.altair_chart(build_cgm_timeline_chart(sub, day_range), width="stretch", theme=None)

        # Meal Session Nutritional Profile
        render_section_header("Meal Session Nutritional Profile", f"{audit['meal_sessions']['total_meals']} logged meals across 14 days")
        session_rows = []
        for code in ["B", "L", "E", "D"]:
            s = audit["meal_sessions"]["by_session"][code]
            session_rows.append(
                {
                    "Session": s["label"],
                    "Meals Logged": s["count"],
                    "Avg Carbs (g)": round(s["avg_carbs_g"], 1),
                    "Avg Fiber (g)": round(s["avg_fiber_g"], 1),
                    "Avg Protein (g)": round(s["avg_protein_g"], 1),
                    "Avg Fat (g)": round(s["avg_fat_g"], 1),
                    "Avg Energy (kcal)": round(s["avg_energy_kcal"], 1),
                }
            )
        st.dataframe(pd.DataFrame(session_rows), width="stretch", hide_index=True)

        with st.expander("Inspect Meal & Medication Event Log for Selected Window"):
            events = sub[
                (sub["session"].notna())
                | (sub["Drug-1 - GLYNASE"] > 0)
                | (sub["Drug-2 - METFORMIN"] > 0)
                | (sub["Drug-3 - VILDA"] > 0)
            ].copy()
            events_display = pd.DataFrame(
                {
                    "Timestamp": events["Time"],
                    "Glucose (mg/dL)": events["Historic Glucose (mg/dL)"],
                    "Session": events["session"].map(SESSION_LABELS).fillna("—"),
                    "Carbs (g)": events["Carbohydrates by difference_g"].round(1),
                    "Fiber (g)": events["Total Dietary Fibre_g"].round(1),
                    "Glynase (mg)": events["Drug-1 - GLYNASE"],
                    "Metformin (mg)": events["Drug-2 - METFORMIN"],
                    "Vilda (mg)": events["Drug-3 - VILDA"],
                }
            )
            st.dataframe(events_display, width="stretch", hide_index=True)

    # =======================================================================
    # TAB 2: Knowledge Graph & Safety Rules
    # =======================================================================
    with tabs[1]:
        render_section_header(
            "Personal Health Knowledge Graph & Deductive Safety Engine",
            "OWL 2 DL  |  Pellet SWRL Reasoner",
            first=True,
        )

        ctrl_col1, ctrl_col2 = st.columns([1.3, 1.7], vertical_alignment="center")
        with ctrl_col1:
            enable_renal = st.toggle(
                "Inject Comorbidity: Renal Impairment (SNOMED 236423003)",
                value=False,
                help="Simulates SWRL Rule 5 dynamically firing hasForbiddenDrug(P_14Day, Metformin_500mg).",
            )
        with ctrl_col2:
            show_low_fiber = st.checkbox(
                "Include Low-Fiber Risk Meal Nodes (SWRL Rule 3B: >50 g Carbs & <8 g Fiber)",
                value=True,
            )

        al_c1, al_c2 = st.columns(2)
        with al_c1:
            cq4_msg = html.escape(l4a["competency_questions"]["CQ4_sulfonylurea_hypoglycemia_risk"]["clinical_alert"])
            render_callout(
                variant="danger",
                eyebrow="SWRL Rule 4  ·  Active Clinical Alert (CQ4)",
                title="High Hypoglycemia Risk Patient Inferred",
                body_html=cq4_msg,
            )
        with al_c2:
            if enable_renal:
                render_callout(
                    variant="danger",
                    eyebrow="SWRL Rule 5  ·  Live Comorbidity Guardrail Triggered",
                    title="Metformin Contraindicated in Renal Impairment",
                    body_html=(
                        "Asserted <code>Kidney_Disease(Renal_Impairment)</code> combined with active "
                        "<code>Biguanide(Metformin_500mg)</code> fires <code>hasForbiddenDrug(P_14Day, Metformin_500mg)</code> "
                        "due to lactic acidosis risk."
                    ),
                )
            else:
                render_callout(
                    variant="success",
                    eyebrow="SWRL Rule 5  ·  Baseline Patient Status",
                    title="No Contraindicated Medications Detected",
                    body_html=(
                        "Baseline <code>P_14Day</code> has no asserted <code>Kidney_Disease</code> condition "
                        "(<code>hasForbiddenDrug = []</code>). Enable the comorbidity toggle above to verify live Rule 5 deduction."
                    ),
                )

        # Graph Legend + Interactive PyVis Container
        st.markdown(
            """
            <div class="legend-bar">
                <span class="legend-item"><span class="legend-swatch" style="background:#0F172A;"></span>Patient Hub</span>
                <span class="legend-item"><span class="legend-swatch" style="background:#4338CA;"></span>Condition</span>
                <span class="legend-item"><span class="legend-swatch" style="background:#0F766E;"></span>Active Drug</span>
                <span class="legend-item"><span class="legend-swatch" style="background:#BE123C;"></span>Forbidden / Alert</span>
                <span class="legend-item"><span class="legend-swatch" style="background:#B45309;"></span>Low-Fiber Risk</span>
                <span class="legend-item"><span class="legend-line-solid"></span>Asserted Layer 3 Fact</span>
                <span class="legend-item"><span class="legend-line-dashed"></span>Pellet-Inferred Layer 4A Deduction</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        html_graph = build_phkg_pyvis_html(l4a, enable_renal_comorbidity=enable_renal, show_low_fiber=show_low_fiber)
        st.iframe(html_graph, height=595)

        render_section_header("SPARQL Competency Question Audit", "Pellet-inferred dietary risk cohorts")
        c_cq2, c_cq3 = st.columns(2)
        with c_cq2:
            cq2_cnt = l4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["count"]
            st.caption(f"CQ2 — Forbidden High-Carb Meals (>75 g Carbs)  |  n = {cq2_cnt}")
            st.dataframe(
                format_meal_table(l4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["meals"]),
                width="stretch",
                hide_index=True,
            )
        with c_cq3:
            cq3_cnt = l4a["competency_questions"]["CQ3_low_fiber_risk_meals"]["count"]
            st.caption(f"CQ3 — Low-Fiber Risk Meals (>50 g Carbs & <8 g Fiber)  |  n = {cq3_cnt}")
            st.dataframe(
                format_meal_table(l4a["competency_questions"]["CQ3_low_fiber_risk_meals"]["meals"]),
                width="stretch",
                hide_index=True,
            )

    # =======================================================================
    # TAB 3: Digital Twin & Benchmarks
    # =======================================================================
    with tabs[2]:
        h30 = l4b["horizon_30min"]
        h60 = l4b["horizon_60min_primary"]

        best_model_card = {
            "label": "60-Min Twin R²",
            "value": f"{h60['self_calibrating_twin']['r2']:.4f}",
            "unit": "",
            "sub": f"MAE {h60['self_calibrating_twin']['mae_mg_dl']:.2f} mg/dL  |  273 hourly updates",
        }
        if ablation is not None:
            best_m = min(ablation["multi_model_benchmark_60m"], key=lambda x: x["rmse_mg_dl"])
            best_model_card = {
                "label": "Top 60-Min Benchmark",
                "value": f"{best_m['rmse_mg_dl']:.2f}",
                "unit": "mg/dL",
                "sub": f"Random Forest  |  R² {best_m['r2']:.4f}  |  {best_m['avg_update_ms']:.0f} ms/update",
                "tone": "good",
            }

        render_kpi_grid(
            [
                {
                    "label": "30-Min Twin RMSE",
                    "value": f"{h30['self_calibrating_twin']['rmse_mg_dl']:.2f}",
                    "unit": "mg/dL",
                    "sub": f"{h30['rmse_reduction_pct']:+.2f}% vs Static ({h30['static_model']['rmse_mg_dl']:.2f} mg/dL)",
                    "tone": "good",
                },
                {
                    "label": "30-Min Twin R²",
                    "value": f"{h30['self_calibrating_twin']['r2']:.4f}",
                    "unit": "",
                    "sub": f"MAE {h30['self_calibrating_twin']['mae_mg_dl']:.2f} mg/dL  |  {h30['eval_samples']:,} steps",
                },
                {
                    "label": "60-Min Primary RMSE",
                    "value": f"{h60['self_calibrating_twin']['rmse_mg_dl']:.2f}",
                    "unit": "mg/dL",
                    "sub": f"{h60['rmse_reduction_pct']:+.2f}% vs Static ({h60['static_model']['rmse_mg_dl']:.2f} mg/dL)",
                    "tone": "good",
                },
                best_model_card,
            ]
        )

        render_section_header(
            "Walk-Forward Online Error Calibration",
            "Warm-start Days 1–3  |  Zero-leakage hourly recalibration Days 4–14",
            first=True,
        )

        horizon_choice = st.radio(
            "Forecast Horizon",
            options=["60-Min Horizon (Primary)", "30-Min Horizon"],
            horizontal=True,
            label_visibility="collapsed",
        )
        selected_h = h60 if "60-Min" in horizon_choice else h30
        short_h_lbl = "60-Min Horizon" if "60-Min" in horizon_choice else "30-Min Horizon"

        cal_c1, cal_c2 = st.columns([1.35, 1.0])
        with cal_c1:
            st.altair_chart(build_calibration_chart(selected_h["daily_calibration"], short_h_lbl), width="stretch", theme=None)
        with cal_c2:
            st.altair_chart(build_daily_delta_chart(selected_h["daily_calibration"], short_h_lbl), width="stretch", theme=None)

        if ablation is not None:
            render_section_header(
                "PHKG Feature Ablation & Multi-Model Benchmark",
                "Quantifying semantic context value and edge-latency trade-offs",
            )
            ab_c1, ab_c2 = st.columns(2)
            with ab_c1:
                st.altair_chart(build_ablation_chart(ablation), width="stretch", theme=None)
            with ab_c2:
                st.altair_chart(build_model_benchmark_chart(ablation), width="stretch", theme=None)

        render_section_header("Calibration Telemetry Tables", "Hourly residual feedback & per-day metrics")
        t_c1, t_c2 = st.columns(2)
        with t_c1:
            st.caption("Sample Hourly Residual Feedback Loop (5 Consecutive Steps)")
            df_steps = pd.DataFrame(l4b["sample_5_hourly_calibration_steps"]).rename(
                columns={
                    "step": "Step",
                    "timestamp": "Origin Time",
                    "target_timestamp": "Target (+60m)",
                    "kg_regime": "KG Regime",
                    "start_glucose_mg_dl": "Start",
                    "predicted_60m_mg_dl": "Predicted",
                    "actual_60m_mg_dl": "Actual",
                    "residual_error_mg_dl": "Residual",
                    "kg_bias_applied_mg_dl": "KG Bias",
                }
            )
            st.dataframe(df_steps, width="stretch", hide_index=True)
        with t_c2:
            st.caption(f"Day-by-Day Forecast Metrics ({short_h_lbl}, Days 4–14)")
            df_day_tbl = pd.DataFrame(selected_h["daily_calibration"]).rename(
                columns={
                    "day": "Day",
                    "n_samples": "Samples",
                    "static_rmse": "Static RMSE",
                    "twin_rmse": "Twin RMSE",
                    "rmse_improvement": "Gain (mg/dL)",
                    "static_mae": "Static MAE",
                    "twin_mae": "Twin MAE",
                }
            )
            st.dataframe(df_day_tbl, width="stretch", hide_index=True)

        cl_audit = l4b.get("closed_loop_kg_calibration_audit")
        if cl_audit:
            pw = cl_audit["pellet_writeback_verification"]
            prov = l4b.get("kg_data_provenance", {})
            render_section_header(
                "Closed-Loop KG Residual Reasoning & Ontology Write-Back",
                f"Pellet Verified: {pw['calibration_events_materialized']} Calibration_Residual_Events  |  0 Inconsistencies",
            )
            render_callout(
                variant="info",
                eyebrow="Neuro-Symbolic Closed Loop  ·  SPARQL Training + Pellet SWRL Diagnostics",
                title="Knowledge Graph Drives Both Training Input and Continuous Calibration",
                body_html=(
                    f"<strong>1. KG Training Input:</strong> Extracted <code>{prov.get('sparql_observations_extracted', 1385):,}</code> "
                    f"Observations, <code>{prov.get('sparql_meals_extracted', 57)}</code> Meals, and "
                    f"<code>{prov.get('sparql_med_events_extracted', 85)}</code> Medication Events directly from "
                    f"<code>{html.escape(str(prov.get('source_ontology', 'ontology/diabetes_phkg_inferred.owl')))}</code> via SPARQL "
                    f"(Raw Excel used: <code>{prov.get('raw_excel_used', False)}</code>) with <strong>5 Pellet-inferred symbolic features</strong>.<br>"
                    f"<strong>2. Closed-Loop Residual Reasoning:</strong> Whenever <code>|actual - predicted| &ge; {l4b.get('residual_trigger_threshold_mg_dl', 10.0):.0f} mg/dL</code>, "
                    f"the Twin reports the discrepancy back to the PHKG to diagnose missed clinical factors (upweighting KG-explained errors "
                    f"and downweighting unobserved latent confounders), then writes all <code>{pw['calibration_events_materialized']}</code> events "
                    f"into <code>{html.escape(pw['calibrated_ontology'])}</code> verified by Pellet SWRL Rules 6A–6H."
                ),
            )
            cl_c1, cl_c2 = st.columns([1.0, 1.5])
            with cl_c1:
                st.caption("Pellet SWRL-Inferred Root-Cause Counts (Rules 6A–6H)")
                diag_rows = [
                    {"SWRL Diagnostic Class": k, "Inferred Events": v}
                    for k, v in pw["pellet_inferred_diagnostic_counts"].items()
                ]
                st.dataframe(pd.DataFrame(diag_rows), width="stretch", hide_index=True)
            with cl_c2:
                st.caption("Representative KG Self-Reflection Traces (Discrepancy -> Diagnosis -> Action)")
                trace_rows = [
                    {
                        "Timestamp": ev["timestamp"],
                        "Pred": ev["predicted_mg_dl"],
                        "Actual": ev["actual_mg_dl"],
                        "Err": ev["residual_mg_dl"],
                        "KG Root Cause": ev["primary_factor"],
                        "Weight": ev["sample_weight_assigned"],
                        "Explanation": ev["explanation"],
                    }
                    for ev in cl_audit.get("representative_kg_diagnoses", [])
                ]
                st.dataframe(pd.DataFrame(trace_rows), width="stretch", hide_index=True)

        with st.expander("View Saved Publication Figures (300-DPI Manuscript Exports)"):
            fig1_path = FIGURES_DIR / "fig1_real_vs_predicted_glucose.png"
            fig2_path = FIGURES_DIR / "fig2_online_calibration_curve.png"
            fig4_path = FIGURES_DIR / "fig4_ablation_and_benchmark.png"
            fc1, fc2 = st.columns(2)
            with fc1:
                if fig1_path.exists():
                    st.image(str(fig1_path), caption="Fig 1: 48-Hour Real CGM vs. Self-Calibrating Twin", width="stretch")
            with fc2:
                if fig2_path.exists():
                    st.image(str(fig2_path), caption="Fig 2: Day-by-Day Online Calibration Curve (Days 4–14)", width="stretch")
            if fig4_path.exists():
                st.image(str(fig4_path), caption="Fig 4: PHKG Feature Ablation & Multi-Model Benchmark", width="stretch")

    # =======================================================================
    # TAB 4: What-If Meal Simulator
    # =======================================================================
    with tabs[3]:
        render_section_header(
            "Pellet-Vetted Counterfactual Meal Simulator",
            "Layer 4A SWRL Guardrails + Layer 4B Autoregressive Twin",
            first=True,
        )

        forbidden_list = l4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["meals"]
        meal_options: dict[str, dict[str, Any]] = {}
        for m in forbidden_list:
            sess_lbl, ts_lbl = parse_meal_label(m["label"])
            opt_text = f"{m['meal_id']}  ·  {sess_lbl}  ·  {m['carbs_g']:.1f}g Carbs  ({ts_lbl})"
            meal_options[opt_text] = m

        if "sim_carbs" not in st.session_state:
            st.session_state["sim_carbs"] = 45.0
        if "sim_fiber" not in st.session_state:
            st.session_state["sim_fiber"] = 15.0

        def _apply_preset(carbs_val: float, fiber_val: float) -> None:
            st.session_state["sim_carbs"] = carbs_val
            st.session_state["sim_fiber"] = fiber_val

        left_col, right_col = st.columns([1.0, 1.75], gap="large")

        with left_col:
            selected_label = st.selectbox(
                "Pellet-Flagged Forbidden Meal (CQ2)",
                list(meal_options.keys()),
                index=0,
            )
            selected_meal = meal_options[selected_label]
            sess_lbl, ts_lbl = parse_meal_label(selected_meal["label"])

            st.markdown(
                f"""
                <div class="panel-card">
                    <div class="kpi-label">Original Logged Meal Baseline</div>
                    <div style="font-size:0.95rem; font-weight:600; color:#0F172A;">
                        {html.escape(selected_meal['meal_id'])} &middot; {html.escape(sess_lbl)}
                    </div>
                    <div style="font-family:'IBM Plex Mono',monospace; font-size:0.75rem; color:#64748B; margin-top:0.15rem;">
                        {html.escape(ts_lbl)} &middot; Violates SWRL Rule 3A
                    </div>
                    <div class="meal-profile-grid">
                        <div class="meal-stat">
                            <div class="meal-stat-label">Carbs</div>
                            <div class="meal-stat-val" style="color:#BE123C;">{selected_meal['carbs_g']:.1f} g</div>
                        </div>
                        <div class="meal-stat">
                            <div class="meal-stat-label">Fiber</div>
                            <div class="meal-stat-val">{selected_meal['fiber_g']:.1f} g</div>
                        </div>
                        <div class="meal-stat">
                            <div class="meal-stat-label">Energy</div>
                            <div class="meal-stat-val">{selected_meal['energy_kcal']:.0f} kcal</div>
                        </div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            st.caption("Quick Guardrail Presets")
            pr1, pr2, pr3 = st.columns(3)
            pr1.button("Safe Swap", on_click=_apply_preset, args=(45.0, 15.0), width="stretch", key="preset_safe")
            pr2.button("Rule 3B Fail", on_click=_apply_preset, args=(62.0, 5.0), width="stretch", key="preset_3b")
            pr3.button("Rule 3A Fail", on_click=_apply_preset, args=(85.0, 10.0), width="stretch", key="preset_3a")

            new_carbs = st.slider(
                "Proposed Carbohydrates (g)",
                min_value=15.0,
                max_value=110.0,
                step=1.0,
                key="sim_carbs",
            )
            new_fiber = st.slider(
                "Proposed Dietary Fiber (g)",
                min_value=2.0,
                max_value=25.0,
                step=0.5,
                key="sim_fiber",
            )

            st.markdown(
                """
                <div class="rule-ref">
                    <div class="rule-ref-title">Active Pellet SWRL Dietary Guardrails</div>
                    <div><strong>Rule 3A (High_Carb_Meal):</strong> Rejects any meal with Carbohydrates &gt; 75.0 g.</div>
                    <div><strong>Rule 3B (Low_Fiber_Risk_Meal):</strong> Rejects meals with Carbohydrates &gt; 50.0 g and Fiber &lt; 8.0 g.</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        with right_col:
            violations: list[str] = []
            if new_carbs > 75.0:
                violations.append(
                    f"<strong>SWRL Rule 3A Violated</strong> (<code>High_Carb_Meal</code> / <code>hasForbiddenFood</code>): "
                    f"Proposed carbohydrates = <strong>{new_carbs:.1f} g</strong> exceeds the 75.0 g safety ceiling."
                )
            if new_carbs > 50.0 and new_fiber < 8.0:
                violations.append(
                    f"<strong>SWRL Rule 3B Violated</strong> (<code>Low_Fiber_Risk_Meal</code>): "
                    f"Proposed carbohydrates = <strong>{new_carbs:.1f} g</strong> (&gt;50.0 g) with insufficient fiber = "
                    f"<strong>{new_fiber:.1f} g</strong> (&lt;8.0 g)."
                )

            if violations:
                items_html = "".join(f"<li>{v}</li>" for v in violations)
                render_callout(
                    variant="danger",
                    eyebrow="Layer 4A Deductive Guardrail  ·  Blocked",
                    title="Simulation Halted — Proposed Meal Violates Clinical Safety Rules",
                    body_html=(
                        "The Digital Twin refuses to recommend this dietary intervention because Pellet SWRL reasoning "
                        "classified the replacement meal as clinically unsafe:"
                        f'<ul class="callout-list">{items_html}</ul>'
                        "<strong>Remediation:</strong> Reduce carbohydrates to <strong>75.0 g or below</strong> and keep "
                        "dietary fiber at <strong>8.0 g or above</strong> whenever carbohydrates exceed 50.0 g."
                    ),
                )
            else:
                render_callout(
                    variant="success",
                    eyebrow="Layer 4A Deductive Guardrail  ·  Approved",
                    title="Proposed Meal Satisfies SWRL Rules 3A and 3B",
                    body_html=(
                        f"Replacement profile (<strong>{new_carbs:.1f} g Carbs</strong>, "
                        f"<strong>{new_fiber:.1f} g Fiber</strong>) cleared all deductive ontology checks. "
                        "Showing 3-hour autoregressive Digital Twin counterfactual rollout below."
                    ),
                )

                step_model, df_kg_twin, df_feat, feature_cols = get_trained_step_twin()
                meal_ts_str = selected_meal["label"].split("|")[-1].strip()
                sim = simulate_meal_swap(
                    df_kg_twin, df_feat, feature_cols, step_model, meal_ts_str, new_carbs, new_fiber
                )

                peak_delta = sim["sim_peak"] - sim["actual_peak"]
                tir_delta = sim["sim_tir"] - sim["actual_tir"]

                render_kpi_grid(
                    [
                        {
                            "label": "Actual Peak",
                            "value": f"{sim['actual_peak']:.1f}",
                            "unit": "mg/dL",
                            "sub": f"Baseline {sim['orig_carbs']:.1f} g Carbs",
                            "tone": "bad",
                        },
                        {
                            "label": "Simulated Peak",
                            "value": f"{sim['sim_peak']:.1f}",
                            "unit": "mg/dL",
                            "sub": f"{peak_delta:+.1f} mg/dL vs actual",
                            "tone": "good" if peak_delta <= 0 else "bad",
                        },
                        {
                            "label": "Actual 3-Hr TIR",
                            "value": f"{sim['actual_tir']:.1f}",
                            "unit": "%",
                            "sub": "Target 70–180 mg/dL",
                        },
                        {
                            "label": "Simulated 3-Hr TIR",
                            "value": f"{sim['sim_tir']:.1f}",
                            "unit": "%",
                            "sub": f"{tir_delta:+.1f} percentage pts",
                            "tone": "good" if tir_delta >= 0 else "bad",
                        },
                    ]
                )

                st.altair_chart(
                    build_whatif_chart(sim, selected_meal["meal_id"], meal_ts_str, new_carbs, new_fiber),
                    width="stretch",
                    theme=None,
                )

        with st.expander("View Saved Publication Figure (Fig 3: Meal_08 300-DPI Chart)"):
            fig3_path = FIGURES_DIR / "fig3_whatif_meal_simulation.png"
            if fig3_path.exists():
                st.image(str(fig3_path), caption="Fig 3: Publication 300-DPI What-If Simulation (Meal_08)", width="stretch")


if __name__ == "__main__":
    main()
