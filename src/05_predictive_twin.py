"""
Layer 4B (Predictive Wisdom): Neuro-Symbolic KG-Driven Self-Calibrating Digital Twin
====================================================================================
Implements TRUE two-way closed-loop coupling between the OWL 2 Personal Health
Knowledge Graph (PHKG + Pellet SWRL Reasoner) and the Predictive Digital Twin:

  1. KG-DRIVEN TWIN CREATION & TRAINING (Zero Raw Excel Dependency):
     - Loads `ontology/diabetes_phkg_inferred.owl` (Layer 4A Pellet-reasoned PHKG).
     - Extracts the entire clinical timeline (Observations, Meals, Medication Events,
       OWL Drug Classes, and Pellet-inferred SWRL risk classes) directly via SPARQL.
     - Engineers 38 strictly causal zero-leakage features:
         * 33 KG physiological features (glucose lags/deltas, rolling meal macros,
           rolling OWL drug-class doses, cyclical time-of-day)
         *  5 Pellet-inferred symbolic features (Rule 1 Hyperglycemic_Episode,
           Rule 2 Hypoglycemic_Episode, Rule 3A High_Carb_Meal/hasForbiddenFood,
           Rule 3B Low_Fiber_Risk_Meal, Rule 4 Sulfonylurea hypo-proximity risk)

  2. CLOSED-LOOP KG-GUIDED CONTINUOUS CALIBRATION (Zero Leakage):
     - Walk-forward evaluation (Days 1-3 warm-start -> Days 4-14 online updates).
     - Maintains a strict causal delay queue: actual CGM readings are only observed
       once `current_idx >= origin_idx + horizon_steps`.
     - Whenever |actual - predicted| >= 10.0 mg/dL (e.g., predicted 120 vs actual 130),
       the Twin reports the discrepancy back to the PHKG to diagnose WHICH clinical
       factors were missed or under-weighted (High_Carb_Meal, Low_Fiber_Risk_Meal,
       Delayed Meal Absorption, Post-Hypo Rebound, Sulfonylurea/Medication Potency,
       or Unexplained Latent Factor).
     - Closes the loop by:
         (a) Updating per-KG-regime EWMA residual bias correction (strictly causal)
         (b) Upweighting KG-diagnosed error regimes during hourly Ridge recalibration
     - Writes all `Calibration_Residual_Event` individuals and causal graph links
       (`precededByMeal`, `precededByMedEvent`, `precededByObservation`) back into
       `ontology/diabetes_phkg_calibrated.owl`, attaches SWRL Diagnostic Rules 6A-6H,
       and executes Pellet to formally verify 0 logical inconsistencies and 100%
       concordance with the online diagnostic attributions.

  3. PELLET-VETTED "WHAT-IF" SAFE MEAL SIMULATION:
     - Runs counterfactual 3-hour post-meal rollout for Pellet-forbidden `Meal_08`
       directly on the KG-extracted dataset, flipping both quantitative macros and
       Pellet-inferred SWRL flags (`High_Carb_Meal`: 1 -> 0).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from owlready2 import Imp, World, sync_reasoner_pellet
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parent.parent
INFERRED_OWL_PATH = PROJECT_ROOT / "ontology" / "diabetes_phkg_inferred.owl"
CALIBRATED_OWL_PATH = PROJECT_ROOT / "ontology" / "diabetes_phkg_calibrated.owl"
LAYER4A_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "04_deductive_wisdom_results.json"
RESULTS_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "05_predictive_twin_results.json"
FIGURES_DIR = PROJECT_ROOT / "outputs" / "figures"

WARM_START_ROWS = 288          # Days 1-3 (3 days * 96 readings/day at 15-min intervals)
RECALIBRATE_EVERY_STEPS = 4    # Recalibrate hourly (4 * 15 min)
RESIDUAL_TRIGGER_MG_DL = 10.0  # Discrepancy threshold triggering KG self-reflection (e.g. 120 vs 130)

# Closed-loop KG Diagnostic SWRL Rules (Rules 6A-6H) materialized into diabetes_phkg_calibrated.owl
CALIBRATION_SWRL_RULES = [
    (
        "Rule_6A_HighCarb_Underestimation",
        "Calibration_Residual_Event(?ce), hasResidualError(?ce, ?err), greaterThan(?err, 10.0), "
        "precededByMeal(?ce, ?m), High_Carb_Meal(?m) -> Postprandial_HighCarb_Underestimation(?ce)",
    ),
    (
        "Rule_6B_LowFiber_Spike",
        "Calibration_Residual_Event(?ce), hasResidualError(?ce, ?err), greaterThan(?err, 10.0), "
        "precededByMeal(?ce, ?m), Low_Fiber_Risk_Meal(?m) -> LowFiber_RapidAbsorption_Spike(?ce)",
    ),
    (
        "Rule_6C_Delayed_Meal_Absorption",
        "Calibration_Residual_Event(?ce), hasResidualError(?ce, ?err), greaterThan(?err, 10.0), "
        "precededByMeal(?ce, ?m) -> Postprandial_Delayed_Absorption(?ce)",
    ),
    (
        "Rule_6D_PostHypo_Rebound",
        "Calibration_Residual_Event(?ce), hasResidualError(?ce, ?err), greaterThan(?err, 10.0), "
        "precededByObservation(?ce, ?obs), Hypoglycemic_Episode(?obs) -> Hypoglycemia_Rebound_Overshoot(?ce)",
    ),
    (
        "Rule_6E_Sulfonylurea_Overestimation",
        "Calibration_Residual_Event(?ce), hasResidualError(?ce, ?err), lessThan(?err, -10.0), "
        "precededByMedEvent(?ce, ?me), administeredDrug(?me, ?d), Sulfonylurea(?d) -> Sulfonylurea_Potency_Overestimation(?ce)",
    ),
    (
        "Rule_6F_Medication_Overestimation",
        "Calibration_Residual_Event(?ce), hasResidualError(?ce, ?err), lessThan(?err, -10.0), "
        "precededByMedEvent(?ce, ?me), administeredDrug(?me, ?d) -> Medication_Potency_Overestimation(?ce)",
    ),
    (
        "Rule_6G_Unexplained_Latent_Spike",
        "Calibration_Residual_Event(?ce), hasResidualError(?ce, ?err), greaterThan(?err, 10.0), "
        "hasLoggedCausalContext(?ce, false) -> Unexplained_Latent_Factor_Spike(?ce)",
    ),
    (
        "Rule_6H_Unexplained_Latent_Drop",
        "Calibration_Residual_Event(?ce), hasResidualError(?ce, ?err), lessThan(?err, -10.0), "
        "hasLoggedCausalContext(?ce, false) -> Unexplained_Latent_Factor_Drop(?ce)",
    ),
]


def _parse_kg_iso_timestamp(ts_str: str) -> pd.Timestamp:
    """Parse ISO-8601 timestamp from PHKG stripping timezone offset to local naive Timestamp."""
    clean = str(ts_str).strip()
    if "+" in clean:
        clean = clean.split("+")[0]
    elif clean.endswith("Z"):
        clean = clean[:-1]
    return pd.Timestamp(clean.replace("T", " "))


def load_layer4a_guardrails() -> dict[str, Any]:
    if not LAYER4A_JSON_PATH.exists():
        raise FileNotFoundError(f"Layer 4A results not found: {LAYER4A_JSON_PATH}")
    with LAYER4A_JSON_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def print_guardrail_handshake(l4a: dict[str, Any]) -> None:
    cq = l4a["competency_questions"]
    forbidden = cq["CQ2_high_carb_forbidden_meals"]
    hypo = cq["CQ4_sulfonylurea_hypoglycemia_risk"]

    sep = "=" * 80
    print(sep)
    print("  LAYER 4A -> LAYER 4B NEURO-SYMBOLIC HANDSHAKE (PHKG + PELLET GUARDRAILS)")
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


# =============================================================================
# PART 1: KG-DRIVEN TRAINING DATASET EXTRACTION (SPARQL OVER INFERRED OWL)
# =============================================================================
def extract_dataset_from_phkg(owl_path: Path = INFERRED_OWL_PATH) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Constructs the Digital Twin's complete chronological training/evaluation DataFrame
    directly from the Pellet-inferred OWL 2 Knowledge Graph via SPARQL queries.
    Zero raw Excel files are read.
    """
    if not owl_path.exists():
        raise FileNotFoundError(f"Inferred PHKG ontology not found: {owl_path}")

    world = World()
    world.get_ontology(str(owl_path)).load()

    prefix = (
        "PREFIX phkg: <http://dikw-diabetes.org/phkg.owl#>\n"
        "PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>\n"
        "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>\n"
    )

    # SPARQL 1: Observations + Pellet-inferred Hyper/Hypo episode classes
    hyper_ids = {
        row[0].name
        for row in world.sparql(prefix + "SELECT ?obs WHERE { ?obs rdf:type phkg:Hyperglycemic_Episode . }")
    }
    hypo_ids = {
        row[0].name
        for row in world.sparql(prefix + "SELECT ?obs WHERE { ?obs rdf:type phkg:Hypoglycemic_Episode . }")
    }

    q_obs = prefix + """
    SELECT ?obs ?ts ?g WHERE {
        phkg:P_14Day phkg:hasObservation ?obs .
        ?obs phkg:hasTimestamp ?ts .
        ?obs phkg:hasGlucoseValue ?g .
    }
    """
    obs_rows = []
    for obs, ts, g in world.sparql(q_obs):
        oid = obs.name
        parsed_ts = _parse_kg_iso_timestamp(str(ts))
        obs_rows.append(
            {
                "obs_id": oid,
                "kg_timestamp_iso": str(ts),
                "Parsed_Time": parsed_ts,
                "Time": parsed_ts.strftime("%Y/%m/%d %H:%M"),
                "Historic Glucose (mg/dL)": float(g),
                "kg_is_hyper": 1.0 if oid in hyper_ids else 0.0,
                "kg_is_hypo": 1.0 if oid in hypo_ids else 0.0,
            }
        )

    df = pd.DataFrame(obs_rows).sort_values("Parsed_Time").reset_index(drop=True)

    # SPARQL 2: Meals + Pellet-inferred Rule 3A (High_Carb_Meal/hasForbiddenFood) & Rule 3B (Low_Fiber_Risk_Meal)
    forbidden_meal_ids = {
        row[0].name
        for row in world.sparql(prefix + "SELECT ?m WHERE { phkg:P_14Day phkg:hasForbiddenFood ?m . }")
    }
    low_fiber_meal_ids = {
        row[0].name
        for row in world.sparql(prefix + "SELECT ?m WHERE { ?m rdf:type phkg:Low_Fiber_Risk_Meal . }")
    }

    q_meals = prefix + """
    SELECT ?meal ?ts ?sess ?carbs ?protein ?fat ?fiber ?kcal WHERE {
        phkg:P_14Day phkg:consumedMeal ?meal .
        ?meal phkg:hasTimestamp ?ts .
        ?meal phkg:hasMealSession ?sess .
        ?meal phkg:hasCarbsGrams ?carbs .
        ?meal phkg:hasProteinGrams ?protein .
        ?meal phkg:hasFatGrams ?fat .
        ?meal phkg:hasFiberGrams ?fiber .
        ?meal phkg:hasEnergyKcal ?kcal .
    }
    """
    meals_by_ts: dict[pd.Timestamp, dict[str, Any]] = {}
    for meal, ts, sess, carbs, prot, fat, fiber, kcal in world.sparql(q_meals):
        mid = meal.name
        pts = _parse_kg_iso_timestamp(str(ts))
        meals_by_ts[pts] = {
            "meal_id": mid,
            "session": str(sess),
            "Carbohydrates by difference_g": float(carbs),
            "Protein_g": float(prot),
            "Total Fat_g": float(fat),
            "Total Dietary Fibre_g": float(fiber),
            "Total Energy (Kcal)": float(kcal),
            "kg_is_high_carb_meal": 1.0 if mid in forbidden_meal_ids else 0.0,
            "kg_is_low_fiber_meal": 1.0 if mid in low_fiber_meal_ids else 0.0,
        }

    # SPARQL 3: Timestamped Medication_Event individuals + OWL Drug Class hierarchy
    drug_class_by_ind: dict[str, str] = {}
    for cls_name in ["Sulfonylurea", "Biguanide", "DPP4_Inhibitor"]:
        q_dc = prefix + f"SELECT ?d WHERE {{ ?d rdf:type phkg:{cls_name} . }}"
        for (d,) in world.sparql(q_dc):
            drug_class_by_ind[d.name] = cls_name

    q_meds = prefix + """
    SELECT ?me ?ts ?dose ?drug WHERE {
        phkg:P_14Day phkg:hadMedicationEvent ?me .
        ?me phkg:hasTimestamp ?ts .
        ?me phkg:hasAdminDoseMg ?dose .
        ?me phkg:administeredDrug ?drug .
    }
    """
    meds_by_ts: dict[pd.Timestamp, list[dict[str, Any]]] = defaultdict(list)
    med_event_total = 0
    for me, ts, dose, drug in world.sparql(q_meds):
        med_event_total += 1
        pts = _parse_kg_iso_timestamp(str(ts))
        meds_by_ts[pts].append(
            {
                "med_event_id": me.name,
                "drug_name": drug.name,
                "drug_class": drug_class_by_ind.get(drug.name, "Drug"),
                "dose_mg": float(dose),
            }
        )

    # Align Meal and Medication_Event KG nodes onto the chronological Observation timeline
    df["meal_id"] = pd.Series([None] * len(df), dtype=object)
    df["session"] = pd.Series([None] * len(df), dtype=object)
    df["Carbohydrates by difference_g"] = 0.0
    df["Protein_g"] = 0.0
    df["Total Fat_g"] = 0.0
    df["Total Dietary Fibre_g"] = 0.0
    df["Total Energy (Kcal)"] = 0.0
    df["kg_is_high_carb_meal"] = 0.0
    df["kg_is_low_fiber_meal"] = 0.0

    df["Drug-1 - GLYNASE"] = 0.0
    df["Drug-2 - METFORMIN"] = 0.0
    df["Drug-3 - VILDA"] = 0.0
    df["med_event_ids"] = [[] for _ in range(len(df))]
    df["med_event_classes"] = [[] for _ in range(len(df))]

    for i, ts in enumerate(df["Parsed_Time"]):
        if ts in meals_by_ts:
            m = meals_by_ts[ts]
            df.at[i, "meal_id"] = m["meal_id"]
            df.at[i, "session"] = m["session"]
            df.at[i, "Carbohydrates by difference_g"] = m["Carbohydrates by difference_g"]
            df.at[i, "Protein_g"] = m["Protein_g"]
            df.at[i, "Total Fat_g"] = m["Total Fat_g"]
            df.at[i, "Total Dietary Fibre_g"] = m["Total Dietary Fibre_g"]
            df.at[i, "Total Energy (Kcal)"] = m["Total Energy (Kcal)"]
            df.at[i, "kg_is_high_carb_meal"] = m["kg_is_high_carb_meal"]
            df.at[i, "kg_is_low_fiber_meal"] = m["kg_is_low_fiber_meal"]

        if ts in meds_by_ts:
            ev_ids = []
            ev_classes = []
            for ev in meds_by_ts[ts]:
                ev_ids.append(ev["med_event_id"])
                ev_classes.append(ev["drug_class"])
                if ev["drug_class"] == "Sulfonylurea":
                    df.at[i, "Drug-1 - GLYNASE"] += ev["dose_mg"]
                elif ev["drug_class"] == "Biguanide":
                    df.at[i, "Drug-2 - METFORMIN"] += ev["dose_mg"]
                elif ev["drug_class"] == "DPP4_Inhibitor":
                    df.at[i, "Drug-3 - VILDA"] += ev["dose_mg"]
            df.at[i, "med_event_ids"] = ev_ids
            df.at[i, "med_event_classes"] = ev_classes

    provenance = {
        "source_ontology": str(owl_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "raw_excel_used": False,
        "extraction_method": "SPARQL queries over owlready2 Pellet-inferred OWL 2 PHKG",
        "sparql_observations_extracted": len(df),
        "sparql_meals_extracted": len(meals_by_ts),
        "sparql_med_events_extracted": med_event_total,
        "pellet_inferred_hyper_nodes": len(hyper_ids),
        "pellet_inferred_hypo_nodes": len(hypo_ids),
        "pellet_inferred_forbidden_meals": len(forbidden_meal_ids),
        "pellet_inferred_low_fiber_meals": len(low_fiber_meal_ids),
    }
    return df, provenance


def engineer_features(df_kg: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """
    Engineer 38 strictly causal zero-leakage features from the KG-extracted timeline:
      - 33 KG physiological features (glucose lags/deltas, meal macros, OWL drug classes, TOD)
      -  5 Pellet-inferred symbolic features (Rules 1, 2, 3A, 3B, 4 risk context)
    """
    df = df_kg.copy()
    if "Parsed_Time" not in df.columns:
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

    # 2. Active nutrient windows from KG Meal nodes (strictly causal rolling sums: 1h=4, 2h=8, 3h=12)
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

    # 3. Active OWL Drug Class windows from KG Medication_Event nodes (1h=4, 2h=8, 4h=16)
    drug_map = {
        "Drug-1 - GLYNASE": "glynase",      # OWL Class: Sulfonylurea
        "Drug-2 - METFORMIN": "metformin",  # OWL Class: Biguanide
        "Drug-3 - VILDA": "vilda",          # OWL Class: DPP4_Inhibitor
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

    # 5. Pellet-Inferred Symbolic Risk Features (strictly causal <= t!)
    # If called on counterfactual modified data without pre-populated flags, derive them identically to Rules 1-3B
    if "kg_is_hyper" not in df.columns:
        df["kg_is_hyper"] = (g > 180.0).astype(float)
    if "kg_is_hypo" not in df.columns:
        df["kg_is_hypo"] = (g < 70.0).astype(float)
    if "kg_is_high_carb_meal" not in df.columns:
        df["kg_is_high_carb_meal"] = (df["Carbohydrates by difference_g"].fillna(0.0) > 75.0).astype(float)
    if "kg_is_low_fiber_meal" not in df.columns:
        c_raw = df["Carbohydrates by difference_g"].fillna(0.0)
        f_raw = df["Total Dietary Fibre_g"].fillna(0.0)
        df["kg_is_low_fiber_meal"] = ((c_raw > 50.0) & (f_raw < 8.0)).astype(float)

    df["kg_high_carb_3h"] = df["kg_is_high_carb_meal"].rolling(window=12, min_periods=1).sum()
    df["kg_low_fiber_risk_3h"] = df["kg_is_low_fiber_meal"].rolling(window=12, min_periods=1).sum()
    df["kg_hyper_episodes_3h"] = df["kg_is_hyper"].rolling(window=12, min_periods=1).sum()
    df["kg_hypo_episodes_6h"] = df["kg_is_hypo"].rolling(window=24, min_periods=1).sum()
    df["kg_sulfonylurea_hypo_risk"] = (df["glynase_4h"] > 0).astype(float) * np.maximum(0.0, 120.0 - g) / 50.0

    feature_cols.extend(
        [
            "kg_high_carb_3h",
            "kg_low_fiber_risk_3h",
            "kg_hyper_episodes_3h",
            "kg_hypo_episodes_6h",
            "kg_sulfonylurea_hypo_risk",
        ]
    )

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


# =============================================================================
# PART 2: CLOSED-LOOP KG DIAGNOSTIC ENGINE & ONLINE CALIBRATION
# =============================================================================
def get_causal_kg_regime(df: pd.DataFrame, idx: int) -> str:
    """
    Determine the active clinical semantic regime at time `idx` using ONLY
    strictly causal PHKG state observed at or before `idx`.
    """
    row = df.iloc[idx]
    if row["kg_high_carb_3h"] > 0:
        return "HighCarb_Postprandial"
    if row["kg_low_fiber_risk_3h"] > 0:
        return "LowFiber_Postprandial"
    if row["carbs_3h"] > 0:
        return "Normal_Postprandial"
    if row["kg_hypo_episodes_6h"] > 0:
        return "PostHypo_Rebound"
    if row["glynase_4h"] > 0:
        return "Sulfonylurea_Active"
    if (row["metformin_4h"] + row["vilda_4h"]) > 0:
        return "OtherMed_Active"
    return "Fasting_Latent"


def diagnose_residual_with_kg(
    df: pd.DataFrame,
    origin_idx: int,
    predicted_val: float,
    actual_val: float,
    residual: float,
) -> dict[str, Any]:
    """
    Symbolic KG Self-Reflection (identical logic to SWRL Rules 6A-6H):
    Inspects the patient's causal PHKG neighborhood prior to `origin_idx`
    (meals in past 3h, medications in past 4h, hypo episodes in past 6h)
    to diagnose WHICH clinical factors the Digital Twin missed or under-weighted.
    """
    # Strictly causal lookback slices ending at origin_idx (inclusive)
    meal_win = df.iloc[max(0, origin_idx - 11) : origin_idx + 1]
    med_win = df.iloc[max(0, origin_idx - 15) : origin_idx + 1]
    hypo_win = df.iloc[max(0, origin_idx - 23) : origin_idx + 1]

    recent_meals = [
        {
            "meal_id": r["meal_id"],
            "carbs_g": float(r["Carbohydrates by difference_g"]),
            "fiber_g": float(r["Total Dietary Fibre_g"]),
            "is_high_carb": bool(r["kg_is_high_carb_meal"] > 0),
            "is_low_fiber": bool(r["kg_is_low_fiber_meal"] > 0),
        }
        for _, r in meal_win.iterrows()
        if pd.notna(r["meal_id"]) and r["meal_id"] is not None
    ]

    recent_med_events: list[tuple[str, str]] = []
    for _, r in med_win.iterrows():
        m_ids = r["med_event_ids"] if isinstance(r["med_event_ids"], list) else []
        m_cls = r["med_event_classes"] if isinstance(r["med_event_classes"], list) else []
        for mid, mcl in zip(m_ids, m_cls):
            recent_med_events.append((mid, mcl))

    recent_hypo_obs = [
        str(r["obs_id"])
        for _, r in hypo_win.iterrows()
        if r["kg_is_hypo"] > 0 and pd.notna(r.get("obs_id"))
    ]

    diagnosed_classes: list[str] = []
    explanations: list[str] = []
    has_logged_context = False

    if residual > RESIDUAL_TRIGGER_MG_DL:
        # Actual glucose HIGHER than predicted (e.g. predicted 120, actual 130 -> +10)
        if any(m["is_high_carb"] for m in recent_meals):
            diagnosed_classes.append("Postprandial_HighCarb_Underestimation")
            hc_ids = [m["meal_id"] for m in recent_meals if m["is_high_carb"]]
            explanations.append(
                f"Twin under-weighted post-meal surge from Pellet-flagged High_Carb_Meal ({', '.join(hc_ids)})"
            )
            has_logged_context = True

        if any(m["is_low_fiber"] for m in recent_meals):
            diagnosed_classes.append("LowFiber_RapidAbsorption_Spike")
            lf_ids = [m["meal_id"] for m in recent_meals if m["is_low_fiber"]]
            explanations.append(
                f"Twin missed rapid absorption from Pellet-flagged Low_Fiber_Risk_Meal ({', '.join(lf_ids)})"
            )
            has_logged_context = True

        if recent_meals:
            diagnosed_classes.append("Postprandial_Delayed_Absorption")
            if not has_logged_context:
                m_ids = [m["meal_id"] for m in recent_meals]
                explanations.append(
                    f"Twin under-estimated delayed macronutrient absorption after logged Meal ({', '.join(m_ids)})"
                )
            has_logged_context = True

        if recent_hypo_obs:
            diagnosed_classes.append("Hypoglycemia_Rebound_Overshoot")
            explanations.append(
                f"Counter-regulatory upward rebound following Pellet-flagged Hypoglycemic_Episode ({recent_hypo_obs[-1]})"
            )
            has_logged_context = True

        if not has_logged_context:
            diagnosed_classes.append("Unexplained_Latent_Factor_Spike")
            explanations.append(
                "No logged meal or hypo rebound in PHKG -> likely unobserved latent factor "
                "(e.g., cortisol/stress, dawn phenomenon, illness, or unlogged snack)"
            )

    elif residual < -RESIDUAL_TRIGGER_MG_DL:
        # Actual glucose LOWER than predicted
        sulfo_ids = [mid for mid, mcl in recent_med_events if mcl == "Sulfonylurea"]
        if sulfo_ids:
            diagnosed_classes.append("Sulfonylurea_Potency_Overestimation")
            explanations.append(
                f"Stronger-than-expected Sulfonylurea (Glynase_5mg) insulinotropic drop ({', '.join(sulfo_ids)})"
            )
            has_logged_context = True

        if recent_med_events:
            diagnosed_classes.append("Medication_Potency_Overestimation")
            if not has_logged_context:
                med_desc = [f"{mid}:{mcl}" for mid, mcl in recent_med_events]
                explanations.append(
                    f"Stronger-than-expected glucose lowering from active medication ({', '.join(med_desc)})"
                )
            has_logged_context = True

        if not has_logged_context:
            diagnosed_classes.append("Unexplained_Latent_Factor_Drop")
            explanations.append(
                "No active medication in PHKG -> likely unobserved latent factor "
                "(e.g., unlogged physical exercise or elevated insulin sensitivity)"
            )

    primary_factor = diagnosed_classes[0] if diagnosed_classes else "Within_Tolerance"
    return {
        "origin_idx": int(origin_idx),
        "origin_obs_id": str(df.iloc[origin_idx]["obs_id"]),
        "timestamp": df.iloc[origin_idx]["Parsed_Time"].strftime("%Y-%m-%d %H:%M"),
        "timestamp_iso": str(df.iloc[origin_idx]["kg_timestamp_iso"]),
        "predicted_mg_dl": round(float(predicted_val), 2),
        "actual_mg_dl": round(float(actual_val), 1),
        "residual_mg_dl": round(float(residual), 2),
        "kg_regime": get_causal_kg_regime(df, origin_idx),
        "has_logged_causal_context": bool(has_logged_context),
        "preceded_meal_ids": [m["meal_id"] for m in recent_meals],
        "preceded_med_event_ids": [mid for mid, _ in recent_med_events],
        "preceded_hypo_obs_ids": recent_hypo_obs,
        "diagnosed_classes": diagnosed_classes,
        "primary_factor": primary_factor,
        "explanation": "; ".join(explanations),
    }


def evaluate_horizon(
    df: pd.DataFrame,
    feature_cols: list[str],
    horizon_steps: int,
    target_col: str,
    alpha: float = 10.0,
    bias_gain: float = 0.18,
    ewma_alpha: float = 0.20,
    explained_upweight: float = 1.30,
    latent_downweight: float = 0.55,
) -> dict[str, Any]:
    """
    Strict zero-leakage chronological walk-forward comparison across Days 4-14:
      - Model A (Static Baseline): Trained once on Days 1-3 KG features.
      - Model B (Standard Online Twin): Hourly expanding-window Ridge refit (unweighted).
      - Model C (Closed-Loop KG-Calibrated Twin):
          1. Strictly delayed feedback queue (actual CGM observed only at j + horizon_steps <= idx).
          2. When |actual - predicted| >= 10 mg/dL, tells the PHKG & diagnoses missed factors.
          3. Neuro-Symbolic Dual-Action Feedback:
             - If KG attributes the error to a LOGGED clinical factor (High_Carb_Meal,
               Low_Fiber_Risk_Meal, Meal, Hypo Rebound, Sulfonylurea/Medication):
                 -> Upweight sample (w = 1.30) so Ridge sharpens weights on that clinical mechanism
                 -> Update that KG regime's EWMA bias tracker
             - If KG diagnoses an UNEXPLAINED LATENT FACTOR (no logged meal/med/hypo in graph):
                 -> Robustly downweight sample (w = 0.55) so unobserved confounders (stress,
                    exercise, unlogged snack) do NOT corrupt permanent meal/drug regression weights
                 -> Track temporary latent drift via damped EWMA bias offset
    """
    valid_mask = df[feature_cols + [target_col]].notna().all(axis=1)
    valid_indices = df.index[valid_mask].to_numpy()

    X_all = df[feature_cols].to_numpy(dtype=float)
    y_all = df[target_col].to_numpy(dtype=float)

    warm_train_idx = valid_indices[valid_indices <= (WARM_START_ROWS - horizon_steps)]
    eval_idx = valid_indices[valid_indices >= WARM_START_ROWS]

    # Precompute strictly causal KG regime label for each row
    regimes = [get_causal_kg_regime(df, i) for i in range(len(df))]

    # 1. Model A: Static baseline (frozen after Days 1-3 warm start)
    static_model = make_model(alpha=alpha)
    static_model.fit(X_all[warm_train_idx], y_all[warm_train_idx])
    static_preds = static_model.predict(X_all[eval_idx])

    # 2. Model B: Standard Unweighted Online Twin (expanding window, no KG residual feedback)
    std_model = make_model(alpha=alpha)
    std_model.fit(X_all[warm_train_idx], y_all[warm_train_idx])
    std_preds = np.zeros(len(eval_idx), dtype=float)

    # 3. Model C: Closed-Loop KG-Calibrated Digital Twin
    kg_model = make_model(alpha=alpha)
    sample_weights = np.ones(len(df), dtype=float)
    kg_model.fit(X_all[warm_train_idx], y_all[warm_train_idx], ridge__sample_weight=sample_weights[warm_train_idx])

    kg_preds = np.zeros(len(eval_idx), dtype=float)
    kg_raw_preds = np.zeros(len(eval_idx), dtype=float)
    kg_bias_applied = np.zeros(len(eval_idx), dtype=float)
    residuals = np.zeros(len(eval_idx), dtype=float)

    # Strictly causal regime EWMA residual memory (updated ONLY after actual arrives!)
    regime_bias: dict[str, float] = defaultdict(float)
    regime_counts: dict[str, int] = defaultdict(int)
    pending_queue: list[tuple[int, float, str]] = []  # (origin_idx, raw_pred, regime)
    calibration_events: list[dict[str, Any]] = []
    recalibration_count = 0

    for pos, idx in enumerate(eval_idx):
        # Step 1: Dequeue all prior forecasts whose actual CGM reading has NOW arrived
        still_pending = []
        for orig_i, raw_p, reg_i in pending_queue:
            if orig_i + horizon_steps <= idx:
                actual_arrived = float(y_all[orig_i])
                raw_err = actual_arrived - raw_p
                prev_b = regime_bias[reg_i]
                regime_counts[reg_i] += 1
                regime_bias[reg_i] = (1.0 - ewma_alpha) * prev_b + ewma_alpha * raw_err

                delivered_pos = int(np.searchsorted(eval_idx, orig_i))
                delivered_p = float(kg_preds[delivered_pos])
                delivered_err = actual_arrived - delivered_p

                if abs(delivered_err) >= RESIDUAL_TRIGGER_MG_DL:
                    diag = diagnose_residual_with_kg(df, orig_i, delivered_p, actual_arrived, delivered_err)
                    if diag["has_logged_causal_context"]:
                        # KG-explained clinical factor -> upweight so Twin refines meal/drug weights
                        sample_weights[orig_i] = explained_upweight
                        action_note = "Upweighted sample (KG-explained clinical factor) + updated regime bias"
                    else:
                        # Unexplained latent confounder -> downweight to prevent weight corruption
                        sample_weights[orig_i] = latent_downweight
                        action_note = "Downweighted outlier (unobserved latent factor) + tracked latent drift"
                    diag["sample_weight_assigned"] = round(float(sample_weights[orig_i]), 3)
                    diag["updated_regime_bias_mg_dl"] = round(float(regime_bias[reg_i]), 2)
                    diag["calibration_action"] = action_note
                    calibration_events.append(diag)
            else:
                still_pending.append((orig_i, raw_p, reg_i))
        pending_queue = still_pending

        # Step 2: Predict next horizon BEFORE observing actual target at idx + horizon_steps
        std_preds[pos] = float(std_model.predict(X_all[idx : idx + 1])[0])

        raw_pred = float(kg_model.predict(X_all[idx : idx + 1])[0])
        curr_regime = regimes[idx]
        bias_corr = 0.0
        if regime_counts[curr_regime] >= 3:
            bias_corr = float(np.clip(bias_gain * regime_bias[curr_regime], -8.0, 8.0))

        pred_val = raw_pred + bias_corr
        actual_val = float(y_all[idx])

        kg_raw_preds[pos] = raw_pred
        kg_bias_applied[pos] = bias_corr
        kg_preds[pos] = pred_val
        residuals[pos] = actual_val - pred_val

        # Enqueue for delayed causal feedback when actual arrives at idx + horizon_steps
        pending_queue.append((int(idx), raw_pred, curr_regime))

        # Step 3: Online hourly recalibration using ONLY strictly observed history (j + h <= idx + 1)
        if (pos + 1) % RECALIBRATE_EVERY_STEPS == 0:
            next_idx = idx + 1
            obs_train_idx = valid_indices[valid_indices <= (next_idx - horizon_steps)]
            if len(obs_train_idx) > len(warm_train_idx):
                std_model.fit(X_all[obs_train_idx], y_all[obs_train_idx])
                kg_model.fit(
                    X_all[obs_train_idx],
                    y_all[obs_train_idx],
                    ridge__sample_weight=sample_weights[obs_train_idx],
                )
                recalibration_count += 1

    # Drain remaining observations at end of monitoring window for complete KG audit log
    for orig_i, raw_p, reg_i in pending_queue:
        actual_arrived = float(y_all[orig_i])
        delivered_pos = int(np.searchsorted(eval_idx, orig_i))
        delivered_p = float(kg_preds[delivered_pos])
        delivered_err = actual_arrived - delivered_p
        if abs(delivered_err) >= RESIDUAL_TRIGGER_MG_DL:
            diag = diagnose_residual_with_kg(df, orig_i, delivered_p, actual_arrived, delivered_err)
            if diag["has_logged_causal_context"]:
                w_assigned = explained_upweight
                action_note = "Upweighted sample (KG-explained clinical factor) + updated regime bias"
            else:
                w_assigned = latent_downweight
                action_note = "Downweighted outlier (unobserved latent factor) + tracked latent drift"
            diag["sample_weight_assigned"] = round(float(w_assigned), 3)
            diag["updated_regime_bias_mg_dl"] = round(float(regime_bias[reg_i]), 2)
            diag["calibration_action"] = action_note
            calibration_events.append(diag)

    y_eval = y_all[eval_idx]

    def metrics_dict(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
        return {
            "rmse_mg_dl": round(float(root_mean_squared_error(y_true, y_pred)), 2),
            "mae_mg_dl": round(float(mean_absolute_error(y_true, y_pred)), 2),
            "r2": round(float(r2_score(y_true, y_pred)), 4),
        }

    static_metrics = metrics_dict(y_eval, static_preds)
    std_metrics = metrics_dict(y_eval, std_preds)
    twin_metrics = metrics_dict(y_eval, kg_preds)
    rmse_reduction_pct = round(
        ((static_metrics["rmse_mg_dl"] - twin_metrics["rmse_mg_dl"]) / static_metrics["rmse_mg_dl"]) * 100.0,
        2,
    )
    closed_loop_vs_std_pct = round(
        ((std_metrics["rmse_mg_dl"] - twin_metrics["rmse_mg_dl"]) / std_metrics["rmse_mg_dl"]) * 100.0,
        2,
    )

    eval_df = pd.DataFrame(
        {
            "row_idx": eval_idx,
            "time": df.loc[eval_idx, "Parsed_Time"].values,
            "target_time": (df.loc[eval_idx, "Parsed_Time"] + pd.Timedelta(minutes=15 * horizon_steps)).values,
            "day_num": df.loc[eval_idx, "day_num"].values,
            "start_glucose": df.loc[eval_idx, "g_lag0"].values,
            "kg_regime": [regimes[i] for i in eval_idx],
            "actual": y_eval,
            "static_pred": static_preds,
            "std_online_pred": std_preds,
            "twin_pred": kg_preds,
            "bias_correction": kg_bias_applied,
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

    primary_counts = Counter(ev["primary_factor"] for ev in calibration_events)
    all_class_counts = Counter(cls for ev in calibration_events for cls in ev["diagnosed_classes"])

    return {
        "horizon_minutes": horizon_steps * 15,
        "warm_start_samples": int(len(warm_train_idx)),
        "eval_samples": int(len(eval_idx)),
        "recalibration_iterations": recalibration_count,
        "static_model": static_metrics,
        "unweighted_online_twin": std_metrics,
        "self_calibrating_twin": twin_metrics,
        "rmse_reduction_pct": rmse_reduction_pct,
        "closed_loop_vs_unweighted_pct": closed_loop_vs_std_pct,
        "daily_calibration": daily_rows,
        "kg_calibration_events_count": len(calibration_events),
        "kg_primary_factor_counts": dict(primary_counts.most_common()),
        "kg_all_diagnostic_class_counts": dict(all_class_counts.most_common()),
        "final_kg_regime_biases_mg_dl": {k: round(v, 2) for k, v in sorted(regime_bias.items())},
        "calibration_events": calibration_events,
        "eval_df": eval_df,
    }


def write_back_calibrated_phkg(
    calibration_events: list[dict[str, Any]],
    inferred_owl_path: Path = INFERRED_OWL_PATH,
    calibrated_owl_path: Path = CALIBRATED_OWL_PATH,
) -> dict[str, Any]:
    """
    Closed-Loop Ontology Write-Back & Formal Pellet Verification:
    Materializes every diagnosed `Calibration_Residual_Event` from the 60-min
    walk-forward loop back into the OWL 2 PHKG with causal links (`precededByMeal`,
    `precededByMedEvent`, `precededByObservation`), attaches SWRL Rules 6A-6H,
    runs Pellet to verify 0 inconsistencies, and saves `diabetes_phkg_calibrated.owl`.
    """
    world = World()
    onto = world.get_ontology(str(inferred_owl_path)).load()

    with onto:
        # Attach SWRL Diagnostic Rules 6A-6H
        for rule_name, rule_str in CALIBRATION_SWRL_RULES:
            rule = Imp(rule_name)
            rule.set_as_rule(rule_str)

        patient_ind = onto.search_one(iri="*#P_14Day")
        for idx, ev in enumerate(calibration_events, start=1):
            ce = onto.Calibration_Residual_Event(f"CalEvent_{idx:04d}")
            ce.hasTimestamp = ev["timestamp_iso"]
            ce.hasPredictedGlucose = float(ev["predicted_mg_dl"])
            ce.hasActualGlucose = float(ev["actual_mg_dl"])
            ce.hasResidualError = float(ev["residual_mg_dl"])
            ce.hasDiagnosedFactor = str(ev["primary_factor"])
            ce.hasLoggedCausalContext = bool(ev["has_logged_causal_context"])
            ce.label = [
                f"CalEvent_{idx:04d} | Pred={ev['predicted_mg_dl']} vs Actual={ev['actual_mg_dl']} "
                f"(Err={ev['residual_mg_dl']:+.1f}) | {ev['primary_factor']}"
            ]
            patient_ind.hasCalibrationEvent.append(ce)

            for mid in ev["preceded_meal_ids"]:
                m_ind = onto.search_one(iri=f"*#{mid}")
                if m_ind is not None:
                    ce.precededByMeal.append(m_ind)

            for me_id in ev["preceded_med_event_ids"]:
                me_ind = onto.search_one(iri=f"*#{me_id}")
                if me_ind is not None:
                    ce.precededByMedEvent.append(me_ind)

            for obs_id in ev["preceded_hypo_obs_ids"]:
                o_ind = onto.search_one(iri=f"*#{obs_id}")
                if o_ind is not None:
                    ce.precededByObservation.append(o_ind)

        sync_reasoner_pellet(
            world,
            infer_property_values=True,
            infer_data_property_values=True,
        )

    inconsistent = [c.name for c in world.inconsistent_classes()]
    calibrated_owl_path.parent.mkdir(parents=True, exist_ok=True)
    onto.save(file=str(calibrated_owl_path), format="rdfxml")

    # Query Pellet-inferred diagnostic class counts via SPARQL to prove 100% concordance
    prefix = (
        "PREFIX phkg: <http://dikw-diabetes.org/phkg.owl#>\n"
        "PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>\n"
    )
    diag_classes = [
        "Postprandial_HighCarb_Underestimation",
        "LowFiber_RapidAbsorption_Spike",
        "Postprandial_Delayed_Absorption",
        "Hypoglycemia_Rebound_Overshoot",
        "Sulfonylurea_Potency_Overestimation",
        "Medication_Potency_Overestimation",
        "Unexplained_Latent_Factor_Spike",
        "Unexplained_Latent_Factor_Drop",
    ]
    pellet_counts: dict[str, int] = {}
    for cls_name in diag_classes:
        q = prefix + f"SELECT (COUNT(DISTINCT ?ce) AS ?cnt) WHERE {{ ?ce rdf:type phkg:{cls_name} . }}"
        pellet_counts[cls_name] = int(list(world.sparql(q))[0][0])

    return {
        "calibrated_ontology": str(calibrated_owl_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "calibration_events_materialized": len(calibration_events),
        "swrl_calibration_rules_added": len(CALIBRATION_SWRL_RULES),
        "pellet_consistent": len(inconsistent) == 0,
        "inconsistent_classes": inconsistent,
        "pellet_inferred_diagnostic_counts": pellet_counts,
    }


# =============================================================================
# PART 3: PELLET-VETTED "WHAT-IF" SAFE MEAL SIMULATION (KG-NATIVE)
# =============================================================================
def run_what_if_meal_simulation(
    df_kg: pd.DataFrame,
    df_feat: pd.DataFrame,
    feature_cols: list[str],
    alpha: float = 10.0,
) -> dict[str, Any]:
    """
    Pellet-Vetted "What-If" Safe Meal Simulation for Meal_08 directly on KG-extracted data:
      - Actual Meal_08: 2024-02-09 13:44 (Lunch, 94.2g carbs, 11.3g fiber, 618.4 kcal, High_Carb_Meal=1)
      - Safe Vetted Swap: 45.0g carbs, 15.0g fiber (obeys SWRL Rule 3A <=75g & Rule 3B >=8g;
        flips Pellet symbolic flag `kg_is_high_carb_meal`: 1.0 -> 0.0)
      - Uses autoregressive counterfactual delta rollout over 3 hours (12 steps).
    """
    valid_mask = df_feat[feature_cols + ["target_15m"]].notna().all(axis=1)
    step_model = make_model(alpha=alpha)
    step_model.fit(
        df_feat.loc[valid_mask, feature_cols].to_numpy(dtype=float),
        df_feat.loc[valid_mask, "target_15m"].to_numpy(dtype=float),
    )

    target_ts = pd.Timestamp("2024-02-09 13:44:00")
    matches = df_feat.index[df_feat["Parsed_Time"] == target_ts].tolist()
    if not matches:
        raise ValueError(f"Meal_08 timestamp {target_ts} not found in KG timeline.")
    meal_idx = matches[0]

    orig_carbs = float(df_feat.loc[meal_idx, "Carbohydrates by difference_g"])
    orig_fiber = float(df_feat.loc[meal_idx, "Total Dietary Fibre_g"])
    orig_energy = float(df_feat.loc[meal_idx, "Total Energy (Kcal)"])

    safe_carbs = 45.0
    safe_fiber = 15.0
    safe_energy = round(max(200.0, orig_energy - (orig_carbs - safe_carbs) * 4.0), 2)

    horizon_steps = 12  # 3 hours (12 * 15 min)

    def rollout_trajectory(override_meal: bool) -> np.ndarray:
        sim_kg = df_kg.copy()
        if override_meal:
            sim_kg.loc[meal_idx, "Carbohydrates by difference_g"] = safe_carbs
            sim_kg.loc[meal_idx, "Total Dietary Fibre_g"] = safe_fiber
            sim_kg.loc[meal_idx, "Total Energy (Kcal)"] = safe_energy
            # Re-evaluate Pellet SWRL Rules 3A & 3B on the swapped meal
            sim_kg.loc[meal_idx, "kg_is_high_carb_meal"] = 1.0 if safe_carbs > 75.0 else 0.0
            sim_kg.loc[meal_idx, "kg_is_low_fiber_meal"] = 1.0 if (safe_carbs > 50.0 and safe_fiber < 8.0) else 0.0

        sim_feat, _ = engineer_features(sim_kg)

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
            row_vec["g_lag0"] = g_hist[-1]
            row_vec["g_lag1"] = g_hist[-2]
            row_vec["g_lag2"] = g_hist[-3]
            row_vec["g_lag3"] = g_hist[-4]
            row_vec["g_lag4"] = g_hist[-5]
            row_vec["g_delta_15m"] = g_hist[-1] - g_hist[-2]
            row_vec["g_delta_30m"] = g_hist[-1] - g_hist[-3]
            row_vec["kg_sulfonylurea_hypo_risk"] = (
                (1.0 if row_vec["glynase_4h"] > 0 else 0.0) * max(0.0, 120.0 - g_hist[-1]) / 50.0
            )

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

    # Figure 1: Zoomed 48-hour Real vs. Closed-Loop KG-Calibrated Digital Twin
    eval60 = res_60m["eval_df"].copy()
    eval30 = res_30m["eval_df"].copy()

    zoom60 = eval60[eval60["day_num"].isin([11, 12])].copy()
    t_start = zoom60["target_time"].min()
    t_end = zoom60["target_time"].max()
    zoom30 = eval30[(eval30["target_time"] >= t_start) & (eval30["target_time"] <= t_end)].copy()

    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=300)
    ax.axhspan(70, 180, color="#2ecc71", alpha=0.12, label="Euglycemic Target Zone (70–180 mg/dL)")
    ax.axhline(180, color="#e74c3c", linestyle="--", linewidth=1.1, alpha=0.8, label="Hyperglycemia Threshold (180 mg/dL)")
    ax.axhline(70, color="#f39c12", linestyle="--", linewidth=1.1, alpha=0.8, label="Hypoglycemia Threshold (70 mg/dL)")

    ax.plot(zoom60["target_time"], zoom60["actual"], color="#1f2937", linewidth=2.2, label="Actual CGM Glucose (PHKG)")
    ax.plot(zoom30["target_time"], zoom30["twin_pred"], color="#2563eb", linewidth=1.6, linestyle="-.", alpha=0.85, label="KG-Calibrated Twin (30-min ahead)")
    ax.plot(zoom60["target_time"], zoom60["twin_pred"], color="#dc2626", linewidth=1.8, linestyle="--", alpha=0.9, label="KG-Calibrated Twin (60-min ahead)")

    metrics_box = (
        f"Closed-Loop KG-Calibrated Twin (Days 4–14)\n"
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

    ax.set_title("Real CGM vs. Closed-Loop KG-Calibrated Digital Twin (48-Hour Window: Days 11–12)")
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

    # Figure 2: Day-by-Day Online Calibration Curve (Days 4-14)
    daily = res_60m["daily_calibration"]
    days = [d["day"] for d in daily]
    s_rmse = [d["static_rmse"] for d in daily]
    t_rmse = [d["twin_rmse"] for d in daily]

    fig, ax = plt.subplots(figsize=(10, 5.0), dpi=300)
    ax.plot(days, s_rmse, marker="s", color="#6b7280", linewidth=2.0, linestyle="--", markersize=6.5, label="Static Baseline (KG Days 1–3 Only)")
    ax.plot(days, t_rmse, marker="o", color="#2563eb", linewidth=2.4, markersize=7.0, label="Closed-Loop KG-Calibrated Twin (Hourly + Residual Reasoning)")
    ax.fill_between(days, t_rmse, s_rmse, where=[t <= s for t, s in zip(t_rmse, s_rmse)], color="#3b82f6", alpha=0.14, interpolate=True, label="Calibration Error Reduction")

    for d, tr in zip(days, t_rmse):
        ax.annotate(f"{tr:.1f}", (d, tr), textcoords="offset points", xytext=(0, -14), ha="center", fontsize=8, color="#1d4ed8", fontweight="bold")

    summary_box = (
        f"60-Min Horizon Overall (Days 4–14)\n"
        f"Static Baseline RMSE   : {res_60m['static_model']['rmse_mg_dl']:.2f} mg/dL\n"
        f"Closed-Loop KG RMSE    : {res_60m['self_calibrating_twin']['rmse_mg_dl']:.2f} mg/dL\n"
        f"Error Reduction vs Stat: {res_60m['rmse_reduction_pct']:+.2f}%"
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

    ax.set_title("Closed-Loop KG Calibration Curve: Static Model vs. KG-Calibrated Digital Twin (60-Min)")
    ax.set_xlabel("Monitoring Day (Evaluation Phase: Days 4–14)")
    ax.set_ylabel("Daily Forecast RMSE (mg/dL)")
    ax.set_xticks(days)
    ax.set_ylim(0, max(max(s_rmse), max(t_rmse)) + 8)
    ax.legend(loc="upper right", fontsize=8.6)
    fig.tight_layout()

    fig2_path = FIGURES_DIR / "fig2_online_calibration_curve.png"
    fig.savefig(fig2_path, dpi=300)
    plt.close(fig)
    saved_paths.append(str(fig2_path.relative_to(PROJECT_ROOT)))

    # Figure 3: Pellet-Vetted "What-If" Safe Meal Simulation (Meal_08)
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

    # 2. Extract complete dataset directly from Pellet-inferred OWL 2 PHKG via SPARQL (zero Excel!)
    df_kg, kg_provenance = extract_dataset_from_phkg(INFERRED_OWL_PATH)
    df_feat, feature_cols = engineer_features(df_kg)

    # 3. Closed-Loop KG-Guided Walk-Forward Online Calibration (30-min & 60-min horizons)
    res_30m = evaluate_horizon(df_feat, feature_cols, horizon_steps=2, target_col="target_30m", alpha=10.0)
    res_60m = evaluate_horizon(df_feat, feature_cols, horizon_steps=4, target_col="target_60m", alpha=10.0)

    # 4. Write back 60-min Calibration_Residual_Event individuals to OWL & verify via Pellet
    pellet_cal_audit = write_back_calibrated_phkg(
        res_60m["calibration_events"],
        inferred_owl_path=INFERRED_OWL_PATH,
        calibrated_owl_path=CALIBRATED_OWL_PATH,
    )

    # Extract 5 consecutive hourly calibration steps from 60-min horizon
    eval60_df = res_60m["eval_df"]
    hourly_slice = eval60_df.iloc[::4].reset_index(drop=True)
    sample_start = min(24, max(0, len(hourly_slice) - 5))
    sample_5 = hourly_slice.iloc[sample_start : sample_start + 5]
    calibration_log = [
        {
            "step": i + 1,
            "timestamp": pd.Timestamp(r["time"]).strftime("%Y-%m-%d %H:%M"),
            "target_timestamp": pd.Timestamp(r["target_time"]).strftime("%Y-%m-%d %H:%M"),
            "kg_regime": str(r["kg_regime"]),
            "start_glucose_mg_dl": round(float(r["start_glucose"]), 1),
            "predicted_60m_mg_dl": round(float(r["twin_pred"]), 2),
            "actual_60m_mg_dl": round(float(r["actual"]), 1),
            "residual_error_mg_dl": round(float(r["residual"]), 2),
            "kg_bias_applied_mg_dl": round(float(r["bias_correction"]), 2),
        }
        for i, (_, r) in enumerate(sample_5.iterrows())
    ]

    # Pick diverse representative KG self-reflection examples (one per primary diagnostic factor)
    seen_factors: set[str] = set()
    representative_diagnoses: list[dict[str, Any]] = []
    for ev in res_60m["calibration_events"]:
        pf = ev["primary_factor"]
        if pf not in seen_factors:
            seen_factors.add(pf)
            representative_diagnoses.append(ev)

    # 5. Pellet-Vetted "What-If" Safe Meal Simulation (Meal_08) on KG data
    what_if = run_what_if_meal_simulation(df_kg, df_feat, feature_cols, alpha=10.0)

    # 6. Export 300-DPI Publication Figures
    saved_figures = generate_figures(res_30m, res_60m, what_if)

    # 7. Export JSON results
    export_payload = {
        "model_architecture": "Neuro-Symbolic KG-Driven Ridge(alpha=10.0) | Closed-Loop KG Residual Calibration",
        "kg_data_provenance": kg_provenance,
        "feature_count": len(feature_cols),
        "physiological_kg_features": 33,
        "pellet_inferred_semantic_features": 5,
        "features": feature_cols,
        "warm_start_days": "Days 1-3 (first 288 readings from PHKG)",
        "evaluation_days": "Days 4-14",
        "residual_trigger_threshold_mg_dl": RESIDUAL_TRIGGER_MG_DL,
        "layer4a_guardrails_applied": {
            "cq2_forbidden_meals_count": l4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["count"],
            "cq4_high_hypo_risk_alert": l4a["competency_questions"]["CQ4_sulfonylurea_hypoglycemia_risk"]["clinical_alert"],
        },
        "horizon_30min": {k: v for k, v in res_30m.items() if k not in ("eval_df", "calibration_events")},
        "horizon_60min_primary": {k: v for k, v in res_60m.items() if k not in ("eval_df", "calibration_events")},
        "closed_loop_kg_calibration_audit": {
            "pellet_writeback_verification": pellet_cal_audit,
            "representative_kg_diagnoses": representative_diagnoses,
        },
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
    sep = "=" * 80
    sub_sep = "-" * 80

    print(sep)
    print("  LAYER 4B — NEURO-SYMBOLIC KG-DRIVEN & CLOSED-LOOP CALIBRATED DIGITAL TWIN")
    print(sep)
    print(f"  Data Source        : {kg_provenance['source_ontology']} (SPARQL — Raw Excel Used: {kg_provenance['raw_excel_used']})")
    print(f"  KG Entities Pulled : {kg_provenance['sparql_observations_extracted']} Observations, "
          f"{kg_provenance['sparql_meals_extracted']} Meals, {kg_provenance['sparql_med_events_extracted']} Med Events")
    print(f"  Engineered Features: {len(feature_cols)} total (33 KG physiological + 5 Pellet-inferred symbolic)")
    print(f"  Warm-Start / Eval  : Days 1-3 ({WARM_START_ROWS} rows) / Days 4-14 ({res_60m['eval_samples']} eval steps)")
    print(f"  Online Updates     : {res_60m['recalibration_iterations']} hourly recalibration iterations")

    print(sub_sep)
    print("  STATIC vs. UNWEIGHTED ONLINE vs. CLOSED-LOOP KG-CALIBRATED TWIN (DAYS 4-14)")
    print(sub_sep)
    print(f"  {'Horizon':<12} {'Model':<28} {'RMSE (mg/dL)':>13} {'MAE (mg/dL)':>13} {'R²':>9}")
    print(f"  {'-'*12} {'-'*28} {'-'*13} {'-'*13} {'-'*9}")
    for label, res in [("30-min", res_30m), ("60-min (*)", res_60m)]:
        sm = res["static_model"]
        um = res["unweighted_online_twin"]
        tm = res["self_calibrating_twin"]
        print(f"  {label:<12} {'Static (KG Days 1-3)':<28} {sm['rmse_mg_dl']:>13.2f} {sm['mae_mg_dl']:>13.2f} {sm['r2']:>9.4f}")
        print(f"  {label:<12} {'Unweighted Online Twin':<28} {um['rmse_mg_dl']:>13.2f} {um['mae_mg_dl']:>13.2f} {um['r2']:>9.4f}")
        print(f"  {label:<12} {'Closed-Loop KG-Calibrated':<28} {tm['rmse_mg_dl']:>13.2f} {tm['mae_mg_dl']:>13.2f} {tm['r2']:>9.4f}")
        print(f"  {'':<12} {'-> Gain vs Static':<28} {res['rmse_reduction_pct']:>+12.2f}%")

    print(sub_sep)
    print(f"  CLOSED-LOOP KG RESIDUAL REASONING AUDIT (60-MIN, TRIGGER |ERR| >= {RESIDUAL_TRIGGER_MG_DL:.0f} mg/dL)")
    print(sub_sep)
    print(f"  Discrepancy Events Diagnosed : {res_60m['kg_calibration_events_count']} events materialized into OWL")
    print(f"  Calibrated Ontology Saved    : {pellet_cal_audit['calibrated_ontology']}")
    print(f"  Pellet Consistency Check     : Consistent={pellet_cal_audit['pellet_consistent']} (0 errors)")
    print("  Pellet SWRL-Inferred Root-Cause Counts (Rules 6A-6H):")
    for cls_name, cnt in pellet_cal_audit["pellet_inferred_diagnostic_counts"].items():
        if cnt > 0:
            print(f"    - {cls_name:<42} : {cnt:>4}")

    print(sub_sep)
    print("  SAMPLE KG SELF-REFLECTION TRACES (REPRESENTATIVE ROOT CAUSES)")
    print(sub_sep)
    for ev in representative_diagnoses[:6]:
        print(
            f"  [{ev['timestamp']}] Pred={ev['predicted_mg_dl']:.1f} vs Actual={ev['actual_mg_dl']:.1f} "
            f"(Err={ev['residual_mg_dl']:+.1f} mg/dL) -> {ev['primary_factor']}"
        )
        print(f"     Reason: {ev['explanation']}")
        print(f"     Action: sample_weight={ev['sample_weight_assigned']}, regime_bias={ev['updated_regime_bias_mg_dl']:+.2f} mg/dL")

    print(sub_sep)
    print("  PELLET-VETTED 'WHAT-IF' SAFE MEAL SIMULATION (MEAL_08: 2024-02-09 13:44)")
    print(sub_sep)
    print(f"  3-Hr Peak Glucose   : Actual = {what_if['actual_peak_mg_dl']:.2f} mg/dL -> Safe = {what_if['simulated_peak_mg_dl']:.2f} mg/dL (Delta: {-what_if['peak_reduction_mg_dl']:+.2f} mg/dL)")
    print(f"  3-Hr Time-in-Range  : Actual = {what_if['actual_tir_pct']:.2f}% -> Safe = {what_if['simulated_tir_pct']:.2f}% (Delta: {what_if['tir_improvement_pct']:+.2f}%)")

    print(sub_sep)
    for fp in saved_figures:
        print(f"  Figure  : {fp}")
    print(f"  Metrics : {RESULTS_JSON_PATH.relative_to(PROJECT_ROOT)}")
    print(f"  Cal OWL : {pellet_cal_audit['calibrated_ontology']}")
    print(sep)


if __name__ == "__main__":
    main()
