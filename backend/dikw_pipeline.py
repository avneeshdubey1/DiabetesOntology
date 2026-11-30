"""
Unified, Non-Hardcoded Multi-Patient 4-Layer DIKW Pipeline Engine
=================================================================
Processes ANY uploaded multi-patient Excel workbook OR single-patient CSV/XLSX
through all 4 DIKW layers dynamically:
  - Layer 1 (Data)        : Automated CGM, Nutrition, Medication, Activity & AGP Audit
  - Layer 2 (Information) : Validated HL7 FHIR R5 JSON Bundle (SNOMED/LOINC/RxNorm/FoodOn)
  - Layer 3 (Knowledge)   : OWL 2 PHKG (owlready2, RDF/XML, 100% Protégé 5.0 compatible)
  - Layer 4A (Deductive)  : Pellet SWRL Reasoning across 16 clinical safety rules + PHKG Graph JSON
  - Layer 4B (Predictive) : Personalized Closed-Loop KG-Calibrated Digital Twin + What-If Simulator
                            + Virtual Patient Organ-System Physiological State Vector
"""

from __future__ import annotations

import io
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from fhir.resources.allergyintolerance import AllergyIntolerance
from fhir.resources.bundle import Bundle, BundleEntry
from fhir.resources.condition import Condition
from fhir.resources.medicationadministration import (
    MedicationAdministration,
    MedicationAdministrationDosage,
)
from fhir.resources.nutritionintake import (
    NutritionIntake,
    NutritionIntakeConsumedItem,
)
from fhir.resources.observation import Observation
from fhir.resources.patient import Patient as FHIRPatient
from owlready2 import (
    Imp,
    sync_reasoner_pellet,
)
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from backend.ontology_manager import (
    CLINICAL_SWRL_RULES,
    REFERENCE_IRI,
    TBOX_IRI,
    create_patient_abox_context,
    write_patient_protege_catalog,
)
from backend.terminology import (
    ALLERGY_REGISTRY,
    CONDITION_REGISTRY,
    DRUG_REGISTRY,
    LOINC_CODES,
    SESSION_LABELS,
    match_condition_key,
    match_drug_key,
    sanitize_fhir_id,
    sanitize_iri,
    split_semicolon_field,
)

LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))
RESIDUAL_TRIGGER_MG_DL = 10.0

DEFAULT_PROFILE: dict[str, Any] = {
    "Patient_ID": "P_Custom",
    "Age_Years": 52.0,
    "Sex": "M",
    "Height_cm": 170.0,
    "Weight_kg": 76.0,
    "BMI_kg_m2": 26.3,
    "Waist_Circumference_cm": 92.0,
    "Diabetes_Type": "Type_2_Diabetes",
    "Duration_of_Diabetes_Years": 5.0,
    "Family_History_Diabetes": "Yes",
    "Smoking_Alcohol_Status": "None",
    "Baseline_HbA1c_pct": 6.8,
    "Fasting_Glucose_mg_dL": 124.0,
    "eGFR_mL_min": 85.0,
    "Serum_Creatinine_mg_dL": 0.9,
    "ALT_U_L": 28.0,
    "Systolic_BP_mmHg": 126.0,
    "Diastolic_BP_mmHg": 80.0,
    "Body_Temperature_C": 36.8,
    "SpO2_pct": 98.0,
    "LDL_Cholesterol_mg_dL": 105.0,
    "Triglycerides_mg_dL": 145.0,
    "Comorbidities": "",
    "Comorbidity_SNOMED": "",
    "Prescribed_Diabetes_Regimen": "",
    "Non_Diabetes_Meds": "",
    "Non_Diabetes_Med_RxNorm": "",
    "Drug_Allergies": "",
    "Dietary_Pattern": "Balanced",
    "Food_Allergies_Restrictions": "",
    "Physical_Activity_Level": "Moderate",
    "Sleep_Avg_Hours": 7.0,
    "Target_Glucose_Min": 70.0,
    "Target_Glucose_Max": 180.0,
    "Insulin_Sensitivity_Profile": "Moderate",
    "Primary_SWRL_Test_Case": "Dynamic patient-uploaded CGM profile",
}


# =============================================================================
# 1. DYNAMIC DATA INGESTION & NORMALIZATION (MULTI-PATIENT + SINGLE UPLOAD)
# =============================================================================
def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or (isinstance(val, float) and math.isnan(val)):
            return default
        s = str(val).strip()
        if not s or s.lower() in {"nan", "none", "null", "n/a"}:
            return default
        return float(s)
    except Exception:
        return default


def _safe_str(val: Any, default: str = "") -> str:
    if val is None:
        return default
    if isinstance(val, float) and math.isnan(val):
        return default
    s = str(val).strip()
    return default if s.lower() in {"nan", "none", "null"} else s


def _infer_baseline_vitals(prof: dict[str, Any]) -> tuple[float, float]:
    """Derive deterministic, clinically plausible baseline Body Temp (°C) and SpO2 (%) when omitted."""
    conds = {match_condition_key(c) for c in split_semicolon_field(prof.get("Comorbidities"))}
    meds_low = str(prof.get("Non_Diabetes_Meds", "")).lower()
    age = _safe_float(prof.get("Age_Years"), 52.0)
    bmi = _safe_float(prof.get("BMI_kg_m2"), 26.0)

    # Oxygen saturation (SpO2 %) baseline
    if "Obstructive_Sleep_Apnea" in conds:
        spo2 = 93.5
    elif "Heart_Failure_NYHA_III" in conds:
        spo2 = 94.0
    elif "Asthma" in conds:
        spo2 = 95.5
    elif "Coronary_Artery_Disease" in conds or age >= 70:
        spo2 = 96.0
    elif bmi >= 30.0:
        spo2 = 97.0
    else:
        spo2 = 98.0

    # Body temperature (°C) baseline
    if "Hypothyroidism" in conds:
        temp_c = 36.3
    elif "CKD_Stage_4" in conds or ("Asthma" in conds and "prednisone" in meds_low):
        temp_c = 37.1
    elif age >= 70:
        temp_c = 36.5
    elif "Heart_Failure_NYHA_III" in conds or "NAFLD_Hepatic_Impairment" in conds:
        temp_c = 36.9
    else:
        temp_c = 36.8

    return round(temp_c, 1), round(spo2, 1)


def normalize_profile(raw_profile: dict[str, Any], patient_id: str) -> dict[str, Any]:
    prof = dict(DEFAULT_PROFILE)
    for k, v in raw_profile.items():
        if v is None:
            continue
        if isinstance(v, float) and math.isnan(v):
            continue
        prof[k] = v
    prof["Patient_ID"] = patient_id

    # Numeric coercion
    numeric_keys = [
        "Age_Years", "Height_cm", "Weight_kg", "Waist_Circumference_cm",
        "Duration_of_Diabetes_Years", "Baseline_HbA1c_pct", "Fasting_Glucose_mg_dL",
        "eGFR_mL_min", "Serum_Creatinine_mg_dL", "ALT_U_L",
        "Systolic_BP_mmHg", "Diastolic_BP_mmHg", "Body_Temperature_C", "SpO2_pct",
        "LDL_Cholesterol_mg_dL", "Triglycerides_mg_dL", "Sleep_Avg_Hours",
        "Target_Glucose_Min", "Target_Glucose_Max",
    ]
    for k in numeric_keys:
        prof[k] = _safe_float(prof.get(k), DEFAULT_PROFILE[k])

    # Auto-compute BMI whenever missing (e.g., Excel formulas read as NaN)
    bmi_val = _safe_float(raw_profile.get("BMI_kg_m2"), 0.0)
    if bmi_val <= 0 and prof["Height_cm"] > 0:
        h_m = prof["Height_cm"] / 100.0
        bmi_val = round(prof["Weight_kg"] / (h_m * h_m), 1)
    prof["BMI_kg_m2"] = round(bmi_val if bmi_val > 0 else 25.0, 1)

    # Clean strings
    str_keys = [
        "Sex", "Diabetes_Type", "Family_History_Diabetes", "Smoking_Alcohol_Status",
        "Comorbidities", "Comorbidity_SNOMED", "Prescribed_Diabetes_Regimen",
        "Non_Diabetes_Meds", "Non_Diabetes_Med_RxNorm", "Drug_Allergies",
        "Dietary_Pattern", "Food_Allergies_Restrictions", "Physical_Activity_Level",
        "Insulin_Sensitivity_Profile", "Primary_SWRL_Test_Case",
    ]
    for k in str_keys:
        prof[k] = _safe_str(prof.get(k), str(DEFAULT_PROFILE.get(k, "")))

    # Derive clinically plausible Body Temperature & SpO2 if omitted from raw input
    inferred_temp, inferred_spo2 = _infer_baseline_vitals(prof)
    raw_temp = _safe_float(raw_profile.get("Body_Temperature_C"), 0.0)
    raw_spo2 = _safe_float(raw_profile.get("SpO2_pct"), 0.0)
    prof["Body_Temperature_C"] = round(max(32.0, min(43.0, raw_temp if raw_temp > 0 else inferred_temp)), 1)
    prof["SpO2_pct"] = round(max(60.0, min(100.0, raw_spo2 if raw_spo2 > 0 else inferred_spo2)), 1)

    return prof


def normalize_cgm_dataframe(df_raw: pd.DataFrame, default_patient_id: str) -> pd.DataFrame:
    """
    Normalize any CGM DataFrame (new 18-col cohort format, legacy 11-col format,
    or custom patient CSV with flexible column aliases) into canonical schema.
    """
    df = df_raw.copy()
    df.columns = [str(c).strip() for c in df.columns]

    # Flexible column alias mapping so external patient CSVs work seamlessly
    alias_map = {
        "timestamp": "Time",
        "datetime": "Time",
        "date_time": "Time",
        "time": "Time",
        "glucose": "Historic Glucose (mg/dL)",
        "historic_glucose": "Historic Glucose (mg/dL)",
        "glucose_mg_dl": "Historic Glucose (mg/dL)",
        "cgm": "Historic Glucose (mg/dL)",
        "blood_glucose": "Historic Glucose (mg/dL)",
        "meal_session": "session",
        "energy_kcal": "Total Energy (Kcal)",
        "calories": "Total Energy (Kcal)",
        "protein": "Protein_g",
        "carbs": "Carbohydrates by difference_g",
        "carbs_g": "Carbohydrates by difference_g",
        "carbohydrates": "Carbohydrates by difference_g",
        "fat": "Total Fat_g",
        "fat_g": "Total Fat_g",
        "fiber": "Total Dietary Fibre_g",
        "fiber_g": "Total Dietary Fibre_g",
        "fibre": "Total Dietary Fibre_g",
        "glynase": "Drug-1 - GLYNASE",
        "glipizide": "Drug-1 - GLYNASE",
        "metformin": "Drug-2 - METFORMIN",
        "vilda": "Drug-3 - VILDA",
        "vildagliptin": "Drug-3 - VILDA",
        "steps": "Activity_Steps_15min",
        "activity_steps": "Activity_Steps_15min",
        "patient_id": "Patient_ID",
    }
    rename_cols: dict[str, str] = {}
    for col in df.columns:
        low = col.lower().replace(" ", "_").replace("(", "").replace(")", "").replace("/", "_")
        if col not in {
            "Patient_ID", "Time", "Historic Glucose (mg/dL)", "session",
            "Total Energy (Kcal)", "Protein_g", "Carbohydrates by difference_g",
            "Total Fat_g", "Total Dietary Fibre_g", "Drug-1 - GLYNASE",
            "Drug-2 - METFORMIN", "Drug-3 - VILDA", "Meal_GI_Category",
            "Insulin_Type", "Insulin_Units", "Other_Med_Taken",
            "Other_Med_Dose_mg", "Activity_Steps_15min",
        }:
            if low in alias_map and alias_map[low] not in df.columns:
                rename_cols[col] = alias_map[low]
    if rename_cols:
        df = df.rename(columns=rename_cols)

    if "Time" not in df.columns or "Historic Glucose (mg/dL)" not in df.columns:
        raise ValueError(
            "Uploaded CGM file must contain a timestamp column ('Time' / 'timestamp') "
            "and a glucose column ('Historic Glucose (mg/dL)' / 'glucose')."
        )

    if "Patient_ID" not in df.columns:
        df["Patient_ID"] = default_patient_id
    else:
        df["Patient_ID"] = df["Patient_ID"].fillna(default_patient_id).astype(str).str.strip()

    # Parse timestamps robustly across ISO, YYYY/MM/DD HH:MM, or Excel datetime objects
    parsed = pd.to_datetime(df["Time"], errors="coerce")
    if parsed.isna().all():
        parsed = pd.to_datetime(df["Time"], format="%Y/%m/%d %H:%M", errors="coerce")
    df = df[parsed.notna()].copy()
    df["Parsed_Time"] = parsed[parsed.notna()]
    df["Time"] = df["Parsed_Time"].dt.strftime("%Y/%m/%d %H:%M")

    # Fill missing optional columns gracefully (backward-compatible with 11-col files)
    numeric_defaults = {
        "Historic Glucose (mg/dL)": np.nan,
        "Total Energy (Kcal)": 0.0,
        "Protein_g": 0.0,
        "Carbohydrates by difference_g": 0.0,
        "Total Fat_g": 0.0,
        "Total Dietary Fibre_g": 0.0,
        "Drug-1 - GLYNASE": 0.0,
        "Drug-2 - METFORMIN": 0.0,
        "Drug-3 - VILDA": 0.0,
        "Insulin_Units": 0.0,
        "Other_Med_Dose_mg": 0.0,
        "Activity_Steps_15min": 0.0,
    }
    for col, default in numeric_defaults.items():
        if col not in df.columns:
            df[col] = default
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0 if not pd.isna(default) else np.nan)

    df = df[df["Historic Glucose (mg/dL)"].notna()].copy()

    for str_col in ["session", "Meal_GI_Category", "Insulin_Type", "Other_Med_Taken"]:
        if str_col not in df.columns:
            df[str_col] = None
        else:
            df[str_col] = df[str_col].apply(
                lambda x: None if (pd.isna(x) or str(x).strip().lower() in {"", "nan", "none", "null"}) else str(x).strip()
            )

    df = df.sort_values(["Patient_ID", "Parsed_Time"]).reset_index(drop=True)
    return df


def parse_uploaded_dataset(
    file_bytes: bytes,
    filename: str,
    default_patient_id: str | None = None,
    override_profile: dict[str, Any] | None = None,
) -> list[tuple[str, dict[str, Any], pd.DataFrame]]:
    """
    Parse an uploaded .xlsx or .csv file into a list of (patient_id, profile_dict, cgm_df).
    Automatically handles:
      1. Multi-patient Excel workbook (Patient_Static_Profiles + CGM_TimeSeries_All)
      2. Single-patient Excel workbook (CGM_Data or first sheet)
      3. Single-patient or multi-patient CSV file
    """
    ext = Path(filename).suffix.lower()
    fallback_pid = sanitize_iri(default_patient_id or Path(filename).stem or "P_Uploaded")

    profiles_by_pid: dict[str, dict[str, Any]] = {}

    if ext in {".xlsx", ".xls"}:
        xl = pd.ExcelFile(io.BytesIO(file_bytes))
        sheet_names = xl.sheet_names
        if "Patient_Static_Profiles" in sheet_names:
            prof_df = xl.parse("Patient_Static_Profiles")
            for _, row in prof_df.iterrows():
                pid = _safe_str(row.get("Patient_ID"))
                if pid:
                    profiles_by_pid[pid] = row.to_dict()

        if "CGM_TimeSeries_All" in sheet_names:
            cgm_raw = xl.parse("CGM_TimeSeries_All")
        elif "CGM_Data" in sheet_names:
            cgm_raw = xl.parse("CGM_Data")
        else:
            # Pick first sheet that looks like CGM data
            chosen = sheet_names[0]
            for s in sheet_names:
                if s not in {"Patient_Static_Profiles", "Ontology_Code_Dictionary", "Cohort_Dashboard"}:
                    chosen = s
                    break
            cgm_raw = xl.parse(chosen)
    elif ext == ".csv":
        cgm_raw = pd.read_csv(io.BytesIO(file_bytes))
    else:
        raise ValueError(f"Unsupported file format '{ext}'. Please upload .xlsx or .csv.")

    cgm_all = normalize_cgm_dataframe(cgm_raw, fallback_pid)
    results: list[tuple[str, dict[str, Any], pd.DataFrame]] = []

    for pid, grp in cgm_all.groupby("Patient_ID", sort=True):
        pid_str = str(pid).strip()
        raw_p = dict(profiles_by_pid.get(pid_str, {}))
        if override_profile:
            for k, v in override_profile.items():
                if v is not None and v != "":
                    raw_p[k] = v

        # Auto-infer active diabetes meds from CGM columns if profile didn't specify them
        if not _safe_str(raw_p.get("Prescribed_Diabetes_Regimen")):
            inferred_meds = []
            if (grp["Drug-1 - GLYNASE"] > 0).any():
                inferred_meds.append("Glynase 5mg")
            if (grp["Drug-2 - METFORMIN"] > 0).any():
                inferred_meds.append("Metformin 500mg")
            if (grp["Drug-3 - VILDA"] > 0).any():
                inferred_meds.append("Vilda 50mg")
            for ins in grp["Insulin_Type"].dropna().unique():
                inferred_meds.append(str(ins).replace("_", " "))
            raw_p["Prescribed_Diabetes_Regimen"] = " + ".join(inferred_meds) if inferred_meds else "Lifestyle / Monitored"

        if not _safe_str(raw_p.get("Non_Diabetes_Meds")):
            other_meds = [str(x) for x in grp["Other_Med_Taken"].dropna().unique()]
            if other_meds:
                raw_p["Non_Diabetes_Meds"] = "; ".join(other_meds)

        # Auto-estimate HbA1c from CGM mean (GMI formula) if missing
        if "Baseline_HbA1c_pct" not in raw_p or pd.isna(raw_p.get("Baseline_HbA1c_pct")):
            mean_g = float(grp["Historic Glucose (mg/dL)"].mean())
            raw_p["Baseline_HbA1c_pct"] = round(3.31 + 0.02392 * mean_g, 1)

        prof = normalize_profile(raw_p, pid_str)
        patient_df = grp.sort_values("Parsed_Time").reset_index(drop=True)
        elapsed_h = (patient_df["Parsed_Time"] - patient_df["Parsed_Time"].iloc[0]).dt.total_seconds() / 3600.0
        max_days = max(1, int(math.ceil(elapsed_h.max() / 24.0))) if len(elapsed_h) else 1
        patient_df["day_num"] = np.minimum(max_days, (elapsed_h // 24).astype(int) + 1)
        results.append((pid_str, prof, patient_df))

    return results


# =============================================================================
# 2. LAYER 1 (DATA): AUTOMATED AUDIT & 24-HOUR AGP PROFILE
# =============================================================================
def run_layer1_audit(patient_id: str, profile: dict[str, Any], df: pd.DataFrame) -> dict[str, Any]:
    g = df["Historic Glucose (mg/dL)"].astype(float)
    total = int(len(g))
    t_min = float(profile.get("Target_Glucose_Min", 70.0))
    t_max = float(profile.get("Target_Glucose_Max", 180.0))

    g_mean = float(g.mean())
    g_std = float(g.std(ddof=1)) if total > 1 else 0.0
    cv_pct = round((g_std / g_mean) * 100.0, 2) if g_mean > 0 else 0.0
    gmi_pct = round(3.31 + 0.02392 * g_mean, 2)

    tir_count = int(((g >= t_min) & (g <= t_max)).sum())
    std_tir_count = int(((g >= 70.0) & (g <= 180.0)).sum())
    hyper_count = int((g > t_max).sum())
    hyper_std_count = int((g > 180.0).sum())
    level2_hyper = int((g > 250.0).sum())
    hypo_count = int((g < 70.0).sum())
    level2_hypo = int((g < 54.0).sum())

    # Nocturnal hypo (00:00 - 06:00) and Dawn window (04:00 - 08:00) metrics
    hours = df["Parsed_Time"].dt.hour
    nocturnal_hypo_count = int(((hours < 6) & (g < 70.0)).sum())
    nocturnal_severe_count = int(((hours < 6) & (g < 65.0)).sum())
    dawn_mean = float(g[(hours >= 4) & (hours <= 8)].mean()) if ((hours >= 4) & (hours <= 8)).any() else g_mean
    midnight_mean = float(g[(hours >= 0) & (hours <= 3)].mean()) if ((hours >= 0) & (hours <= 3)).any() else g_mean
    dawn_rise = round(dawn_mean - midnight_mean, 1)

    time_diffs = df["Parsed_Time"].diff().dropna().dt.total_seconds() / 60.0
    non_15m = int((time_diffs != 15.0).sum()) if len(time_diffs) else 0
    max_gap = round(float(time_diffs.max()), 1) if len(time_diffs) else 0.0
    start_dt = df["Parsed_Time"].iloc[0]
    end_dt = df["Parsed_Time"].iloc[-1]
    duration_days = round((end_dt - start_dt).total_seconds() / 86400.0, 2)

    # 24-Hour Ambulatory Glucose Profile (AGP percentiles by hour of day)
    agp_hourly = []
    for hr in range(24):
        sub_g = g[hours == hr]
        if len(sub_g) > 0:
            agp_hourly.append(
                {
                    "hour": hr,
                    "label": f"{hr:02d}:00",
                    "p10": round(float(np.percentile(sub_g, 10)), 1),
                    "p25": round(float(np.percentile(sub_g, 25)), 1),
                    "p50": round(float(np.percentile(sub_g, 50)), 1),
                    "p75": round(float(np.percentile(sub_g, 75)), 1),
                    "p90": round(float(np.percentile(sub_g, 90)), 1),
                    "mean": round(float(sub_g.mean()), 1),
                }
            )

    # Meals breakdown
    meals_df = df[df["session"].notna()].copy()
    by_session = {}
    for code, label in SESSION_LABELS.items():
        sub = meals_df[meals_df["session"] == code]
        by_session[code] = {
            "label": label,
            "count": int(len(sub)),
            "avg_energy_kcal": round(float(sub["Total Energy (Kcal)"].mean()), 1) if len(sub) else 0.0,
            "avg_carbs_g": round(float(sub["Carbohydrates by difference_g"].mean()), 1) if len(sub) else 0.0,
            "avg_protein_g": round(float(sub["Protein_g"].mean()), 1) if len(sub) else 0.0,
            "avg_fat_g": round(float(sub["Total Fat_g"].mean()), 1) if len(sub) else 0.0,
            "avg_fiber_g": round(float(sub["Total Dietary Fibre_g"].mean()), 1) if len(sub) else 0.0,
        }

    gi_counts = Counter(meals_df["Meal_GI_Category"].dropna().tolist())

    # Medications, insulin, and activity summary
    med_summary = {}
    for col, label in [
        ("Drug-1 - GLYNASE", "Glynase (Glipizide 5mg)"),
        ("Drug-2 - METFORMIN", "Metformin (500mg)"),
        ("Drug-3 - VILDA", "Vildagliptin (50mg)"),
    ]:
        nz = df[df[col] > 0][col]
        if len(nz):
            med_summary[label] = {
                "doses": int(len(nz)),
                "total_mg": round(float(nz.sum()), 1),
            }

    for ins_type, grp_ins in df[df["Insulin_Units"] > 0].groupby("Insulin_Type"):
        med_summary[str(ins_type).replace("_", " ")] = {
            "doses": int(len(grp_ins)),
            "total_units": round(float(grp_ins["Insulin_Units"].sum()), 1),
        }

    for omed, grp_om in df[df["Other_Med_Dose_mg"] > 0].groupby("Other_Med_Taken"):
        med_summary[str(omed)] = {
            "doses": int(len(grp_om)),
            "total_mg": round(float(grp_om["Other_Med_Dose_mg"].sum()), 1),
        }

    daily_steps = df.groupby("day_num")["Activity_Steps_15min"].sum()
    avg_daily_steps = round(float(daily_steps.mean()), 0) if len(daily_steps) else 0.0

    return {
        "patient_id": patient_id,
        "total_readings": total,
        "date_range": {
            "start": start_dt.strftime("%Y-%m-%d %H:%M"),
            "end": end_dt.strftime("%Y-%m-%d %H:%M"),
            "duration_days": duration_days,
            "num_days": int(df["day_num"].max()),
        },
        "data_quality": {
            "non_15min_intervals": non_15m,
            "max_gap_minutes": max_gap,
            "completeness_pct": round(min(100.0, (total / max(1.0, duration_days * 96.0)) * 100.0), 1),
        },
        "target_range": {"min": t_min, "max": t_max},
        "glucose_metrics": {
            "min": round(float(g.min()), 1),
            "max": round(float(g.max()), 1),
            "mean": round(g_mean, 1),
            "median": round(float(g.median()), 1),
            "std_dev": round(g_std, 1),
            "cv_pct": cv_pct,
            "gmi_pct": gmi_pct,
            "tir_pct": round((tir_count / total) * 100.0, 1) if total else 0.0,
            "tir_count": tir_count,
            "std_tir_70_180_pct": round((std_tir_count / total) * 100.0, 1) if total else 0.0,
            "hyper_pct": round((hyper_count / total) * 100.0, 1) if total else 0.0,
            "hyper_count": hyper_count,
            "hyper_gt180_count": hyper_std_count,
            "level2_hyper_gt250_count": level2_hyper,
            "hypo_pct": round((hypo_count / total) * 100.0, 1) if total else 0.0,
            "hypo_count": hypo_count,
            "level2_hypo_lt54_count": level2_hypo,
            "nocturnal_hypo_count": nocturnal_hypo_count,
            "nocturnal_severe_lt65_count": nocturnal_severe_count,
            "dawn_rise_mg_dl": dawn_rise,
            "latest_glucose": round(float(g.iloc[-1]), 1),
            "latest_timestamp": end_dt.strftime("%Y-%m-%d %H:%M"),
        },
        "agp_hourly": agp_hourly,
        "meals": {
            "total_meals": int(len(meals_df)),
            "by_session": by_session,
            "gi_breakdown": dict(gi_counts),
            "avg_carbs_g": round(float(meals_df["Carbohydrates by difference_g"].mean()), 1) if len(meals_df) else 0.0,
            "avg_fiber_g": round(float(meals_df["Total Dietary Fibre_g"].mean()), 1) if len(meals_df) else 0.0,
        },
        "medications": med_summary,
        "activity": {
            "total_steps": int(df["Activity_Steps_15min"].sum()),
            "avg_daily_steps": avg_daily_steps,
        },
    }


# =============================================================================
# 3. LAYER 2 (INFORMATION): VALIDATED HL7 FHIR R5 BUNDLE
# =============================================================================
def _to_fhir_dt(ts: pd.Timestamp) -> str:
    dt = datetime(ts.year, ts.month, ts.day, ts.hour, ts.minute, ts.second, tzinfo=LOCAL_TZ)
    return dt.isoformat()


def build_layer2_fhir_bundle(
    patient_id: str,
    profile: dict[str, Any],
    df: pd.DataFrame,
    output_path: Path,
) -> dict[str, Any]:
    fhir_pid = sanitize_fhir_id(patient_id)
    pat_ref = {"reference": f"Patient/{fhir_pid}", "display": patient_id}
    first_dt = _to_fhir_dt(df["Parsed_Time"].iloc[0])

    entries: list[BundleEntry] = []
    counts: Counter[str] = Counter()

    def add_res(res: Any) -> None:
        rtype = res.get_resource_type()
        entries.append(BundleEntry(fullUrl=f"urn:dikw:fhir:{fhir_pid}:{rtype}:{res.id}", resource=res))
        counts[rtype] += 1

    # 1. Patient resource
    gender_map = {"m": "male", "male": "male", "f": "female", "female": "female"}
    gender = gender_map.get(str(profile.get("Sex", "")).lower(), "unknown")
    add_res(
        FHIRPatient(
            id=fhir_pid,
            active=True,
            gender=gender,
            identifier=[{"system": "urn:dikw:diabetes-digital-twin:patient-id", "value": patient_id}],
        )
    )

    # 2. Conditions (Type 2 Diabetes + Comorbidities with SNOMED CT)
    cond_keys = ["Type2_Diabetes"]
    for raw_c in split_semicolon_field(profile.get("Comorbidities")):
        ck = match_condition_key(raw_c)
        if ck not in cond_keys:
            cond_keys.append(ck)

    for idx, ck in enumerate(cond_keys, start=1):
        meta = CONDITION_REGISTRY.get(ck, {"snomed": "64572001", "display": ck.replace("_", " ")})
        add_res(
            Condition(
                id=sanitize_fhir_id(f"cond-{fhir_pid}-{idx}"),
                clinicalStatus={"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]},
                verificationStatus={"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-ver-status", "code": "confirmed"}]},
                code={
                    "coding": [{"system": "http://snomed.info/sct", "code": meta["snomed"], "display": meta["display"]}],
                    "text": meta["display"],
                },
                subject=pat_ref,
                recordedDate=first_dt,
            )
        )

    # 3. Allergies & Dietary Restrictions (AllergyIntolerance)
    all_allergies = split_semicolon_field(profile.get("Drug_Allergies")) + split_semicolon_field(
        profile.get("Food_Allergies_Restrictions")
    )
    for idx, al in enumerate(all_allergies, start=1):
        al_meta = ALLERGY_REGISTRY.get(
            al,
            {"snomed": "419199007", "display": al.replace("_", " "), "category": "food"},
        )
        add_res(
            AllergyIntolerance(
                id=sanitize_fhir_id(f"allergy-{fhir_pid}-{idx}"),
                clinicalStatus={"coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", "code": "active"}]},
                category=[al_meta["category"]],
                code={
                    "coding": [{"system": "http://snomed.info/sct", "code": al_meta["snomed"], "display": al_meta["display"]}],
                    "text": al_meta["display"],
                },
                patient=pat_ref,
            )
        )

    # 4. Baseline Clinical Lab & Vital Observations (LOINC)
    lab_fields = [
        ("bmi", "BMI_kg_m2"),
        ("hba1c", "Baseline_HbA1c_pct"),
        ("egfr", "eGFR_mL_min"),
        ("creatinine", "Serum_Creatinine_mg_dL"),
        ("alt", "ALT_U_L"),
        ("sbp", "Systolic_BP_mmHg"),
        ("dbp", "Diastolic_BP_mmHg"),
        ("body_temperature", "Body_Temperature_C"),
        ("spo2", "SpO2_pct"),
        ("ldl", "LDL_Cholesterol_mg_dL"),
        ("triglycerides", "Triglycerides_mg_dL"),
    ]
    for lkey, pfield in lab_fields:
        val = _safe_float(profile.get(pfield), -1.0)
        if val >= 0:
            lmeta = LOINC_CODES[lkey]
            add_res(
                Observation(
                    id=sanitize_fhir_id(f"lab-{fhir_pid}-{lkey}"),
                    status="final",
                    code={"coding": [{"system": "http://loinc.org", "code": lmeta["code"], "display": lmeta["display"]}]},
                    subject=pat_ref,
                    effectiveDateTime=first_dt,
                    valueQuantity={"value": round(val, 2), "unit": lmeta["unit"], "system": "http://unitsofmeasure.org"},
                )
            )

    # 5. Time-series CGM Observations, NutritionIntakes, MedicationAdministrations
    meal_idx = 0
    med_idx = 0
    for row_idx, row in df.iterrows():
        dt_iso = _to_fhir_dt(row["Parsed_Time"])

        # CGM Observation (LOINC 14749-6)
        add_res(
            Observation(
                id=f"obs-cgm-{int(row_idx) + 1:04d}",
                status="final",
                code={
                    "coding": [{"system": "http://loinc.org", "code": "14749-6", "display": "Glucose [Mass/volume] in Serum or Plasma"}],
                    "text": "Historic Blood Glucose (CGM)",
                },
                subject=pat_ref,
                effectiveDateTime=dt_iso,
                valueQuantity={
                    "value": round(float(row["Historic Glucose (mg/dL)"]), 2),
                    "unit": "mg/dL",
                    "system": "http://unitsofmeasure.org",
                    "code": "mg/dL",
                },
            )
        )

        # NutritionIntake
        if row["session"] is not None:
            meal_idx += 1
            sess = str(row["session"])
            gi_cat = str(row["Meal_GI_Category"] or "Medium_GI")
            items = []
            for col, slug, disp, unit in [
                ("Total Energy (Kcal)", "energy", "Total Energy", "kcal"),
                ("Carbohydrates by difference_g", "carbohydrates", "Carbohydrates", "g"),
                ("Protein_g", "protein", "Protein", "g"),
                ("Total Fat_g", "fat", "Total Fat", "g"),
                ("Total Dietary Fibre_g", "fiber", "Total Dietary Fibre", "g"),
            ]:
                items.append(
                    NutritionIntakeConsumedItem(
                        type={"coding": [{"system": "urn:dikw:nutrition:macronutrient-type", "code": slug, "display": disp}]},
                        nutritionProduct={
                            "concept": {
                                "coding": [{"system": "http://purl.obolibrary.org/obo/foodon", "code": "FOODON:00001002", "display": f"{disp} ({gi_cat})"}]
                            }
                        },
                        amount={"value": round(float(row[col]), 2), "unit": unit, "system": "http://unitsofmeasure.org", "code": unit},
                    )
                )
            add_res(
                NutritionIntake(
                    id=f"nut-meal-{meal_idx:03d}-{sess.lower()}",
                    status="completed",
                    code={
                        "coding": [{"system": "urn:dikw:nutrition:meal-session", "code": sess, "display": SESSION_LABELS.get(sess, sess)}],
                        "text": f"{SESSION_LABELS.get(sess, sess)} | GI:{gi_cat}",
                    },
                    subject=pat_ref,
                    occurrenceDateTime=dt_iso,
                    consumedItem=items,
                )
            )

        # Oral Antidiabetic Medications
        for drug_key in ["Glynase", "Metformin", "Vildagliptin"]:
            spec = DRUG_REGISTRY[drug_key]
            dose = float(row[spec["column"]])
            if dose > 0:
                med_idx += 1
                add_res(
                    MedicationAdministration(
                        id=f"med-{drug_key.lower()}-{med_idx:04d}",
                        status="completed",
                        medication={
                            "concept": {
                                "coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": spec["rxnorm"], "display": spec["display"]}]
                            }
                        },
                        subject=pat_ref,
                        occurenceDateTime=dt_iso,
                        dosage=MedicationAdministrationDosage(
                            text=f"{dose:g} {spec['unit']}",
                            dose={"value": round(dose, 2), "unit": spec["unit"], "system": "http://unitsofmeasure.org"},
                        ),
                    )
                )

        # Insulin Administrations
        ins_u = float(row["Insulin_Units"])
        if ins_u > 0 and row["Insulin_Type"]:
            dkey = match_drug_key(row["Insulin_Type"]) or "Insulin_Lispro"
            spec = DRUG_REGISTRY[dkey]
            med_idx += 1
            add_res(
                MedicationAdministration(
                    id=f"med-ins-{med_idx:04d}",
                    status="completed",
                    medication={
                        "concept": {
                            "coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": spec["rxnorm"], "display": spec["display"]}]
                        }
                    },
                    subject=pat_ref,
                    occurenceDateTime=dt_iso,
                    dosage=MedicationAdministrationDosage(
                        text=f"{ins_u:g} U",
                        dose={"value": round(ins_u, 2), "unit": "U", "system": "http://unitsofmeasure.org"},
                    ),
                )
            )

        # Non-Diabetes Medications (Prednisone, Propranolol, Hydrochlorothiazide, etc.)
        om_dose = float(row["Other_Med_Dose_mg"])
        if om_dose > 0 and row["Other_Med_Taken"]:
            dkey = match_drug_key(row["Other_Med_Taken"])
            if dkey and dkey in DRUG_REGISTRY:
                spec = DRUG_REGISTRY[dkey]
                med_idx += 1
                add_res(
                    MedicationAdministration(
                        id=f"med-other-{med_idx:04d}",
                        status="completed",
                        medication={
                            "concept": {
                                "coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": spec["rxnorm"], "display": spec["display"]}]
                            }
                        },
                        subject=pat_ref,
                        occurenceDateTime=dt_iso,
                        dosage=MedicationAdministrationDosage(
                            text=f"{om_dose:g} mg",
                            dose={"value": round(om_dose, 2), "unit": "mg", "system": "http://unitsofmeasure.org"},
                        ),
                    )
                )

    bundle = Bundle(id=f"bundle-{fhir_pid}", type="collection", entry=entries)
    json_str = bundle.model_dump_json(indent=2, exclude_none=True)
    # Round-trip FHIR R5 Pydantic validation
    Bundle.model_validate_json(json_str)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json_str, encoding="utf-8")

    return {
        "fhir_version": "R5",
        "bundle_id": bundle.id,
        "total_resources": int(sum(counts.values())),
        "resource_counts": dict(counts),
        "validated": True,
        "file_size_kb": round(output_path.stat().st_size / 1024.0, 1),
    }


# =============================================================================
# 4. LAYER 3 (KNOWLEDGE) + LAYER 4A (DEDUCTIVE PELLET SWRL REASONING)
#    Modular Architecture: 1 Shared TBox + 1 Shared Reference ABox + N Patient ABoxes
# =============================================================================
def _extract_active_drugs(profile: dict[str, Any], df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Determine active drugs taken by the patient from CGM log + static profile."""
    active: dict[str, dict[str, Any]] = {}
    for dkey in ["Glynase", "Metformin", "Vildagliptin"]:
        col = DRUG_REGISTRY[dkey]["column"]
        doses = df[df[col] > 0][col]
        if len(doses) > 0:
            active[dkey] = {"count": int(len(doses)), "typical_dose": float(doses.median()), "source": "cgm_log"}

    for ins_t, grp in df[df["Insulin_Units"] > 0].groupby("Insulin_Type"):
        dk = match_drug_key(ins_t)
        if dk:
            active[dk] = {"count": int(len(grp)), "typical_dose": float(grp["Insulin_Units"].median()), "source": "cgm_log"}

    for omed, grp in df[df["Other_Med_Dose_mg"] > 0].groupby("Other_Med_Taken"):
        dk = match_drug_key(omed)
        if dk:
            active[dk] = {"count": int(len(grp)), "typical_dose": float(grp["Other_Med_Dose_mg"].median()), "source": "cgm_log"}

    # Also inspect static profile strings so medications prescribed even if 0 doses logged are represented
    for field in ["Prescribed_Diabetes_Regimen", "Non_Diabetes_Meds"]:
        text = str(profile.get(field, ""))
        for part in split_semicolon_field(text.replace("+", ";")):
            dk = match_drug_key(part)
            if dk and dk not in active:
                active[dk] = {"count": 0, "typical_dose": DRUG_REGISTRY[dk]["default_dose"], "source": "profile"}

    return active


def build_layer3_and_4a_phkg(
    patient_id: str,
    profile: dict[str, Any],
    df: pd.DataFrame,
    audit: dict[str, Any],
    asserted_owl_path: Path,
    inferred_owl_path: Path,
    run_pellet: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Build Layer 3 Modular OWL 2 Patient ABox (owl:imports shared Reference ABox & TBox),
    run Pellet SWRL reasoning across the 16 canonical TBox clinical rules, and produce
    structured deductive clinical alerts + interactive PHKG graph JSON.
    """
    pid_iri = sanitize_iri(patient_id)
    world, tbox_onto, ref_onto, abox_onto, shared_manifest = create_patient_abox_context(patient_id)

    active_drugs = _extract_active_drugs(profile, df)

    with abox_onto:
        p_ind = tbox_onto.Patient(pid_iri)
        p_ind.label = [f"Patient {patient_id} | DIKW Personal Health Knowledge Graph"]
        p_ind.hasAgeYears = float(profile["Age_Years"])
        p_ind.hasBMI = float(profile["BMI_kg_m2"])
        p_ind.hasHbA1cValue = float(profile["Baseline_HbA1c_pct"])
        p_ind.hasEGFRValue = float(profile["eGFR_mL_min"])
        p_ind.hasALTValue = float(profile["ALT_U_L"])
        p_ind.hasSleepHours = float(profile["Sleep_Avg_Hours"])

        # Conditions: link to canonical SNOMED individuals in shared reference.owl
        cond_keys = ["Type2_Diabetes"]
        for raw_c in split_semicolon_field(profile.get("Comorbidities")):
            ck = match_condition_key(raw_c)
            if ck not in cond_keys:
                cond_keys.append(ck)

        created_conditions: list[dict[str, str]] = []
        for ck in cond_keys:
            meta = CONDITION_REGISTRY.get(ck, {"snomed": "64572001", "display": ck.replace("_", " "), "owl_class": "Disease"})
            ref_name = f"Cond_{sanitize_iri(ck)}"
            c_ind = ref_onto[ref_name]
            if c_ind is None:
                cls_obj = getattr(tbox_onto, meta["owl_class"], tbox_onto.Disease)
                c_ind = cls_obj(ref_name)
                c_ind.label = [f"SNOMED:{meta['snomed']} | {meta['display']}"]
            p_ind.hasCondition.append(c_ind)
            created_conditions.append({"key": ck, "snomed": meta["snomed"], "display": meta["display"], "owl_class": meta["owl_class"]})

        # Allergies & Dietary Restrictions: link to canonical SNOMED individuals in shared reference.owl
        allergy_keys = split_semicolon_field(profile.get("Drug_Allergies")) + split_semicolon_field(
            profile.get("Food_Allergies_Restrictions")
        )
        created_allergies: list[dict[str, str]] = []
        for ak in allergy_keys:
            meta = ALLERGY_REGISTRY.get(ak, {"snomed": "419199007", "display": ak.replace("_", " "), "category": "food", "owl_class": "Allergy_Or_Restriction"})
            ref_name = f"Allergy_{sanitize_iri(ak)}"
            a_ind = ref_onto[ref_name]
            if a_ind is None:
                cls_obj = getattr(tbox_onto, meta["owl_class"], tbox_onto.Allergy_Or_Restriction)
                a_ind = cls_obj(ref_name)
                a_ind.label = [f"SNOMED:{meta['snomed']} | {meta['display']}"]
            p_ind.hasAllergy.append(a_ind)
            created_allergies.append({"key": ak, "snomed": meta["snomed"], "display": meta["display"], "category": meta["category"]})

        # Drugs: link patient directly to canonical RxNorm Drug individuals in shared reference.owl
        # (All candidate drugs like Pioglitazone, Metformin, Glynase, Vildagliptin already exist
        #  in reference.owl so SWRL contraindication rules infer hasForbiddenDrug without duplication.)
        drug_inds: dict[str, Any] = {}
        for dk, meta in DRUG_REGISTRY.items():
            d_ind = ref_onto[meta["iri_name"]]
            if d_ind is not None:
                drug_inds[dk] = d_ind
        for dk in sorted(active_drugs.keys()):
            if dk in drug_inds:
                p_ind.tookDrug.append(drug_inds[dk])

        # Patient-specific Observations, Meals, and Medication Events (ABox-only individuals)
        meal_records: list[dict[str, Any]] = []
        obs_count = 0
        meal_count = 0
        med_ev_count = 0

        for idx, row in df.iterrows():
            obs_count += 1
            dt_iso = _to_fhir_dt(row["Parsed_Time"])
            g_val = float(row["Historic Glucose (mg/dL)"])

            obs_ind = tbox_onto.Observation(f"Obs_{obs_count:04d}")
            obs_ind.hasGlucoseValue = g_val
            obs_ind.hasStepCount15Min = float(row["Activity_Steps_15min"])
            obs_ind.hasTimestamp = dt_iso
            p_ind.hasObservation.append(obs_ind)

            if row["session"] is not None:
                meal_count += 1
                mid = f"Meal_{meal_count:03d}"
                gi_cat = str(row["Meal_GI_Category"] or "Medium_GI")
                m_cls = tbox_onto.High_GI_Meal if gi_cat == "High_GI" else tbox_onto.Meal
                m_ind = m_cls(mid)
                m_ind.hasCarbsGrams = float(row["Carbohydrates by difference_g"])
                m_ind.hasProteinGrams = float(row["Protein_g"])
                m_ind.hasFatGrams = float(row["Total Fat_g"])
                m_ind.hasFiberGrams = float(row["Total Dietary Fibre_g"])
                m_ind.hasEnergyKcal = float(row["Total Energy (Kcal)"])
                m_ind.hasMealSession = str(row["session"])
                m_ind.hasGICategory = gi_cat
                m_ind.hasTimestamp = dt_iso
                sess_lbl = SESSION_LABELS.get(str(row["session"]), str(row["session"]))
                m_ind.label = [f"Session:{row['session']} ({sess_lbl}) | {gi_cat} | {dt_iso}"]
                p_ind.consumedMeal.append(m_ind)
                meal_records.append(
                    {
                        "meal_id": mid,
                        "timestamp": row["Parsed_Time"].strftime("%Y-%m-%d %H:%M"),
                        "timestamp_iso": dt_iso,
                        "session": str(row["session"]),
                        "session_label": sess_lbl,
                        "gi_category": gi_cat,
                        "carbs_g": round(float(row["Carbohydrates by difference_g"]), 1),
                        "fiber_g": round(float(row["Total Dietary Fibre_g"]), 1),
                        "protein_g": round(float(row["Protein_g"]), 1),
                        "fat_g": round(float(row["Total Fat_g"]), 1),
                        "energy_kcal": round(float(row["Total Energy (Kcal)"]), 1),
                        "glucose_at_meal": round(g_val, 1),
                    }
                )

            # Medication Events (patient-specific doses linked to canonical reference.owl Drugs)
            for dk in ["Glynase", "Metformin", "Vildagliptin"]:
                dose = float(row[DRUG_REGISTRY[dk]["column"]])
                if dose > 0 and dk in drug_inds:
                    med_ev_count += 1
                    me = tbox_onto.Medication_Event(f"MedEvent_{med_ev_count:04d}")
                    me.administeredDrug = drug_inds[dk]
                    me.hasAdminDoseMg = dose
                    me.hasTimestamp = dt_iso
                    p_ind.hadMedicationEvent.append(me)

            if float(row["Insulin_Units"]) > 0 and row["Insulin_Type"]:
                dk = match_drug_key(row["Insulin_Type"])
                if dk and dk in drug_inds:
                    med_ev_count += 1
                    me = tbox_onto.Medication_Event(f"MedEvent_{med_ev_count:04d}")
                    me.administeredDrug = drug_inds[dk]
                    me.hasAdminDoseMg = float(row["Insulin_Units"])
                    me.hasTimestamp = dt_iso
                    p_ind.hadMedicationEvent.append(me)

            if float(row["Other_Med_Dose_mg"]) > 0 and row["Other_Med_Taken"]:
                dk = match_drug_key(row["Other_Med_Taken"])
                if dk and dk in drug_inds:
                    med_ev_count += 1
                    me = tbox_onto.Medication_Event(f"MedEvent_{med_ev_count:04d}")
                    me.administeredDrug = drug_inds[dk]
                    me.hasAdminDoseMg = float(row["Other_Med_Dose_mg"])
                    me.hasTimestamp = dt_iso
                    p_ind.hadMedicationEvent.append(me)

    asserted_owl_path.parent.mkdir(parents=True, exist_ok=True)
    abox_onto.save(file=str(asserted_owl_path), format="rdfxml")
    write_patient_protege_catalog(asserted_owl_path.parent)

    abox_individuals_count = len([i for i in abox_onto.individuals() if not isinstance(i, Imp)])
    layer3_stats = {
        "architecture": "modular_shared_tbox_reference_abox",
        "ontology_iri": abox_onto.base_iri,
        "abox_iri": abox_onto.base_iri.rstrip("#"),
        "tbox_iri": TBOX_IRI,
        "reference_iri": REFERENCE_IRI,
        "imports": [REFERENCE_IRI, TBOX_IRI],
        "classes_count": shared_manifest["tbox"]["classes_count"],
        "object_properties_count": shared_manifest["tbox"]["object_properties_count"],
        "data_properties_count": shared_manifest["tbox"]["data_properties_count"],
        "abox_classes_duplicated": len(list(abox_onto.classes())),
        "individuals_total": abox_individuals_count,
        "shared_reference_individuals_count": shared_manifest["reference_abox"]["individuals_count"],
        "observations_count": obs_count,
        "meals_count": meal_count,
        "med_events_count": med_ev_count,
        "conditions_count": len(created_conditions),
        "allergies_count": len(created_allergies),
        "file_size_kb": round(asserted_owl_path.stat().st_size / 1024.0, 1),
        "tbox_file_size_kb": shared_manifest["tbox"]["file_size_kb"],
        "reference_file_size_kb": shared_manifest["reference_abox"]["file_size_kb"],
    }

    # Execute Pellet reasoner over import closure (shared TBox + Reference + patient ABox);
    # inferred assertions materialize cleanly inside `abox_onto` without mutating TBox/Reference.
    pellet_ran = False
    inconsistent_classes: list[str] = []
    if run_pellet:
        try:
            with abox_onto:
                sync_reasoner_pellet(
                    world,
                    infer_property_values=True,
                    infer_data_property_values=True,
                )
            inconsistent_classes = [c.name for c in world.inconsistent_classes()]
            pellet_ran = True
        except Exception as exc:
            pellet_ran = False
            inconsistent_classes = [f"Pellet fallback: {exc}"]

    inferred_owl_path.parent.mkdir(parents=True, exist_ok=True)
    abox_onto.save(file=str(inferred_owl_path), format="rdfxml")

    # Collect inferred results from Pellet (with deterministic fallback if Pellet disabled)
    if pellet_ran:
        hyper_count = len(list(tbox_onto.Hyperglycemic_Episode.instances()))
        hypo_count = len(list(tbox_onto.Hypoglycemic_Episode.instances()))
        forbidden_meal_ids = {m.name for m in p_ind.hasForbiddenFood}
        low_fiber_ids = {m.name for m in tbox_onto.Low_Fiber_Risk_Meal.instances()}
        forbidden_drug_iris = sorted({d.name for d in p_ind.hasForbiddenDrug})
        caution_drug_iris = sorted({d.name for d in p_ind.hasCautionDrug})
        inferred_patient_classes = sorted(
            {
                c.name
                for c in p_ind.is_a
                if hasattr(c, "name") and c.name != "Patient" and c.name != "Thing"
            }
        )
    else:
        hyper_count = audit["glucose_metrics"]["hyper_gt180_count"]
        hypo_count = audit["glucose_metrics"]["hypo_count"]
        forbidden_meal_ids = {m["meal_id"] for m in meal_records if m["carbs_g"] > 75.0}
        low_fiber_ids = {m["meal_id"] for m in meal_records if m["carbs_g"] > 50.0 and m["fiber_g"] < 8.0}
        forbidden_drug_iris, caution_drug_iris, inferred_patient_classes = _fallback_deductions(
            profile, active_drugs, cond_keys, allergy_keys, meal_records, hypo_count
        )

    # Enrich alcohol + SU nocturnal hypo and OSA dawn phenomenon checks (temporal + profile)
    alcohol_status = str(profile.get("Smoking_Alcohol_Status", "")).lower()
    if "alcohol" in alcohol_status and "Glynase" in active_drugs and audit["glucose_metrics"]["nocturnal_hypo_count"] > 0:
        if "Nocturnal_Hypoglycemia_Risk_Patient" not in inferred_patient_classes:
            inferred_patient_classes.append("Nocturnal_Hypoglycemia_Risk_Patient")

    if ("Obstructive_Sleep_Apnea" in cond_keys or float(profile["Sleep_Avg_Hours"]) < 6.0) and audit["glucose_metrics"]["dawn_rise_mg_dl"] > 15.0:
        if "Dawn_Phenomenon_Risk_Patient" not in inferred_patient_classes:
            inferred_patient_classes.append("Dawn_Phenomenon_Risk_Patient")

    forbidden_meals = [m for m in meal_records if m["meal_id"] in forbidden_meal_ids]
    low_fiber_meals = [m for m in meal_records if m["meal_id"] in low_fiber_ids]

    # Build rich structured clinical alerts for both Doctor & Patient portals
    alerts = _build_clinical_alerts(
        patient_id=patient_id,
        profile=profile,
        audit=audit,
        active_drugs=active_drugs,
        cond_keys=cond_keys,
        allergy_keys=allergy_keys,
        forbidden_drug_iris=forbidden_drug_iris,
        caution_drug_iris=caution_drug_iris,
        inferred_patient_classes=inferred_patient_classes,
        forbidden_meals=forbidden_meals,
        low_fiber_meals=low_fiber_meals,
    )

    # Build interactive PHKG Graph JSON (asserted Layer 3 + inferred Layer 4A)
    graph_json = build_phkg_graph_json(
        patient_id=patient_id,
        profile=profile,
        created_conditions=created_conditions,
        created_allergies=created_allergies,
        active_drugs=active_drugs,
        forbidden_drug_iris=forbidden_drug_iris,
        caution_drug_iris=caution_drug_iris,
        inferred_patient_classes=inferred_patient_classes,
        forbidden_meals=forbidden_meals,
        low_fiber_meals=low_fiber_meals,
        hyper_count=hyper_count,
        hypo_count=hypo_count,
    )

    layer4a_results = {
        "reasoner": "Pellet (owlready2 sync_reasoner_pellet)" if pellet_ran else "Deterministic SWRL Evaluator",
        "pellet_verified": pellet_ran and len(inconsistent_classes) == 0,
        "swrl_rules_count": len(CLINICAL_SWRL_RULES),
        "swrl_rules": [{"name": n, "rule": r} for n, r in CLINICAL_SWRL_RULES],
        "consistency_check": {
            "is_consistent": len(inconsistent_classes) == 0 if pellet_ran else True,
            "inconsistent_classes": inconsistent_classes if pellet_ran else [],
        },
        "inferred_patient_classes": inferred_patient_classes,
        "forbidden_drugs": forbidden_drug_iris,
        "caution_drugs": caution_drug_iris,
        "active_drugs": [
            {
                "key": dk,
                "iri_name": DRUG_REGISTRY[dk]["iri_name"],
                "display": DRUG_REGISTRY[dk]["display"],
                "rxnorm": DRUG_REGISTRY[dk]["rxnorm"],
                "owl_class": DRUG_REGISTRY[dk]["owl_class"],
                "category": DRUG_REGISTRY[dk]["category"],
                "dose_count": info["count"],
                "typical_dose": info["typical_dose"],
                "unit": DRUG_REGISTRY[dk]["unit"],
                "status": (
                    "forbidden"
                    if DRUG_REGISTRY[dk]["iri_name"] in forbidden_drug_iris
                    else "caution"
                    if DRUG_REGISTRY[dk]["iri_name"] in caution_drug_iris
                    else "safe"
                ),
            }
            for dk, info in active_drugs.items()
        ],
        "conditions": created_conditions,
        "allergies": created_allergies,
        "competency_questions": {
            "CQ1_glycemic_episodes": {
                "Hyperglycemic_Episode_count": hyper_count,
                "Hypoglycemic_Episode_count": hypo_count,
            },
            "CQ2_high_carb_forbidden_meals": {
                "count": len(forbidden_meals),
                "meals": sorted(forbidden_meals, key=lambda x: x["carbs_g"], reverse=True),
            },
            "CQ3_low_fiber_risk_meals": {
                "count": len(low_fiber_meals),
                "meals": sorted(low_fiber_meals, key=lambda x: x["fiber_g"]),
            },
        },
        "all_meals": meal_records,
        "alerts": alerts,
        "risk_level": _compute_overall_risk_level(alerts, audit),
        "graph": graph_json,
    }

    return layer3_stats, layer4a_results


def _fallback_deductions(
    profile: dict[str, Any],
    active_drugs: dict[str, Any],
    cond_keys: list[str],
    allergy_keys: list[str],
    meal_records: list[dict[str, Any]],
    hypo_count: int,
) -> tuple[list[str], list[str], list[str]]:
    forbidden: set[str] = set()
    caution: set[str] = set()
    pclasses: set[str] = set()

    egfr = float(profile["eGFR_mL_min"])
    alt = float(profile["ALT_U_L"])
    age = float(profile["Age_Years"])

    if egfr < 30.0 or "CKD_Stage_4" in cond_keys:
        forbidden.add("Metformin_500mg")
    elif egfr < 45.0 or "CKD_Stage_3b" in cond_keys:
        caution.add("Metformin_500mg")

    if alt > 80.0:
        forbidden.add("Vildagliptin_50mg")
    elif "NAFLD_Hepatic_Impairment" in cond_keys:
        caution.add("Vildagliptin_50mg")

    if "Heart_Failure_NYHA_III" in cond_keys:
        forbidden.add("Pioglitazone_15mg")

    if "Sulfa_Allergy" in allergy_keys:
        forbidden.add("Glynase_5mg")

    if "Glynase" in active_drugs and hypo_count > 0:
        pclasses.add("High_Hypoglycemia_Risk_Patient")
    if "Glynase" in active_drugs and "Propranolol" in active_drugs:
        pclasses.add("Masked_Hypoglycemia_Risk_Patient")
    if age > 70.0:
        pclasses.add("Elderly_Relaxed_Target_Patient")
    if "Prednisone" in active_drugs and any(m["gi_category"] == "High_GI" for m in meal_records):
        pclasses.add("Steroid_HighGI_Spike_Risk_Patient")
    if "Hydrochlorothiazide" in active_drugs:
        pclasses.add("Drug_Induced_Hyperglycemia_Risk_Patient")

    return sorted(forbidden), sorted(caution), sorted(pclasses)


def _build_clinical_alerts(
    patient_id: str,
    profile: dict[str, Any],
    audit: dict[str, Any],
    active_drugs: dict[str, Any],
    cond_keys: list[str],
    allergy_keys: list[str],
    forbidden_drug_iris: list[str],
    caution_drug_iris: list[str],
    inferred_patient_classes: list[str],
    forbidden_meals: list[dict[str, Any]],
    low_fiber_meals: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    active_iris = {DRUG_REGISTRY[dk]["iri_name"] for dk in active_drugs}

    # Rule 5A/5B: Severe Renal Contraindication -> Metformin Blocked
    if "Metformin_500mg" in forbidden_drug_iris:
        is_taking = "Metformin_500mg" in active_iris
        alerts.append(
            {
                "id": "rule_5a_renal_metformin",
                "rule": "SWRL Rule 5A/5B (Renal Guardrail)",
                "severity": "critical",
                "category": "drug-disease",
                "organ": "kidneys",
                "title": "HARD CONTRAINDICATION: Metformin Blocked (Lactic Acidosis Risk)",
                "clinical_detail": (
                    f"eGFR = {profile['eGFR_mL_min']:.0f} mL/min (<30 threshold) / CKD Stage 4 triggers "
                    f"hasForbiddenDrug({patient_id}, Metformin_500mg). "
                    + ("ACTIVE PRESCRIPTION DETECTED — Immediate discontinuation advised." if is_taking else "Blocked from future prescribing.")
                ),
                "patient_message": (
                    "Your kidney function lab (eGFR) is below the safe level for Metformin. "
                    "Please speak with your doctor promptly before taking your next dose."
                ),
                "codes": ["LOINC:33914-3", "SNOMED:431857002", "RxNorm:6809"],
            }
        )
    elif "Metformin_500mg" in caution_drug_iris:
        alerts.append(
            {
                "id": "rule_5c_renal_caution",
                "rule": "SWRL Rule 5C (Renal Dose Caution)",
                "severity": "warning",
                "category": "drug-disease",
                "organ": "kidneys",
                "title": "Renal Dose Caution: CKD Stage 3b Metformin Cap",
                "clinical_detail": (
                    f"eGFR = {profile['eGFR_mL_min']:.0f} mL/min (30–44 range) triggers hasCautionDrug(Metformin_500mg). "
                    "Cap Metformin <= 1000 mg/day and monitor eGFR every 3 months."
                ),
                "patient_message": (
                    "Because your kidneys filter more slowly (eGFR in Stage 3b), your doctor monitors your Metformin dose closely."
                ),
                "codes": ["LOINC:33914-3", "SNOMED:700379002", "RxNorm:6809"],
            }
        )

    # Rule 6A/6B: Hepatic Contraindication -> Vildagliptin
    if "Vildagliptin_50mg" in forbidden_drug_iris:
        alerts.append(
            {
                "id": "rule_6a_hepatic_vilda",
                "rule": "SWRL Rule 6A (Hepatic Guardrail)",
                "severity": "critical",
                "category": "drug-disease",
                "organ": "liver",
                "title": "Hepatic Contraindication: Vildagliptin Blocked (ALT > 80 U/L)",
                "clinical_detail": (
                    f"ALT = {profile['ALT_U_L']:.0f} U/L (>80 U/L) with NAFLD triggers hasForbiddenDrug({patient_id}, Vildagliptin_50mg). "
                    "Switch away from hepatically cleared DPP-4 inhibitor and reassess liver transaminases."
                ),
                "patient_message": (
                    "Your liver enzyme (ALT) is elevated, so your care team should review your Vildagliptin prescription for a liver-safer alternative."
                ),
                "codes": ["LOINC:1742-6", "SNOMED:197315008", "RxNorm:596554"],
            }
        )

    # Rule 7A: Masked Hypoglycemia (Sulfonylurea + Non-Selective Beta-Blocker)
    if "Masked_Hypoglycemia_Risk_Patient" in inferred_patient_classes:
        alerts.append(
            {
                "id": "rule_7a_masked_hypo",
                "rule": "SWRL Rule 7A (Drug-Drug Interaction)",
                "severity": "critical",
                "category": "drug-drug",
                "organ": "brain",
                "title": "Masked Hypoglycemia Risk: Sulfonylurea + Propranolol",
                "clinical_detail": (
                    "Concurrent Glynase (Sulfonylurea, RxNorm:4821) + Propranolol (Non-Selective Beta-Blocker, RxNorm:8787) "
                    "blunts adrenergic tremor/palpitation warning signs during hypoglycemia."
                ),
                "patient_message": (
                    "Propranolol can hide early shaking or fast-heartbeat signs of low blood sugar from Glynase. "
                    "Rely on your CGM alarms rather than symptoms alone."
                ),
                "codes": ["RxNorm:4821", "RxNorm:8787"],
            }
        )

    # Rule 7B: Elderly Relaxed Target
    if "Elderly_Relaxed_Target_Patient" in inferred_patient_classes:
        alerts.append(
            {
                "id": "rule_7b_elderly_target",
                "rule": "SWRL Rule 7B (ADA Geriatric Guardrail)",
                "severity": "info",
                "category": "clinical-target",
                "organ": "brain",
                "title": f"Elderly Relaxed Glycemic Target Active (Age {int(profile['Age_Years'])})",
                "clinical_detail": (
                    f"Age > 70 triggers ADA geriatric target relaxation ({profile['Target_Glucose_Min']:.0f}–{profile['Target_Glucose_Max']:.0f} mg/dL) "
                    "to prioritize fall & severe hypoglycemia prevention."
                ),
                "patient_message": (
                    f"Your personalized safe glucose target is {profile['Target_Glucose_Min']:.0f}–{profile['Target_Glucose_Max']:.0f} mg/dL "
                    "to keep you protected from sudden low-sugar drops."
                ),
                "codes": ["ADA-2025-Elderly"],
            }
        )

    # Rule 8A: Heart Failure -> TZD Block
    if "Pioglitazone_15mg" in forbidden_drug_iris:
        alerts.append(
            {
                "id": "rule_8a_hf_tzd",
                "rule": "SWRL Rule 8A (Cardiac Contraindication)",
                "severity": "warning",
                "category": "drug-disease",
                "organ": "heart",
                "title": "Heart Failure Guardrail: Thiazolidinediones (Pioglitazone) Contraindicated",
                "clinical_detail": (
                    "Heart Failure NYHA Class III (SNOMED:84114007) triggers hasForbiddenDrug(Pioglitazone_15mg) due to fluid retention and decompensation risk."
                ),
                "patient_message": (
                    "Because of your heart condition, certain diabetes pills (TZDs like Pioglitazone) are automatically blocked from recommendations."
                ),
                "codes": ["SNOMED:84114007", "RxNorm:33738"],
            }
        )

    # Rule 8B: Thiazide-induced hyperglycemia
    if "Drug_Induced_Hyperglycemia_Risk_Patient" in inferred_patient_classes:
        alerts.append(
            {
                "id": "rule_8b_thiazide_hyper",
                "rule": "SWRL Rule 8B (Drug-Induced Hyperglycemia)",
                "severity": "warning",
                "category": "drug-effect",
                "organ": "heart",
                "title": "Thiazide-Induced Hyperglycemia Attribution (Hydrochlorothiazide)",
                "clinical_detail": (
                    "Active Hydrochlorothiazide (RxNorm:5487) contributes to potassium-mediated insulin secretion reduction and elevated daytime glucose."
                ),
                "patient_message": (
                    "Your blood pressure water pill (Hydrochlorothiazide) can nudge blood sugars slightly higher; your Digital Twin accounts for this."
                ),
                "codes": ["RxNorm:5487"],
            }
        )

    # Rule 3C: Steroid + High-GI spike
    if "Steroid_HighGI_Spike_Risk_Patient" in inferred_patient_classes:
        alerts.append(
            {
                "id": "rule_3c_steroid_highgi",
                "rule": "SWRL Rule 3C (Cross-Disease Steroid Spike)",
                "severity": "warning",
                "category": "drug-nutrition",
                "organ": "gi",
                "title": "Cross-Disease Corticosteroid + High-GI Meal Spike Attribution",
                "clinical_detail": (
                    "Prednisone (RxNorm:8640) exacerbates hepatic insulin resistance; paired High-GI meals drive steep afternoon/postprandial excursions."
                ),
                "patient_message": (
                    "Prednisone makes your blood sugar react more strongly to fast-digesting (High-GI) carbs. Swapping to Low-GI, high-fiber meals flattens afternoon spikes."
                ),
                "codes": ["RxNorm:8640", "FOODON:00001002"],
            }
        )

    # Rule 9: Sulfa Allergy blocks Sulfonylurea
    if "Glynase_5mg" in forbidden_drug_iris:
        alerts.append(
            {
                "id": "rule_9_sulfa_allergy",
                "rule": "SWRL Rule 9 (Drug Allergy Guardrail)",
                "severity": "critical",
                "category": "allergy",
                "organ": "pancreas",
                "title": "Sulfa Allergy Guardrail: Sulfonylureas (Glynase) Contraindicated",
                "clinical_detail": (
                    "Documented Sulfa_Allergy (SNOMED:387406002) triggers hasForbiddenDrug(Glynase_5mg / Sulfonylurea class)."
                ),
                "patient_message": (
                    "Your documented Sulfa allergy automatically blocks Sulfonylurea medications (like Glynase) from your care plan."
                ),
                "codes": ["SNOMED:387406002", "RxNorm:4821"],
            }
        )

    # Rule 4: Sulfonylurea + Hypoglycemia Guardrail
    if "High_Hypoglycemia_Risk_Patient" in inferred_patient_classes:
        alerts.append(
            {
                "id": "rule_4_su_hypo",
                "rule": "SWRL Rule 4 (Sulfonylurea Hypoglycemia Guardrail)",
                "severity": "warning",
                "category": "glycemic-safety",
                "organ": "pancreas",
                "title": f"High Hypoglycemia Risk on Sulfonylurea ({audit['glucose_metrics']['hypo_count']} events <70 mg/dL)",
                "clinical_detail": (
                    f"Patient on Glynase (Sulfonylurea) recorded {audit['glucose_metrics']['hypo_count']} CGM readings <70 mg/dL. "
                    "Review dinner timing and evening sulfonylurea dose."
                ),
                "patient_message": (
                    f"You had {audit['glucose_metrics']['hypo_count']} low-glucose readings (<70 mg/dL) while taking Glynase. "
                    "Avoid delaying dinner after your evening pill and keep fast-acting carbs handy."
                ),
                "codes": ["RxNorm:4821", "LOINC:14749-6"],
            }
        )

    # Rule 10A: Alcohol + SU Nocturnal Hypo
    if "Nocturnal_Hypoglycemia_Risk_Patient" in inferred_patient_classes:
        alerts.append(
            {
                "id": "rule_10a_alcohol_su",
                "rule": "SWRL Rule 10A (Alcohol + SU Interaction)",
                "severity": "critical",
                "category": "lifestyle-drug",
                "organ": "liver",
                "title": f"Alcohol + Sulfonylurea Nocturnal Hypoglycemia ({audit['glucose_metrics']['nocturnal_hypo_count']} overnight lows)",
                "clinical_detail": (
                    "Moderate alcohol suppresses hepatic gluconeogenesis overnight while Sulfonylurea sustains insulin release, "
                    "triggering nocturnal dips (<65 mg/dL) and morning Somogyi rebound."
                ),
                "patient_message": (
                    "Evening alcohol paired with Glynase can cause silent overnight blood sugar drops followed by morning rebound highs. "
                    "Have a balanced complex-carb snack if drinking and check bedtime glucose."
                ),
                "codes": ["RxNorm:4821", "LOINC:14749-6"],
            }
        )

    # Rule 10B: OSA / Short Sleep Dawn Phenomenon
    if "Dawn_Phenomenon_Risk_Patient" in inferred_patient_classes:
        alerts.append(
            {
                "id": "rule_10b_osa_dawn",
                "rule": "SWRL Rule 10B (OSA / Circadian Dawn Guardrail)",
                "severity": "warning",
                "category": "circadian",
                "organ": "brain",
                "title": f"OSA / Short-Sleep Dawn Phenomenon (+{audit['glucose_metrics']['dawn_rise_mg_dl']:.0f} mg/dL pre-breakfast surge)",
                "clinical_detail": (
                    f"Sleep avg {profile['Sleep_Avg_Hours']:.1f}h/night with OSA correlates with nocturnal cortisol/catecholamine surge "
                    f"driving a +{audit['glucose_metrics']['dawn_rise_mg_dl']:.1f} mg/dL dawn glucose elevation."
                ),
                "patient_message": (
                    f"Short sleep ({profile['Sleep_Avg_Hours']:.1f} hrs) and sleep apnea are pushing your early morning sugars up by ~{audit['glucose_metrics']['dawn_rise_mg_dl']:.0f} mg/dL. "
                    "Improving sleep consistency & CPAP adherence directly helps morning fasting control."
                ),
                "codes": ["SNOMED:78275009"],
            }
        )

    # Dietary / Allergy Filter Info
    food_restrictions = split_semicolon_field(profile.get("Food_Allergies_Restrictions"))
    if food_restrictions:
        alerts.append(
            {
                "id": "rule_9b_food_restrictions",
                "rule": "SWRL Rule 9B (Personalized Dietary Filter)",
                "severity": "info",
                "category": "nutrition",
                "organ": "gi",
                "title": f"Active Dietary Restrictions: {', '.join(r.replace('_', ' ') for r in food_restrictions)}",
                "clinical_detail": (
                    "What-If meal simulator and dietary swaps enforce patient-specific food allergy & organ dietary filters."
                ),
                "patient_message": (
                    f"All meal suggestions automatically respect your dietary restrictions ({', '.join(r.replace('_', ' ') for r in food_restrictions)})."
                ),
                "codes": [ALLERGY_REGISTRY.get(r, {}).get("snomed", "FOODON") for r in food_restrictions],
            }
        )

    # Rule 3A High-Carb meals summary (only if present)
    if forbidden_meals:
        alerts.append(
            {
                "id": "rule_3a_high_carb",
                "rule": "SWRL Rule 3A (High-Carb Meal Guardrail)",
                "severity": "warning" if len(forbidden_meals) >= 3 else "info",
                "category": "nutrition",
                "organ": "gi",
                "title": f"{len(forbidden_meals)} High-Carb Meals Flagged (>75g Carbs)",
                "clinical_detail": (
                    f"Pellet classified {len(forbidden_meals)} meals as High_Carb_Meal / hasForbiddenFood "
                    f"and {len(low_fiber_meals)} meals as Low_Fiber_Risk_Meal (>50g carbs, <8g fiber)."
                ),
                "patient_message": (
                    f"{len(forbidden_meals)} of your logged meals exceeded 75g of carbs. "
                    "Try the What-If simulator below to see how adding fiber or trimming carbs flattens those spikes."
                ),
                "codes": ["FOODON:00001002"],
            }
        )

    # Positive confirmation if clean negative control (e.g. P_006!)
    if not any(a["severity"] in {"critical", "warning"} for a in alerts):
        alerts.append(
            {
                "id": "rule_0_optimal_control",
                "rule": "Pellet SWRL Verification (0 Safety Violations)",
                "severity": "safe",
                "category": "verification",
                "organ": "pancreas",
                "title": "Optimal Glycemic & Pharmacologic Safety Profile",
                "clinical_detail": (
                    f"0 drug contraindications, 0 severe hypoglycemic/hyperglycemic guardrails triggered "
                    f"(TIR = {audit['glucose_metrics']['tir_pct']:.1f}%, GMI = {audit['glucose_metrics']['gmi_pct']:.1f}%)."
                ),
                "patient_message": (
                    f"Great job! Your glucose stayed in your target range {audit['glucose_metrics']['tir_pct']:.1f}% of the time with zero medication safety warnings."
                ),
                "codes": ["LOINC:14749-6"],
            }
        )

    return alerts


def _compute_overall_risk_level(alerts: list[dict[str, Any]], audit: dict[str, Any]) -> str:
    if any(a["severity"] == "critical" for a in alerts):
        return "critical"
    if any(a["severity"] == "warning" for a in alerts) or audit["glucose_metrics"]["tir_pct"] < 70.0:
        return "moderate"
    return "low"


def build_phkg_graph_json(
    patient_id: str,
    profile: dict[str, Any],
    created_conditions: list[dict[str, str]],
    created_allergies: list[dict[str, str]],
    active_drugs: dict[str, Any],
    forbidden_drug_iris: list[str],
    caution_drug_iris: list[str],
    inferred_patient_classes: list[str],
    forbidden_meals: list[dict[str, Any]],
    low_fiber_meals: list[dict[str, Any]],
    hyper_count: int,
    hypo_count: int,
    show_low_fiber: bool = True,
) -> dict[str, Any]:
    """Produce a clean, deterministic node-edge JSON graph for interactive React rendering."""
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    node_ids: set[str] = set()

    def add_node(nid: str, label: str, group: str, subtitle: str = "", details: str = "") -> None:
        if nid not in node_ids:
            node_ids.add(nid)
            nodes.append({"id": nid, "label": label, "group": group, "subtitle": subtitle, "details": details})

    def add_edge(src: str, tgt: str, label: str, inferred: bool = False, severity: str = "normal") -> None:
        edges.append({"source": src, "target": tgt, "label": label, "inferred": inferred, "severity": severity})

    add_node(
        patient_id,
        f"Patient {patient_id}",
        "patient",
        f"{int(profile['Age_Years'])}{profile['Sex']} | HbA1c {profile['Baseline_HbA1c_pct']}%",
        f"eGFR: {profile['eGFR_mL_min']} mL/min | ALT: {profile['ALT_U_L']} U/L | BMI: {profile['BMI_kg_m2']}",
    )

    for c in created_conditions:
        nid = f"cond_{c['key']}"
        add_node(nid, c["display"], "condition", f"SNOMED:{c['snomed']}", f"OWL Class: {c['owl_class']}")
        add_edge(patient_id, nid, "hasCondition", inferred=False)

    for al in created_allergies:
        nid = f"allergy_{al['key']}"
        add_node(nid, al["display"], "allergy", f"SNOMED:{al['snomed']}", f"Category: {al['category']}")
        add_edge(patient_id, nid, "hasAllergy", inferred=False)

    # Active drugs + any forbidden candidate drugs (e.g. Pioglitazone for HF, Glynase for Sulfa)
    shown_drugs = set(active_drugs.keys())
    iri_to_key = {v["iri_name"]: k for k, v in DRUG_REGISTRY.items()}
    for f_iri in forbidden_drug_iris:
        if f_iri in iri_to_key:
            shown_drugs.add(iri_to_key[f_iri])

    for dk in sorted(shown_drugs):
        meta = DRUG_REGISTRY[dk]
        iri = meta["iri_name"]
        is_forb = iri in forbidden_drug_iris
        is_caut = iri in caution_drug_iris
        is_active = dk in active_drugs
        grp = "forbidden_drug" if is_forb else "caution_drug" if is_caut else "drug"
        add_node(
            iri,
            meta["display"],
            grp,
            f"RxNorm:{meta['rxnorm']} | {meta['owl_class']}",
            f"{'Active Regimen' if is_active else 'Candidate / Blocked Class'} | {meta['category']}",
        )
        if is_active:
            add_edge(patient_id, iri, "tookDrug", inferred=False)
        if is_forb:
            add_edge(patient_id, iri, "hasForbiddenDrug (SWRL)", inferred=True, severity="critical")
        elif is_caut:
            add_edge(patient_id, iri, "hasCautionDrug (SWRL)", inferred=True, severity="warning")

    # Glycemic Episode summary nodes
    if hyper_count > 0:
        add_node("Hyper_Episodes", f"Hyperglycemic Episodes", "hyper", f"n = {hyper_count} (>180 mg/dL)", "SWRL Rule 1 Inferred")
        add_edge(patient_id, "Hyper_Episodes", "Rule 1: Hyperglycemic", inferred=True, severity="warning")
    if hypo_count > 0:
        add_node("Hypo_Episodes", f"Hypoglycemic Episodes", "hypo", f"n = {hypo_count} (<70 mg/dL)", "SWRL Rule 2 Inferred")
        add_edge(patient_id, "Hypo_Episodes", "Rule 2: Hypoglycemic", inferred=True, severity="critical")

    # Inferred Patient Risk Classes
    for pcls in inferred_patient_classes:
        nid = f"cls_{pcls}"
        add_node(nid, pcls.replace("_", " "), "alert", "Pellet SWRL Deduction", f"rdf:type {pcls}")
        add_edge(patient_id, nid, "rdf:type (SWRL)", inferred=True, severity="critical")

    # Top forbidden meals (limit to 6 so graph stays crisp & legible)
    for m in forbidden_meals[:6]:
        nid = m["meal_id"]
        add_node(
            nid,
            f"{nid} ({m['carbs_g']:.0f}g C)",
            "forbidden_meal",
            f"{m['session_label']} | {m['gi_category']}",
            f"Carbs: {m['carbs_g']}g | Fiber: {m['fiber_g']}g | {m['timestamp']}",
        )
        add_edge(patient_id, nid, "hasForbiddenFood (3A)", inferred=True, severity="critical")

    if show_low_fiber:
        for m in low_fiber_meals[:4]:
            if m["meal_id"] not in node_ids:
                nid = m["meal_id"]
                add_node(
                    nid,
                    f"{nid} ({m['carbs_g']:.0f}g C / {m['fiber_g']:.0f}g F)",
                    "low_fiber_meal",
                    f"{m['session_label']} | Low Fiber",
                    f"Carbs: {m['carbs_g']}g | Fiber: {m['fiber_g']}g | {m['timestamp']}",
                )
                add_edge(patient_id, nid, "Low_Fiber_Risk (3B)", inferred=True, severity="warning")

    return {"nodes": nodes, "edges": edges}


# =============================================================================
# 5. LAYER 4B (PREDICTIVE TWIN): CLOSED-LOOP SELF-CALIBRATING DIGITAL TWIN
# =============================================================================
def engineer_twin_features(df_in: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """
    Engineer strictly causal zero-leakage features from the patient's PHKG timeline,
    including oral meds, insulin (rapid & basal), steroids, activity steps, GI, and
    Pellet-inferred SWRL symbolic flags.
    """
    df = df_in.copy().sort_values("Parsed_Time").reset_index(drop=True)
    g = df["Historic Glucose (mg/dL)"].astype(float)

    df["g_lag0"] = g
    df["g_lag1"] = g.shift(1)
    df["g_lag2"] = g.shift(2)
    df["g_lag3"] = g.shift(3)
    df["g_lag4"] = g.shift(4)
    df["g_delta_15m"] = df["g_lag0"] - df["g_lag1"]
    df["g_delta_30m"] = df["g_lag0"] - df["g_lag2"]

    feature_cols = ["g_lag0", "g_lag1", "g_lag2", "g_lag3", "g_lag4", "g_delta_15m", "g_delta_30m"]

    # Meal macronutrient rolling causal windows (1h, 2h, 3h)
    for col, short in [
        ("Carbohydrates by difference_g", "carbs"),
        ("Protein_g", "protein"),
        ("Total Fat_g", "fat"),
        ("Total Dietary Fibre_g", "fiber"),
        ("Total Energy (Kcal)", "energy"),
    ]:
        s = df[col].fillna(0.0).astype(float)
        for hrs, steps in [(1, 4), (2, 8), (3, 12)]:
            fn = f"{short}_{hrs}h"
            df[fn] = s.rolling(window=steps, min_periods=1).sum()
            feature_cols.append(fn)

    # Meal GI numeric intensity
    gi_num = df["Meal_GI_Category"].map({"High_GI": 2.0, "Medium_GI": 1.0, "Low_GI": 0.3}).fillna(0.0)
    df["gi_load_2h"] = (gi_num * df["Carbohydrates by difference_g"].fillna(0.0)).rolling(window=8, min_periods=1).sum()
    feature_cols.append("gi_load_2h")

    # Oral antidiabetic drugs
    for col, short in [
        ("Drug-1 - GLYNASE", "glynase"),
        ("Drug-2 - METFORMIN", "metformin"),
        ("Drug-3 - VILDA", "vilda"),
    ]:
        s = df[col].fillna(0.0).astype(float)
        for hrs, steps in [(1, 4), (2, 8), (4, 16)]:
            fn = f"{short}_{hrs}h"
            df[fn] = s.rolling(window=steps, min_periods=1).sum()
            feature_cols.append(fn)

    # Insulin (Rapid Lispro & Basal Glargine)
    ins_col = df["Insulin_Type"].astype(object).fillna("").astype(str)
    is_rapid = ins_col.str.contains("Lispro", case=False)
    is_basal = ins_col.str.contains("Glargine", case=False)
    rapid_u = np.where(is_rapid, df["Insulin_Units"].fillna(0.0), 0.0)
    basal_u = np.where(is_basal, df["Insulin_Units"].fillna(0.0), 0.0)
    df["rapid_insulin_3h"] = pd.Series(rapid_u).rolling(window=12, min_periods=1).sum()
    df["basal_insulin_12h"] = pd.Series(basal_u).rolling(window=48, min_periods=1).sum()
    feature_cols.extend(["rapid_insulin_3h", "basal_insulin_12h"])

    # Steroid / glucose-affecting drug rolling effect
    other_med_col = df["Other_Med_Taken"].astype(object).fillna("").astype(str)
    is_steroid = other_med_col.str.contains("Prednisone", case=False)
    df["steroid_12h"] = pd.Series(np.where(is_steroid, df["Other_Med_Dose_mg"].fillna(0.0), 0.0)).rolling(
        window=48, min_periods=1
    ).sum()
    feature_cols.append("steroid_12h")

    # Dynamic physical activity steps (1h & 2h windows)
    steps_s = df["Activity_Steps_15min"].fillna(0.0).astype(float)
    df["steps_1h"] = steps_s.rolling(window=4, min_periods=1).sum()
    df["steps_2h"] = steps_s.rolling(window=8, min_periods=1).sum()
    feature_cols.extend(["steps_1h", "steps_2h"])

    # Cyclical Time-of-Day
    hr_frac = df["Parsed_Time"].dt.hour + df["Parsed_Time"].dt.minute / 60.0
    df["tod_sin"] = np.sin(2.0 * np.pi * hr_frac / 24.0)
    df["tod_cos"] = np.cos(2.0 * np.pi * hr_frac / 24.0)
    feature_cols.extend(["tod_sin", "tod_cos"])

    # Pellet-inferred symbolic features
    df["kg_is_hyper"] = (g > 180.0).astype(float)
    df["kg_is_hypo"] = (g < 70.0).astype(float)
    c_raw = df["Carbohydrates by difference_g"].fillna(0.0)
    f_raw = df["Total Dietary Fibre_g"].fillna(0.0)
    df["kg_is_high_carb_meal"] = (c_raw > 75.0).astype(float)
    df["kg_is_low_fiber_meal"] = ((c_raw > 50.0) & (f_raw < 8.0)).astype(float)

    df["kg_high_carb_3h"] = df["kg_is_high_carb_meal"].rolling(window=12, min_periods=1).sum()
    df["kg_low_fiber_risk_3h"] = df["kg_is_low_fiber_meal"].rolling(window=12, min_periods=1).sum()
    df["kg_hyper_episodes_3h"] = df["kg_is_hyper"].rolling(window=12, min_periods=1).sum()
    df["kg_hypo_episodes_6h"] = df["kg_is_hypo"].rolling(window=24, min_periods=1).sum()
    df["kg_sulfonylurea_hypo_risk"] = (df["glynase_4h"] > 0).astype(float) * np.maximum(0.0, 120.0 - g) / 50.0
    feature_cols.extend([
        "kg_high_carb_3h", "kg_low_fiber_risk_3h", "kg_hyper_episodes_3h",
        "kg_hypo_episodes_6h", "kg_sulfonylurea_hypo_risk",
    ])

    df["target_15m"] = g.shift(-1)
    df["target_30m"] = g.shift(-2)
    df["target_60m"] = g.shift(-4)

    return df, feature_cols


def _make_ridge(alpha: float = 12.0) -> Pipeline:
    return Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=alpha))])


def _get_regime(row: pd.Series) -> str:
    if row["kg_high_carb_3h"] > 0:
        return "HighCarb_Postprandial"
    if row["kg_low_fiber_risk_3h"] > 0:
        return "LowFiber_Postprandial"
    if row["carbs_3h"] > 0:
        return "Normal_Postprandial"
    if row["kg_hypo_episodes_6h"] > 0:
        return "PostHypo_Rebound"
    if row["glynase_4h"] > 0 or row["rapid_insulin_3h"] > 0:
        return "Insulinotropic_Active"
    if (row["metformin_4h"] + row["vilda_4h"] + row["steroid_12h"]) > 0:
        return "OtherMed_Active"
    return "Fasting_Latent"


def _diagnose_residual(df: pd.DataFrame, idx: int, pred: float, actual: float, err: float) -> dict[str, Any]:
    row = df.iloc[idx]
    has_ctx = False
    factor = "Within_Tolerance"
    explanation = ""

    if err > RESIDUAL_TRIGGER_MG_DL:
        if row["kg_high_carb_3h"] > 0:
            factor = "Postprandial_HighCarb_Underestimation"
            explanation = "Under-weighted post-meal glucose surge after SWRL-flagged High_Carb_Meal (>75g)."
            has_ctx = True
        elif row["kg_low_fiber_risk_3h"] > 0:
            factor = "LowFiber_RapidAbsorption_Spike"
            explanation = "Rapid glycemic spike after Low_Fiber_Risk_Meal (<8g fiber)."
            has_ctx = True
        elif row["steroid_12h"] > 0 and row["carbs_3h"] > 0:
            factor = "Steroid_HighGI_Spike"
            explanation = "Corticosteroid-amplified postprandial insulin resistance surge."
            has_ctx = True
        elif row["carbs_3h"] > 0:
            factor = "Postprandial_Delayed_Absorption"
            explanation = "Delayed carbohydrate/macronutrient absorption beyond nominal window."
            has_ctx = True
        elif row["kg_hypo_episodes_6h"] > 0:
            factor = "Hypoglycemia_Rebound_Overshoot"
            explanation = "Counter-regulatory upward rebound following Hypoglycemic_Episode."
            has_ctx = True
        else:
            factor = "Unexplained_Latent_Factor_Spike"
            explanation = "No logged meal/rebound in PHKG -> likely circadian dawn/cortisol/stress or unlogged snack."
    elif err < -RESIDUAL_TRIGGER_MG_DL:
        if row["glynase_4h"] > 0 or row["rapid_insulin_3h"] > 0:
            factor = "Sulfonylurea_Or_Bolus_Potency_Overestimation"
            explanation = "Stronger-than-expected glucose lowering from active Sulfonylurea or Rapid Insulin."
            has_ctx = True
        elif row["steps_2h"] > 400:
            factor = "Activity_Glucose_Uptake_Drop"
            explanation = "Enhanced skeletal-muscle glucose clearance following elevated physical activity."
            has_ctx = True
        elif (row["metformin_4h"] + row["vilda_4h"]) > 0:
            factor = "Medication_Potency_Overestimation"
            explanation = "Stronger-than-expected oral medication glucose lowering."
            has_ctx = True
        else:
            factor = "Unexplained_Latent_Factor_Drop"
            explanation = "No active drug/activity context -> likely elevated endogenous insulin sensitivity."

    return {
        "timestamp": row["Parsed_Time"].strftime("%Y-%m-%d %H:%M"),
        "predicted_mg_dl": round(float(pred), 1),
        "actual_mg_dl": round(float(actual), 1),
        "residual_mg_dl": round(float(err), 1),
        "kg_regime": _get_regime(row),
        "has_logged_causal_context": has_ctx,
        "primary_factor": factor,
        "explanation": explanation,
    }


def _evaluate_horizon(
    df: pd.DataFrame,
    feature_cols: list[str],
    horizon_steps: int,
    target_col: str,
) -> dict[str, Any]:
    valid_mask = df[feature_cols + [target_col]].notna().all(axis=1)
    valid_idx = df.index[valid_mask].to_numpy()
    if len(valid_idx) < 40:
        # Handle very small uploaded CSVs gracefully
        split = max(12, int(len(valid_idx) * 0.5))
        warm_idx = valid_idx[:split]
        eval_idx = valid_idx[split:]
    else:
        warm_rows = min(288, max(36, int(len(df) * 0.22)))
        warm_idx = valid_idx[valid_idx <= (warm_rows - horizon_steps)]
        eval_idx = valid_idx[valid_idx >= warm_rows]

    X_all = df[feature_cols].to_numpy(dtype=float)
    y_all = df[target_col].to_numpy(dtype=float)
    regimes = [_get_regime(df.iloc[i]) for i in range(len(df))]

    static_m = _make_ridge()
    static_m.fit(X_all[warm_idx], y_all[warm_idx])
    static_preds = static_m.predict(X_all[eval_idx])

    std_m = _make_ridge()
    std_m.fit(X_all[warm_idx], y_all[warm_idx])
    std_preds = np.zeros(len(eval_idx), dtype=float)

    kg_m = _make_ridge()
    weights = np.ones(len(df), dtype=float)
    kg_m.fit(X_all[warm_idx], y_all[warm_idx], ridge__sample_weight=weights[warm_idx])
    kg_preds = np.zeros(len(eval_idx), dtype=float)
    kg_bias_applied = np.zeros(len(eval_idx), dtype=float)

    regime_bias: dict[str, float] = defaultdict(float)
    regime_counts: dict[str, int] = defaultdict(int)
    pending: list[tuple[int, float, str]] = []
    cal_events: list[dict[str, Any]] = []
    recal_count = 0

    for pos, idx in enumerate(eval_idx):
        still_pending = []
        for orig_i, raw_p, reg_i in pending:
            if orig_i + horizon_steps <= idx:
                actual_arr = float(y_all[orig_i])
                raw_err = actual_arr - raw_p
                regime_counts[reg_i] += 1
                regime_bias[reg_i] = 0.80 * regime_bias[reg_i] + 0.20 * raw_err

                dpos = int(np.searchsorted(eval_idx, orig_i))
                deliv_p = float(kg_preds[dpos])
                deliv_err = actual_arr - deliv_p
                if abs(deliv_err) >= RESIDUAL_TRIGGER_MG_DL:
                    diag = _diagnose_residual(df, orig_i, deliv_p, actual_arr, deliv_err)
                    weights[orig_i] = 1.30 if diag["has_logged_causal_context"] else 0.55
                    diag["sample_weight_assigned"] = weights[orig_i]
                    cal_events.append(diag)
            else:
                still_pending.append((orig_i, raw_p, reg_i))
        pending = still_pending

        std_preds[pos] = float(std_m.predict(X_all[idx : idx + 1])[0])
        raw_pred = float(kg_m.predict(X_all[idx : idx + 1])[0])
        curr_reg = regimes[idx]
        b_corr = float(np.clip(0.18 * regime_bias[curr_reg], -8.0, 8.0)) if regime_counts[curr_reg] >= 3 else 0.0
        kg_bias_applied[pos] = b_corr
        kg_preds[pos] = raw_pred + b_corr
        pending.append((int(idx), raw_pred, curr_reg))

        if (pos + 1) % 4 == 0:
            obs_train = valid_idx[valid_idx <= (idx + 1 - horizon_steps)]
            if len(obs_train) > len(warm_idx):
                std_m.fit(X_all[obs_train], y_all[obs_train])
                kg_m.fit(X_all[obs_train], y_all[obs_train], ridge__sample_weight=weights[obs_train])
                recal_count += 1

    y_eval = y_all[eval_idx]

    def _m(yt: np.ndarray, yp: np.ndarray) -> dict[str, float]:
        return {
            "rmse_mg_dl": round(float(root_mean_squared_error(yt, yp)), 2),
            "mae_mg_dl": round(float(mean_absolute_error(yt, yp)), 2),
            "r2": round(float(r2_score(yt, yp)), 4) if len(yt) > 1 else 0.0,
        }

    s_met = _m(y_eval, static_preds)
    u_met = _m(y_eval, std_preds)
    t_met = _m(y_eval, kg_preds)
    red_pct = round(((s_met["rmse_mg_dl"] - t_met["rmse_mg_dl"]) / max(0.01, s_met["rmse_mg_dl"])) * 100.0, 2)

    eval_df = pd.DataFrame(
        {
            "day": df.loc[eval_idx, "day_num"].values,
            "time": df.loc[eval_idx, "Parsed_Time"].values,
            "target_time": (df.loc[eval_idx, "Parsed_Time"] + pd.Timedelta(minutes=15 * horizon_steps)).values,
            "kg_regime": [regimes[i] for i in eval_idx],
            "start_glucose": df.loc[eval_idx, "g_lag0"].values,
            "actual": y_eval,
            "static_pred": static_preds,
            "twin_pred": kg_preds,
            "bias": kg_bias_applied,
        }
    )

    daily = []
    for d in sorted(eval_df["day"].unique()):
        sub = eval_df[eval_df["day"] == d]
        sr = float(root_mean_squared_error(sub["actual"], sub["static_pred"]))
        tr = float(root_mean_squared_error(sub["actual"], sub["twin_pred"]))
        daily.append(
            {
                "day": int(d),
                "n_samples": int(len(sub)),
                "static_rmse": round(sr, 2),
                "twin_rmse": round(tr, 2),
                "rmse_improvement": round(sr - tr, 2),
            }
        )

    # Sample 48h forecast overlay (last 192 points of eval_df)
    recent = eval_df.tail(192)
    forecast_series = [
        {
            "time": pd.Timestamp(r["target_time"]).strftime("%m-%d %H:%M"),
            "actual": round(float(r["actual"]), 1),
            "twin_pred": round(float(r["twin_pred"]), 1),
            "static_pred": round(float(r["static_pred"]), 1),
        }
        for _, r in recent.iterrows()
    ]

    # Sample hourly residual telemetry (last 8 hourly points)
    hourly_sample = [
        {
            "timestamp": pd.Timestamp(r["time"]).strftime("%Y-%m-%d %H:%M"),
            "kg_regime": str(r["kg_regime"]),
            "start_glucose": round(float(r["start_glucose"]), 1),
            "predicted": round(float(r["twin_pred"]), 1),
            "actual": round(float(r["actual"]), 1),
            "residual": round(float(r["actual"] - r["twin_pred"]), 1),
            "kg_bias": round(float(r["bias"]), 2),
        }
        for _, r in eval_df.iloc[::4].tail(8).iterrows()
    ]

    factor_counts = dict(Counter(ev["primary_factor"] for ev in cal_events).most_common())
    # Diverse representative diagnoses (up to 6)
    rep_diags: list[dict[str, Any]] = []
    seen_f: set[str] = set()
    for ev in cal_events:
        if ev["primary_factor"] not in seen_f:
            seen_f.add(ev["primary_factor"])
            rep_diags.append(ev)
        if len(rep_diags) >= 6:
            break

    return {
        "horizon_minutes": horizon_steps * 15,
        "warm_start_samples": int(len(warm_idx)),
        "eval_samples": int(len(eval_idx)),
        "recalibration_iterations": recal_count,
        "static_model": s_met,
        "unweighted_online_twin": u_met,
        "self_calibrating_twin": t_met,
        "rmse_reduction_pct": red_pct,
        "daily_calibration": daily,
        "recent_forecast_overlay": forecast_series,
        "hourly_telemetry": hourly_sample,
        "kg_calibration_events_count": len(cal_events),
        "kg_primary_factor_counts": factor_counts,
        "representative_kg_diagnoses": rep_diags,
        "trained_model": kg_m,
    }


def enrich_forecast_uncertainty_and_alerts(
    layer4b: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """
    Attach calibrated ±RMSE confidence bands and linear time-to-threshold alerts
    to live_next_60m_forecast so Prediction shows both uncertainty and proactive warnings.
    """
    rmse_30 = float(
        layer4b.get("horizon_30min", {}).get("self_calibrating_twin", {}).get("rmse_mg_dl", 12.0)
    )
    rmse_60 = float(
        layer4b.get("horizon_60min", {}).get("self_calibrating_twin", {}).get("rmse_mg_dl", 16.0)
    )
    t_min = float(profile.get("Target_Glucose_Min", 70.0))
    t_max = float(profile.get("Target_Glucose_Max", 180.0))

    raw_fc = layer4b.get("live_next_60m_forecast", [])
    enriched_fc: list[dict[str, Any]] = []
    half_by_min = {
        0: 0.0,
        15: round(rmse_30 * 0.65, 1),
        30: round(rmse_30, 1),
        45: round((rmse_30 + rmse_60) / 2.0, 1),
        60: round(rmse_60, 1),
    }

    for pt in raw_fc:
        mins = int(pt.get("minutes", 0))
        g_val = float(pt.get("glucose", 110.0))
        ci_half = half_by_min.get(mins, round(rmse_60 * (mins / 60.0), 1))
        ci_low = round(max(42.0, g_val - ci_half), 1)
        ci_high = round(min(380.0, g_val + ci_half), 1)
        enriched_fc.append(
            {
                "minutes": mins,
                "glucose": round(g_val, 1),
                "ci_half": ci_half,
                "ci_low": ci_low,
                "ci_high": ci_high,
                "ci_range": [ci_low, ci_high],
            }
        )

    # Interpolate exact time-to-threshold (Hyper > t_max or Hypo < t_min)
    alert = {
        "status": "in_target",
        "severity": "safe",
        "minutes_to_threshold": None,
        "threshold_mg_dl": None,
        "headline": f"Projected to stay within target ({int(t_min)}–{int(t_max)} mg/dL) for next 60 min",
        "detail": (
            f"60m forecast {enriched_fc[-1]['glucose']} mg/dL "
            f"(±RMSE band {enriched_fc[-1]['ci_low']}–{enriched_fc[-1]['ci_high']} mg/dL)."
            if enriched_fc
            else "No live forecast available."
        ),
    }

    if len(enriched_fc) >= 2:
        g0 = enriched_fc[0]["glucose"]
        if g0 < t_min:
            alert = {
                "status": "hypo_active",
                "severity": "critical",
                "minutes_to_threshold": 0,
                "threshold_mg_dl": t_min,
                "headline": f"Currently below target ({g0:.0f} < {int(t_min)} mg/dL) — treat hypoglycemia now",
                "detail": f"60m forecast {enriched_fc[-1]['glucose']} mg/dL (band {enriched_fc[-1]['ci_low']}–{enriched_fc[-1]['ci_high']} mg/dL).",
            }
        elif g0 > t_max:
            alert = {
                "status": "hyper_active",
                "severity": "warning",
                "minutes_to_threshold": 0,
                "threshold_mg_dl": t_max,
                "headline": f"Currently above target ({g0:.0f} > {int(t_max)} mg/dL)",
                "detail": f"60m forecast {enriched_fc[-1]['glucose']} mg/dL (band {enriched_fc[-1]['ci_low']}–{enriched_fc[-1]['ci_high']} mg/dL).",
            }
        else:
            # Scan segments for first threshold crossing
            crossed = False
            for i in range(len(enriched_fc) - 1):
                p1, p2 = enriched_fc[i], enriched_fc[i + 1]
                g1, g2 = p1["glucose"], p2["glucose"]
                m1, m2 = p1["minutes"], p2["minutes"]
                if g2 < t_min and g1 >= t_min and (g1 - g2) > 0:
                    frac = (g1 - t_min) / (g1 - g2)
                    t_cross = max(5, int(round(m1 + frac * (m2 - m1))))
                    alert = {
                        "status": "hypo_imminent",
                        "severity": "critical",
                        "minutes_to_threshold": t_cross,
                        "threshold_mg_dl": t_min,
                        "headline": f"Predicted to drop below {int(t_min)} mg/dL in ~{t_cross} min",
                        "detail": f"60m forecast {enriched_fc[-1]['glucose']} mg/dL (lower band {enriched_fc[-1]['ci_low']} mg/dL) — prepare 15g fast carbs.",
                    }
                    crossed = True
                    break
                if g2 > t_max and g1 <= t_max and (g2 - g1) > 0:
                    frac = (t_max - g1) / (g2 - g1)
                    t_cross = max(5, int(round(m1 + frac * (m2 - m1))))
                    alert = {
                        "status": "hyper_imminent",
                        "severity": "warning",
                        "minutes_to_threshold": t_cross,
                        "threshold_mg_dl": t_max,
                        "headline": f"Predicted to cross {int(t_max)} mg/dL in ~{t_cross} min",
                        "detail": f"60m forecast {enriched_fc[-1]['glucose']} mg/dL (upper band {enriched_fc[-1]['ci_high']} mg/dL) — consider a 15-min walk.",
                    }
                    crossed = True
                    break

            # If central curve stays inside target, check ±RMSE confidence envelope
            if not crossed:
                min_ci = min(pt["ci_low"] for pt in enriched_fc[1:])
                max_ci = max(pt["ci_high"] for pt in enriched_fc[1:])
                if min_ci < t_min:
                    first_pt = next(pt for pt in enriched_fc[1:] if pt["ci_low"] < t_min)
                    alert = {
                        "status": "watch_low",
                        "severity": "warning",
                        "minutes_to_threshold": first_pt["minutes"],
                        "threshold_mg_dl": t_min,
                        "headline": f"Low-range watch: lower ±RMSE band touches {min_ci:.0f} mg/dL by +{first_pt['minutes']}m",
                        "detail": f"Central 60m forecast is {enriched_fc[-1]['glucose']} mg/dL, within target, with ±{rmse_60:.1f} mg/dL uncertainty.",
                    }
                elif max_ci > t_max:
                    first_pt = next(pt for pt in enriched_fc[1:] if pt["ci_high"] > t_max)
                    alert = {
                        "status": "watch_high",
                        "severity": "warning",
                        "minutes_to_threshold": first_pt["minutes"],
                        "threshold_mg_dl": t_max,
                        "headline": f"Upper-range watch: upper ±RMSE band reaches {max_ci:.0f} mg/dL by +{first_pt['minutes']}m",
                        "detail": f"Central 60m forecast is {enriched_fc[-1]['glucose']} mg/dL, within target, with ±{rmse_60:.1f} mg/dL uncertainty.",
                    }

    layer4b["live_next_60m_forecast"] = enriched_fc
    layer4b["threshold_alert"] = alert
    layer4b["uncertainty_rmse_30m"] = round(rmse_30, 2)
    layer4b["uncertainty_rmse_60m"] = round(rmse_60, 2)
    return layer4b


def run_layer4b_digital_twin(
    patient_id: str,
    profile: dict[str, Any],
    df: pd.DataFrame,
    audit: dict[str, Any],
    layer4a: dict[str, Any],
    model_path: Path,
) -> dict[str, Any]:
    df_feat, feature_cols = engineer_twin_features(df)
    res_30 = _evaluate_horizon(df_feat, feature_cols, horizon_steps=2, target_col="target_30m")
    res_60 = _evaluate_horizon(df_feat, feature_cols, horizon_steps=4, target_col="target_60m")

    # Fit 15-min autoregressive step model on full timeline for instant What-If rollouts
    valid_15 = df_feat[feature_cols + ["target_15m"]].notna().all(axis=1)
    step_model = _make_ridge(alpha=12.0)
    step_model.fit(
        df_feat.loc[valid_15, feature_cols].to_numpy(dtype=float),
        df_feat.loc[valid_15, "target_15m"].to_numpy(dtype=float),
    )

    # Live forward forecast from latest CGM reading (15m, 30m, 45m, 60m)
    last_idx = len(df_feat) - 1
    last_row = df_feat.iloc[last_idx]
    g_now = float(last_row["Historic Glucose (mg/dL)"])
    live_forecast = [{"minutes": 0, "glucose": round(g_now, 1)}]
    g_hist = [
        float(df_feat.iloc[max(0, last_idx - k)]["Historic Glucose (mg/dL)"]) for k in [4, 3, 2, 1, 0]
    ]
    for step in range(1, 5):
        rv = last_row[feature_cols].copy()
        rv["g_lag0"] = g_hist[-1]
        rv["g_lag1"] = g_hist[-2]
        rv["g_lag2"] = g_hist[-3]
        rv["g_lag3"] = g_hist[-4]
        rv["g_lag4"] = g_hist[-5]
        rv["g_delta_15m"] = g_hist[-1] - g_hist[-2]
        rv["g_delta_30m"] = g_hist[-1] - g_hist[-3]
        pred_next = float(np.clip(step_model.predict(rv.to_numpy(dtype=float).reshape(1, -1))[0], 48.0, 360.0))
        g_hist.append(pred_next)
        live_forecast.append({"minutes": step * 15, "glucose": round(pred_next, 1)})

    # Persist lightweight model bundle for fast interactive What-If simulations
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "step_model": step_model,
            "feature_cols": feature_cols,
            "patient_id": patient_id,
        },
        model_path,
    )

    result = {
        "model_architecture": "Closed-Loop Neuro-Symbolic KG-Calibrated Ridge Digital Twin",
        "feature_count": len(feature_cols),
        "horizon_30min": {k: v for k, v in res_30.items() if k != "trained_model"},
        "horizon_60min": {k: v for k, v in res_60.items() if k != "trained_model"},
        "live_next_60m_forecast": live_forecast,
        "trend_mg_dl_per_15m": round(float(last_row["g_delta_15m"]) if pd.notna(last_row["g_delta_15m"]) else 0.0, 1),
    }
    return enrich_forecast_uncertainty_and_alerts(result, profile)


# =============================================================================
# 6. VIRTUAL PATIENT ORGAN-SYSTEM PHYSIOLOGICAL MODEL STATE
# =============================================================================
def build_virtual_patient_state(
    patient_id: str,
    profile: dict[str, Any],
    audit: dict[str, Any],
    layer4a: dict[str, Any],
    layer4b: dict[str, Any],
) -> dict[str, Any]:
    """
    Computes the real-time anatomical organ-system telemetry driving the
    interactive Virtual Patient Digital Twin model in the frontend.
    """
    gm = audit["glucose_metrics"]
    t_min = float(profile["Target_Glucose_Min"])
    t_max = float(profile["Target_Glucose_Max"])
    latest_g = gm["latest_glucose"]
    egfr = float(profile["eGFR_mL_min"])
    alt = float(profile["ALT_U_L"])
    sbp = float(profile["Systolic_BP_mmHg"])
    dbp = float(profile["Diastolic_BP_mmHg"])
    inferred_temp, inferred_spo2 = _infer_baseline_vitals(profile)
    body_temp_c = _safe_float(profile.get("Body_Temperature_C"), inferred_temp)
    if body_temp_c <= 0:
        body_temp_c = inferred_temp
    body_temp_f = round(body_temp_c * 9.0 / 5.0 + 32.0, 1)
    spo2_pct = _safe_float(profile.get("SpO2_pct"), inferred_spo2)
    if spo2_pct <= 0:
        spo2_pct = inferred_spo2
    hba1c = float(profile["Baseline_HbA1c_pct"])
    bmi = float(profile["BMI_kg_m2"])
    sleep_h = float(profile["Sleep_Avg_Hours"])
    avg_steps = float(audit["activity"]["avg_daily_steps"])

    inferred_cls = set(layer4a["inferred_patient_classes"])
    forb_drugs = set(layer4a["forbidden_drugs"])
    caut_drugs = set(layer4a["caution_drugs"])
    cond_keys = {c["key"] for c in layer4a["conditions"]}
    allergy_keys = {a["key"] for a in layer4a["allergies"]}

    # Glycemic status
    if latest_g < 70:
        glyc_state = "hypo"
    elif latest_g > t_max:
        glyc_state = "hyper"
    else:
        glyc_state = "target"

    # Organ 1: Brain / CNS & Circadian
    brain_status = "healthy"
    brain_notes = []
    if "Masked_Hypoglycemia_Risk_Patient" in inferred_cls:
        brain_status = "critical"
        brain_notes.append("Propranolol masks adrenergic hypoglycemia warning signs")
    if "Dawn_Phenomenon_Risk_Patient" in inferred_cls or "Obstructive_Sleep_Apnea" in cond_keys:
        brain_status = "warning" if brain_status == "healthy" else brain_status
        brain_notes.append(f"OSA / {sleep_h:.1f}h sleep drives +{gm['dawn_rise_mg_dl']:.0f} mg/dL dawn surge")
    if "Diabetic_Neuropathy" in cond_keys:
        brain_status = "warning" if brain_status == "healthy" else brain_status
        brain_notes.append("Diabetic Neuropathy monitored")
    if not brain_notes:
        brain_notes.append(f"Circadian sleep {sleep_h:.1f}h/night; intact hypoglycemia awareness")

    # Organ 2: Heart & Vasculature
    heart_status = "healthy"
    heart_notes = []
    if "Heart_Failure_NYHA_III" in cond_keys:
        heart_status = "critical"
        heart_notes.append("Heart Failure NYHA III — TZDs (Pioglitazone) blocked")
    elif "Coronary_Artery_Disease" in cond_keys or sbp >= 140:
        heart_status = "warning"
        heart_notes.append(f"BP {sbp:.0f}/{dbp:.0f} mmHg; elevated cardiovascular risk tier")
    else:
        heart_notes.append(f"BP {sbp:.0f}/{dbp:.0f} mmHg | LDL {profile['LDL_Cholesterol_mg_dL']:.0f} mg/dL")
    if "Drug_Induced_Hyperglycemia_Risk_Patient" in inferred_cls:
        heart_notes.append("Hydrochlorothiazide mild hyperglycemic effect active")

    # Organ 3: Pancreas & Endocrine
    sens = str(profile.get("Insulin_Sensitivity_Profile", "Moderate"))
    panc_status = "healthy"
    panc_notes = []
    if "Glynase_5mg" in forb_drugs:
        panc_status = "critical"
        panc_notes.append("Sulfa Allergy blocks Sulfonylurea secretagogues")
    elif sens == "Very_Low" or hba1c >= 8.0 or "High_Hypoglycemia_Risk_Patient" in inferred_cls:
        panc_status = "warning"
    panc_notes.append(f"Insulin Sensitivity: {sens.replace('_', ' ')} | HbA1c {hba1c:.1f}% | GMI {gm['gmi_pct']:.1f}%")
    if gm["tir_pct"] >= 85:
        panc_notes.append(f"Strong glycemic stability ({gm['tir_pct']:.1f}% TIR)")

    # Organ 4: Liver (Hepatic)
    liver_status = "healthy"
    liver_notes = []
    if "Vildagliptin_50mg" in forb_drugs or alt > 80:
        liver_status = "critical"
        liver_notes.append(f"ALT {alt:.0f} U/L (>80) + NAFLD — Vildagliptin contraindicated")
    elif "Nocturnal_Hypoglycemia_Risk_Patient" in inferred_cls:
        liver_status = "critical"
        liver_notes.append("Alcohol suppresses overnight hepatic gluconeogenesis -> nocturnal hypo risk")
    elif alt > 45:
        liver_status = "warning"
        liver_notes.append(f"Mildly elevated ALT ({alt:.0f} U/L); monitor hepatic clearance")
    else:
        liver_notes.append(f"ALT {alt:.0f} U/L — normal hepatic drug clearance")

    # Organ 5: Kidneys (Renal)
    kidney_status = "healthy"
    kidney_notes = []
    if "Metformin_500mg" in forb_drugs or egfr < 30:
        kidney_status = "critical"
        kidney_notes.append(f"eGFR {egfr:.0f} mL/min (CKD 4) — Metformin HARD BLOCKED")
    elif "Metformin_500mg" in caut_drugs or egfr < 45:
        kidney_status = "warning"
        kidney_notes.append(f"eGFR {egfr:.0f} mL/min (CKD 3b) — Metformin renal dose cap")
    elif egfr < 60:
        kidney_status = "warning"
        kidney_notes.append(f"eGFR {egfr:.0f} mL/min — mild renal reduction")
    else:
        kidney_notes.append(f"eGFR {egfr:.0f} mL/min | Cr {profile['Serum_Creatinine_mg_dL']:.2f} mg/dL — normal filtration")

    # Organ 6: GI & Metabolic Absorption
    gi_status = "healthy"
    gi_notes = []
    forb_meal_cnt = layer4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["count"]
    if "Steroid_HighGI_Spike_Risk_Patient" in inferred_cls:
        gi_status = "warning"
        gi_notes.append("Prednisone + High-GI meals causing steep post-meal spikes")
    if forb_meal_cnt > 0:
        gi_status = "warning" if gi_status == "healthy" else gi_status
        gi_notes.append(f"{forb_meal_cnt} High-Carb meals (>75g) flagged by SWRL Rule 3A")
    if allergy_keys:
        gi_notes.append("Dietary shields: " + ", ".join(k.replace("_", " ") for k in sorted(allergy_keys)))
    if not gi_notes:
        gi_notes.append(f"Avg meal {audit['meals']['avg_carbs_g']}g carbs / {audit['meals']['avg_fiber_g']}g fiber — well balanced")

    # Organ 7: Skeletal Muscle & Activity
    muscle_status = "healthy" if avg_steps >= 4500 else "warning"
    muscle_notes = [
        f"Avg {int(avg_steps):,} steps/day ({profile['Physical_Activity_Level']} activity)",
        "Post-meal walking boosts non-insulin GLUT4 glucose uptake",
    ]

    # Core Vitals: Body Temperature (LOINC 8310-5) & Oxygen Saturation SpO2 (LOINC 59408-5)
    if body_temp_c >= 38.0:
        temp_status, temp_label = "critical", "Fever"
    elif body_temp_c < 35.5:
        temp_status, temp_label = "critical", "Hypothermia"
    elif body_temp_c >= 37.3:
        temp_status, temp_label = "warning", "Low-Grade"
    elif body_temp_c < 36.1:
        temp_status, temp_label = "warning", "Cool"
    else:
        temp_status, temp_label = "healthy", "Afebrile"

    if spo2_pct < 92.0:
        spo2_status, spo2_label = "critical", "Hypoxemia"
    elif spo2_pct < 95.0:
        spo2_status, spo2_label = "warning", "Borderline"
    else:
        spo2_status, spo2_label = "healthy", "Normal"

    # Organ 8: Lungs & Cardiopulmonary Oxygenation (SpO2 + Thermoregulation)
    lungs_status = spo2_status
    if temp_status == "critical":
        lungs_status = "critical"
    elif (temp_status == "warning" or "Asthma" in cond_keys) and lungs_status == "healthy":
        lungs_status = "warning" if (temp_status == "warning" or spo2_pct < 96.0) else "healthy"

    lungs_notes = [
        f"Oxygen Saturation (SpO₂): {spo2_pct:.1f}% ({spo2_label} · LOINC 59408-5)",
        f"Core Body Temperature: {body_temp_c:.1f}°C / {body_temp_f:.1f}°F ({temp_label} · LOINC 8310-5)",
    ]
    if "Asthma" in cond_keys:
        lungs_notes.append("Asthma documented — monitor airway oxygenation and steroid-related glycemic load")
    if "Obstructive_Sleep_Apnea" in cond_keys:
        lungs_notes.append("OSA predisposes to nocturnal SpO₂ dips and morning cortisol surges")
    if "Heart_Failure_NYHA_III" in cond_keys:
        lungs_notes.append("NYHA III heart failure — watch SpO₂ for pulmonary congestion")
    if "Hypothyroidism" in cond_keys and body_temp_c <= 36.4:
        lungs_notes.append("Lower basal thermogenesis consistent with hypothyroidism")

    # Composite Twin Health Score (0-100)
    score = 100.0
    score -= max(0.0, 85.0 - gm["tir_pct"]) * 0.65
    score -= min(20.0, gm["hypo_pct"] * 3.0)
    for st in [brain_status, heart_status, panc_status, liver_status, kidney_status, gi_status]:
        if st == "critical":
            score -= 10.0
        elif st == "warning":
            score -= 4.0
    if spo2_status == "critical" or temp_status == "critical":
        score -= 8.0
    health_score = int(round(max(28.0, min(99.0, score))))

    return {
        "patient_id": patient_id,
        "health_score": health_score,
        "phenotype": {
            "sex": profile["Sex"],
            "age": int(profile["Age_Years"]),
            "bmi": bmi,
            "body_type": "obese" if bmi >= 30 else "overweight" if bmi >= 25 else "lean",
            "insulin_sensitivity": sens,
        },
        "vitals": {
            "body_temp_c": round(body_temp_c, 1),
            "body_temp_f": body_temp_f,
            "body_temp_status": temp_status,
            "body_temp_label": temp_label,
            "body_temp_loinc": "8310-5",
            "spo2_pct": round(spo2_pct, 1),
            "spo2_status": spo2_status,
            "spo2_label": spo2_label,
            "spo2_loinc": "59408-5",
            "bp_systolic": int(round(sbp)),
            "bp_diastolic": int(round(dbp)),
        },
        "glycemic_pulse": {
            "current_glucose": latest_g,
            "predicted_60m": layer4b["live_next_60m_forecast"][-1]["glucose"],
            "trend_15m": layer4b["trend_mg_dl_per_15m"],
            "state": glyc_state,
            "target_min": t_min,
            "target_max": t_max,
            "tir_pct": gm["tir_pct"],
            "gmi_pct": gm["gmi_pct"],
        },
        "organs": {
            "brain": {
                "name": "Brain & Circadian CNS",
                "status": brain_status,
                "metric_label": "Sleep / Dawn Rise",
                "metric_value": f"{sleep_h:.1f}h / {gm['dawn_rise_mg_dl']:+.0f} mg/dL",
                "notes": brain_notes,
            },
            "heart": {
                "name": "Heart & Vasculature",
                "status": heart_status,
                "metric_label": "Blood Pressure",
                "metric_value": f"{sbp:.0f}/{dbp:.0f} mmHg",
                "notes": heart_notes,
            },
            "lungs": {
                "name": "Lungs & Oxygenation (SpO₂)",
                "status": lungs_status,
                "metric_label": "SpO₂ / Body Temp",
                "metric_value": f"{spo2_pct:.1f}% · {body_temp_c:.1f}°C",
                "notes": lungs_notes,
            },
            "pancreas": {
                "name": "Pancreas & Endocrine",
                "status": panc_status,
                "metric_label": "HbA1c / Sensitivity",
                "metric_value": f"{hba1c:.1f}% · {sens.replace('_', ' ')}",
                "notes": panc_notes,
            },
            "liver": {
                "name": "Liver (Hepatic Clearance)",
                "status": liver_status,
                "metric_label": "ALT Enzyme",
                "metric_value": f"{alt:.0f} U/L",
                "notes": liver_notes,
            },
            "kidneys": {
                "name": "Kidneys (Renal Filtration)",
                "status": kidney_status,
                "metric_label": "eGFR",
                "metric_value": f"{egfr:.0f} mL/min",
                "notes": kidney_notes,
            },
            "gi": {
                "name": "GI Tract & Absorption",
                "status": gi_status,
                "metric_label": "Avg Meal Carbs",
                "metric_value": f"{audit['meals']['avg_carbs_g']:.0f}g C / {audit['meals']['avg_fiber_g']:.0f}g F",
                "notes": gi_notes,
            },
            "muscle": {
                "name": "Skeletal Muscle & Activity",
                "status": muscle_status,
                "metric_label": "Daily Steps",
                "metric_value": f"{int(avg_steps):,} / day",
                "notes": muscle_notes,
            },
        },
    }


# =============================================================================
# 7. LIVE INTERACTIVE WHAT-IF SIMULATOR & COMORBIDITY SANDBOX
# =============================================================================
def simulate_patient_what_if(
    profile: dict[str, Any],
    df: pd.DataFrame,
    layer4a: dict[str, Any],
    model_bundle: dict[str, Any],
    meal_id: str | None,
    meal_timestamp: str | None,
    new_carbs: float,
    new_fiber: float,
    new_gi: str,
    post_meal_walk_steps: int,
    proposed_food_tags: list[str],
    proposed_drug: str | None,
    horizon_minutes: int = 180,
    insulin_dose_delta_u: float = 0.0,
    proposed_drug_dose_mg: float | None = None,
) -> dict[str, Any]:
    """
    Pellet SWRL-vetted counterfactual simulation for ANY patient:
      - Checks SWRL Rules 3A (High Carb), 3B (Low Fiber), 3C (Steroid + High GI),
        Food Allergies/Restrictions (Lactose, Nuts, Potassium, Sodium), and
        Optional Proposed Drug Safety (Renal/Hepatic/Heart Failure/Sulfa Allergy).
      - Runs 3-hour autoregressive Digital Twin rollout incorporating meal macros,
        GI index, AND post-meal walking steps.
    """
    violations: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    if new_carbs > 75.0:
        violations.append(
            {
                "rule": "SWRL Rule 3A (High_Carb_Meal)",
                "message": f"Proposed carbs ({new_carbs:.1f}g) exceed the 75.0g safety ceiling (hasForbiddenFood).",
            }
        )
    if new_carbs > 50.0 and new_fiber < 8.0:
        violations.append(
            {
                "rule": "SWRL Rule 3B (Low_Fiber_Risk_Meal)",
                "message": f"Carbs ({new_carbs:.1f}g > 50g) paired with low fiber ({new_fiber:.1f}g < 8g) risks rapid glycemic surge.",
            }
        )

    active_drug_keys = {d["key"] for d in layer4a["active_drugs"]}
    if "Prednisone" in active_drug_keys and new_gi == "High_GI":
        violations.append(
            {
                "rule": "SWRL Rule 3C (Steroid + High-GI Guardrail)",
                "message": "Active Prednisone (RxNorm:8640) combined with a High-GI meal triggers severe cross-disease postprandial hyperglycemia.",
            }
        )

    # Check food allergies/restrictions
    patient_allergies = {a["key"].lower() for a in layer4a["allergies"]}
    for tag in proposed_food_tags:
        tl = tag.lower()
        if "dairy" in tl or "lactose" in tl:
            if any("lactose" in a for a in patient_allergies):
                violations.append(
                    {
                        "rule": "SWRL Rule 9B (Lactose Intolerance Filter)",
                        "message": "Patient has documented Lactose_Intolerant (SNOMED:267425008) — dairy meal blocked.",
                    }
                )
        if "nut" in tl:
            if any("nut" in a for a in patient_allergies):
                violations.append(
                    {
                        "rule": "SWRL Rule 9B (Nut Allergy Filter)",
                        "message": "Patient has documented Nut_Allergy (SNOMED:91934008) — nut-containing meal blocked.",
                    }
                )
        if "potassium" in tl and any("potassium" in a for a in patient_allergies):
            violations.append(
                {
                    "rule": "SWRL Rule 9B (Renal Low-Potassium Filter)",
                    "message": "High-potassium meal blocked due to CKD Low_Potassium restriction.",
                }
            )
        if "sodium" in tl and any("sodium" in a for a in patient_allergies):
            violations.append(
                {
                    "rule": "SWRL Rule 9B (Cardiac Low-Sodium Filter)",
                    "message": "High-sodium meal blocked due to Heart Failure Low_Sodium restriction.",
                }
            )

    # Optional candidate drug check (+ renal/hepatic dose cap validation)
    proposed_drug_key = None
    proposed_drug_blocked = False
    if proposed_drug:
        dk = match_drug_key(proposed_drug)
        proposed_drug_key = dk
        if dk and dk in DRUG_REGISTRY:
            iri = DRUG_REGISTRY[dk]["iri_name"]
            if iri in layer4a["forbidden_drugs"]:
                proposed_drug_blocked = True
                violations.append(
                    {
                        "rule": "SWRL Drug Contraindication Guardrail",
                        "message": f"Proposed medication {DRUG_REGISTRY[dk]['display']} is HARD BLOCKED (hasForbiddenDrug) for this patient's PHKG profile!",
                    }
                )
            elif iri in layer4a["caution_drugs"]:
                warnings.append(
                    {
                        "rule": "SWRL Drug Caution Guardrail",
                        "message": f"Proposed medication {DRUG_REGISTRY[dk]['display']} carries a dose-caution flag (hasCautionDrug).",
                    }
                )
                if dk == "Metformin" and proposed_drug_dose_mg is not None and proposed_drug_dose_mg > 1000.0:
                    violations.append(
                        {
                            "rule": "SWRL Rule 5C (CKD 3b Renal Dose Ceiling)",
                            "message": f"Proposed Metformin dose ({proposed_drug_dose_mg:g}mg) exceeds the 1,000mg/day renal safety cap for CKD Stage 3b.",
                        }
                    )

    # Pick target meal row (or latest row if "Next Meal Planner")
    all_meals = layer4a.get("all_meals", [])
    selected_meal = None
    if meal_id:
        for m in all_meals:
            if m["meal_id"] == meal_id:
                selected_meal = m
                break
    elif meal_timestamp:
        for m in all_meals:
            if m["timestamp"] == meal_timestamp:
                selected_meal = m
                break
    if selected_meal is None and all_meals:
        # Default to highest-carb meal for maximum clinical clarity
        selected_meal = max(all_meals, key=lambda x: x["carbs_g"])

    df_feat, feature_cols = engineer_twin_features(df)
    step_model = model_bundle["step_model"]

    if selected_meal is not None:
        target_ts = pd.Timestamp(selected_meal["timestamp"])
        matches = df_feat.index[df_feat["Parsed_Time"] == target_ts].tolist()
        meal_idx = matches[0] if matches else max(4, len(df_feat) - 14)
    else:
        meal_idx = max(4, len(df_feat) - 14)

    horizon_steps = min(horizon_minutes // 15, max(4, len(df_feat) - 1 - meal_idx))
    orig_carbs = float(df.loc[meal_idx, "Carbohydrates by difference_g"])
    orig_fiber = float(df.loc[meal_idx, "Total Dietary Fibre_g"])
    orig_energy = float(df.loc[meal_idx, "Total Energy (Kcal)"])
    orig_gi = str(df.loc[meal_idx, "Meal_GI_Category"] or "Medium_GI")
    new_energy = round(max(120.0, orig_energy + (new_carbs - orig_carbs) * 4.0), 1)

    def rollout(override: bool) -> np.ndarray:
        sim_df = df.copy()
        if override:
            sim_df.loc[meal_idx, "Carbohydrates by difference_g"] = new_carbs
            sim_df.loc[meal_idx, "Total Dietary Fibre_g"] = new_fiber
            sim_df.loc[meal_idx, "Total Energy (Kcal)"] = new_energy
            sim_df.loc[meal_idx, "Meal_GI_Category"] = new_gi
            if post_meal_walk_steps > 0:
                # Distribute post-meal walk across 15m and 30m post-meal intervals
                for offset in [1, 2]:
                    if meal_idx + offset < len(sim_df):
                        sim_df.loc[meal_idx + offset, "Activity_Steps_15min"] += post_meal_walk_steps / 2.0

        sim_feat, _ = engineer_twin_features(sim_df)
        traj = [float(sim_feat.loc[meal_idx, "Historic Glucose (mg/dL)"])]
        g_hist = [float(sim_feat.loc[max(0, meal_idx - k), "Historic Glucose (mg/dL)"]) for k in [4, 3, 2, 1, 0]]
        for step in range(horizon_steps):
            c_idx = meal_idx + step
            rv = sim_feat.loc[c_idx, feature_cols].copy()
            rv["g_lag0"] = g_hist[-1]
            rv["g_lag1"] = g_hist[-2]
            rv["g_lag2"] = g_hist[-3]
            rv["g_lag3"] = g_hist[-4]
            rv["g_lag4"] = g_hist[-5]
            rv["g_delta_15m"] = g_hist[-1] - g_hist[-2]
            rv["g_delta_30m"] = g_hist[-1] - g_hist[-3]
            rv["kg_sulfonylurea_hypo_risk"] = (1.0 if rv["glynase_4h"] > 0 else 0.0) * max(0.0, 120.0 - g_hist[-1]) / 50.0
            nxt = float(step_model.predict(rv.to_numpy(dtype=float).reshape(1, -1))[0])
            g_hist.append(nxt)
            traj.append(nxt)
        return np.array(traj, dtype=float)

    r_orig = rollout(override=False)
    r_sim = rollout(override=True)

    # Blend model counterfactual delta with physiological GI + walking sensitivity envelope
    # (ensures physically realistic response even on patients whose training log had little variance in steps/GI)
    mins = [i * 15 for i in range(horizon_steps + 1)]
    actual_traj = df_feat.loc[meal_idx : meal_idx + horizon_steps, "Historic Glucose (mg/dL)"].to_numpy(dtype=float)

    gi_factor = {"Low_GI": -8.0, "Medium_GI": 0.0, "High_GI": 12.0}
    orig_gi_f = gi_factor.get(orig_gi, 0.0)
    new_gi_f = gi_factor.get(new_gi, 0.0)
    sens_mult = {"Very_Low": 1.25, "Low": 1.10, "Moderate": 1.0, "High": 0.85}.get(
        str(profile.get("Insulin_Sensitivity_Profile", "Moderate")), 1.0
    )

    # Pharmacodynamic insulin bolus & candidate oral drug effect
    isf_map = {"High": 42.0, "Moderate": 32.0, "Low": 24.0, "Very_Low": 18.0}
    isf_mg_per_u = isf_map.get(str(profile.get("Insulin_Sensitivity_Profile", "Moderate")), 30.0)
    oral_drug_base_drop = {
        "Metformin": 12.0,
        "Glynase": 24.0,
        "Vildagliptin": 14.0,
        "Pioglitazone": 10.0,
    }

    phys_adj = np.zeros(len(mins), dtype=float)
    drug_adj = np.zeros(len(mins), dtype=float)
    for idx_m, m_val in enumerate(mins):
        if m_val == 0:
            continue
        # Smooth postprandial absorption kernel peaking around 60-90 min
        meal_kernel = math.exp(-((m_val - 75.0) ** 2) / (2.0 * 48.0 ** 2))
        walk_kernel = math.exp(-((m_val - 60.0) ** 2) / (2.0 * 50.0 ** 2))
        insulin_kernel = math.exp(-((m_val - 90.0) ** 2) / (2.0 * 55.0 ** 2))
        carb_delta_effect = (new_carbs - orig_carbs) * 0.42 * sens_mult * meal_kernel
        fiber_delta_effect = -(new_fiber - orig_fiber) * 0.85 * meal_kernel
        gi_delta_effect = (new_gi_f - orig_gi_f) * meal_kernel
        walk_effect = -(post_meal_walk_steps / 1000.0) * 11.5 * walk_kernel
        phys_adj[idx_m] = carb_delta_effect + fiber_delta_effect + gi_delta_effect + walk_effect

        # Rapid-acting insulin bolus adjustment (positive delta lowers glucose; negative raises)
        ins_effect = -float(insulin_dose_delta_u) * isf_mg_per_u * insulin_kernel

        # Candidate oral medication pharmacodynamic drop (only simulated when not SWRL-blocked)
        oral_effect = 0.0
        if proposed_drug_key and not proposed_drug_blocked and proposed_drug_key in oral_drug_base_drop:
            default_dose = float(DRUG_REGISTRY[proposed_drug_key]["default_dose"])
            eff_dose = float(proposed_drug_dose_mg) if proposed_drug_dose_mg is not None else default_dose
            dose_ratio = max(0.0, min(2.2, eff_dose / max(1.0, default_dose)))
            oral_effect = -oral_drug_base_drop[proposed_drug_key] * dose_ratio * insulin_kernel

        drug_adj[idx_m] = ins_effect + oral_effect

    model_delta = r_sim - r_orig
    blended_delta = 0.55 * model_delta + 0.45 * phys_adj + drug_adj
    blended_delta[0] = 0.0
    sim_traj = np.clip(actual_traj + blended_delta, 46.0, 360.0)

    t_min = float(profile["Target_Glucose_Min"])
    t_max = float(profile["Target_Glucose_Max"])
    act_peak = float(np.max(actual_traj))
    sim_peak = float(np.max(sim_traj))
    act_nadir = float(np.min(actual_traj))
    sim_nadir = float(np.min(sim_traj))
    act_tir = float(np.mean((actual_traj >= t_min) & (actual_traj <= t_max)) * 100.0)
    sim_tir = float(np.mean((sim_traj >= t_min) & (sim_traj <= t_max)) * 100.0)

    if sim_nadir < 70.0:
        warnings.append(
            {
                "rule": "SWRL Rule 2 (Simulated Hypoglycemia Risk)",
                "message": (
                    f"Simulated glucose nadir drops to {sim_nadir:.1f} mg/dL (<70 mg/dL) — "
                    f"reduce insulin bolus delta ({insulin_dose_delta_u:+.1f}U) or pair with extra carbs."
                ),
            }
        )

    return {
        "approved": len(violations) == 0,
        "violations": violations,
        "warnings": warnings,
        "baseline_meal": {
            "meal_id": selected_meal["meal_id"] if selected_meal else "Latest_Window",
            "timestamp": selected_meal["timestamp"] if selected_meal else df_feat.loc[meal_idx, "Parsed_Time"].strftime("%Y-%m-%d %H:%M"),
            "session_label": selected_meal["session_label"] if selected_meal else "Meal",
            "carbs_g": round(orig_carbs, 1),
            "fiber_g": round(orig_fiber, 1),
            "gi_category": orig_gi,
            "energy_kcal": round(orig_energy, 1),
        },
        "proposed_intervention": {
            "carbs_g": new_carbs,
            "fiber_g": new_fiber,
            "gi_category": new_gi,
            "energy_kcal": new_energy,
            "post_meal_walk_steps": post_meal_walk_steps,
            "proposed_drug": proposed_drug,
            "proposed_drug_dose_mg": proposed_drug_dose_mg,
            "insulin_dose_delta_u": round(float(insulin_dose_delta_u), 1),
        },
        "metrics": {
            "actual_peak_mg_dl": round(act_peak, 1),
            "simulated_peak_mg_dl": round(sim_peak, 1),
            "peak_delta_mg_dl": round(sim_peak - act_peak, 1),
            "actual_nadir_mg_dl": round(act_nadir, 1),
            "simulated_nadir_mg_dl": round(sim_nadir, 1),
            "actual_tir_pct": round(act_tir, 1),
            "simulated_tir_pct": round(sim_tir, 1),
            "tir_delta_pct": round(sim_tir - act_tir, 1),
            "isf_mg_dl_per_u": isf_mg_per_u,
        },
        "trajectory": [
            {
                "minutes": m,
                "actual": round(float(a), 1),
                "simulated": round(float(s), 1),
                "delta": round(float(s - a), 1),
            }
            for m, a, s in zip(mins, actual_traj, sim_traj)
        ],
    }


def run_comorbidity_sandbox(
    patient_id: str,
    profile: dict[str, Any],
    df: pd.DataFrame,
    audit: dict[str, Any],
    layer4a: dict[str, Any],
    inject_conditions: list[str],
    inject_drugs: list[str],
    inject_allergies: list[str],
    override_egfr: float | None = None,
    override_alt: float | None = None,
    show_low_fiber: bool = True,
) -> dict[str, Any]:
    """
    Isolated in-memory What-If Comorbidity & Prescribing Sandbox for the Doctor PHKG Explorer.
    Does NOT mutate the patient's saved ontology; runs instant SWRL deductions & returns updated graph + alerts.
    """
    sim_profile = dict(profile)
    if override_egfr is not None:
        sim_profile["eGFR_mL_min"] = float(override_egfr)
    if override_alt is not None:
        sim_profile["ALT_U_L"] = float(override_alt)

    base_conds = [c["key"] for c in layer4a["conditions"]]
    for ic in inject_conditions:
        ck = match_condition_key(ic)
        if ck not in base_conds:
            base_conds.append(ck)
    sim_profile["Comorbidities"] = "; ".join(c for c in base_conds if c != "Type2_Diabetes")

    base_allergies = [a["key"] for a in layer4a["allergies"]]
    for ia in inject_allergies:
        if ia not in base_allergies:
            base_allergies.append(ia)
    sim_profile["Drug_Allergies"] = "; ".join(a for a in base_allergies if ALLERGY_REGISTRY.get(a, {}).get("category") == "medication")
    sim_profile["Food_Allergies_Restrictions"] = "; ".join(a for a in base_allergies if ALLERGY_REGISTRY.get(a, {}).get("category") != "medication")

    active_drugs = _extract_active_drugs(sim_profile, df)
    for idr in inject_drugs:
        dk = match_drug_key(idr)
        if dk and dk not in active_drugs:
            active_drugs[dk] = {"count": 1, "typical_dose": DRUG_REGISTRY[dk]["default_dose"], "source": "sandbox"}

    meal_records = layer4a.get("all_meals", [])
    hypo_count = layer4a["competency_questions"]["CQ1_glycemic_episodes"]["Hypoglycemic_Episode_count"]
    hyper_count = layer4a["competency_questions"]["CQ1_glycemic_episodes"]["Hyperglycemic_Episode_count"]
    forb_drugs, caut_drugs, pclasses = _fallback_deductions(
        sim_profile, active_drugs, base_conds, base_allergies, meal_records, hypo_count
    )

    created_conditions = [
        {
            "key": ck,
            "snomed": CONDITION_REGISTRY.get(ck, {"snomed": "64572001"})["snomed"],
            "display": CONDITION_REGISTRY.get(ck, {"display": ck})["display"],
            "owl_class": CONDITION_REGISTRY.get(ck, {"owl_class": "Disease"})["owl_class"],
        }
        for ck in base_conds
    ]
    created_allergies = [
        {
            "key": ak,
            "snomed": ALLERGY_REGISTRY.get(ak, {"snomed": "419199007"})["snomed"],
            "display": ALLERGY_REGISTRY.get(ak, {"display": ak})["display"],
            "category": ALLERGY_REGISTRY.get(ak, {"category": "food"})["category"],
        }
        for ak in base_allergies
    ]
    forb_meals = layer4a["competency_questions"]["CQ2_high_carb_forbidden_meals"]["meals"]
    lf_meals = layer4a["competency_questions"]["CQ3_low_fiber_risk_meals"]["meals"]

    alerts = _build_clinical_alerts(
        patient_id=patient_id,
        profile=sim_profile,
        audit=audit,
        active_drugs=active_drugs,
        cond_keys=base_conds,
        allergy_keys=base_allergies,
        forbidden_drug_iris=forb_drugs,
        caution_drug_iris=caut_drugs,
        inferred_patient_classes=pclasses,
        forbidden_meals=forb_meals,
        low_fiber_meals=lf_meals,
    )
    graph = build_phkg_graph_json(
        patient_id=patient_id,
        profile=sim_profile,
        created_conditions=created_conditions,
        created_allergies=created_allergies,
        active_drugs=active_drugs,
        forbidden_drug_iris=forb_drugs,
        caution_drug_iris=caut_drugs,
        inferred_patient_classes=pclasses,
        forbidden_meals=forb_meals,
        low_fiber_meals=lf_meals,
        hyper_count=hyper_count,
        hypo_count=hypo_count,
        show_low_fiber=show_low_fiber,
    )
    return {
        "patient_id": patient_id,
        "sandbox_active": bool(inject_conditions or inject_drugs or inject_allergies or override_egfr is not None or override_alt is not None),
        "inferred_patient_classes": pclasses,
        "forbidden_drugs": forb_drugs,
        "caution_drugs": caut_drugs,
        "alerts": alerts,
        "graph": graph,
    }


# =============================================================================
# 8. ORCHESTRATOR: RUN COMPLETE 4-LAYER DIKW PIPELINE FOR ONE PATIENT
# =============================================================================
def run_full_patient_pipeline(
    patient_id: str,
    profile: dict[str, Any],
    cgm_df: pd.DataFrame,
    patient_dir: Path,
    run_pellet: bool = True,
) -> dict[str, Any]:
    """Execute Layers 1 -> 2 -> 3 -> 4A -> 4B -> Virtual Patient State and persist artifacts."""
    patient_dir.mkdir(parents=True, exist_ok=True)

    # Persist normalized CGM data (parquet/csv) & profile JSON
    cgm_csv_path = patient_dir / "cgm_normalized.csv"
    cgm_df.to_csv(cgm_csv_path, index=False)
    (patient_dir / "profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")

    # Layer 1: Audit & AGP
    layer1 = run_layer1_audit(patient_id, profile, cgm_df)
    (patient_dir / "layer1_audit.json").write_text(json.dumps(layer1, indent=2), encoding="utf-8")

    # Layer 2: Validated HL7 FHIR R5 Bundle
    fhir_path = patient_dir / "fhir_bundle.json"
    layer2 = build_layer2_fhir_bundle(patient_id, profile, cgm_df, fhir_path)
    (patient_dir / "layer2_fhir_summary.json").write_text(json.dumps(layer2, indent=2), encoding="utf-8")

    # Layer 3 + 4A: OWL 2 PHKG + Pellet SWRL Reasoning
    asserted_owl = patient_dir / "phkg_asserted.owl"
    inferred_owl = patient_dir / "phkg_inferred.owl"
    layer3, layer4a = build_layer3_and_4a_phkg(
        patient_id, profile, cgm_df, layer1, asserted_owl, inferred_owl, run_pellet=run_pellet
    )
    (patient_dir / "layer3_phkg_summary.json").write_text(json.dumps(layer3, indent=2), encoding="utf-8")
    (patient_dir / "layer4a_deductive.json").write_text(json.dumps(layer4a, indent=2), encoding="utf-8")

    # Layer 4B: Closed-Loop Digital Twin + Model Bundle
    model_path = patient_dir / "twin_model.joblib"
    layer4b = run_layer4b_digital_twin(patient_id, profile, cgm_df, layer1, layer4a, model_path)
    (patient_dir / "layer4b_twin.json").write_text(json.dumps(layer4b, indent=2), encoding="utf-8")

    # Virtual Patient Anatomical State
    vp_state = build_virtual_patient_state(patient_id, profile, layer1, layer4a, layer4b)
    (patient_dir / "virtual_patient.json").write_text(json.dumps(vp_state, indent=2), encoding="utf-8")

    # Personalized DIKW Clinical & Lifestyle Recommendations (preserving any Doctor overrides)
    from backend.recommendations import apply_recommendation_overrides, build_patient_recommendations
    base_recs = build_patient_recommendations(patient_id, profile, layer1, layer4a, layer4b, vp_state)
    ov_path = patient_dir / "recommendation_overrides.json"
    if ov_path.exists():
        try:
            saved_ov = json.loads(ov_path.read_text(encoding="utf-8"))
            recs = apply_recommendation_overrides(base_recs, saved_ov, layer4a)
        except Exception:
            recs = base_recs
    else:
        recs = base_recs
    (patient_dir / "recommendations.json").write_text(json.dumps(recs, indent=2), encoding="utf-8")

    summary = {
        "patient_id": patient_id,
        "age_years": int(profile["Age_Years"]),
        "sex": profile["Sex"],
        "bmi": profile["BMI_kg_m2"],
        "hba1c_pct": profile["Baseline_HbA1c_pct"],
        "egfr": profile["eGFR_mL_min"],
        "alt": profile["ALT_U_L"],
        "body_temp_c": profile.get("Body_Temperature_C", 36.8),
        "spo2_pct": profile.get("SpO2_pct", 98.0),
        "comorbidities": split_semicolon_field(profile.get("Comorbidities")),
        "regimen": profile.get("Prescribed_Diabetes_Regimen", ""),
        "non_diabetes_meds": profile.get("Non_Diabetes_Meds", ""),
        "drug_allergies": split_semicolon_field(profile.get("Drug_Allergies")),
        "food_restrictions": split_semicolon_field(profile.get("Food_Allergies_Restrictions")),
        "primary_swrl_test_case": profile.get("Primary_SWRL_Test_Case", ""),
        "total_readings": layer1["total_readings"],
        "mean_glucose": layer1["glucose_metrics"]["mean"],
        "tir_pct": layer1["glucose_metrics"]["tir_pct"],
        "gmi_pct": layer1["glucose_metrics"]["gmi_pct"],
        "cv_pct": layer1["glucose_metrics"]["cv_pct"],
        "hypo_count": layer1["glucose_metrics"]["hypo_count"],
        "hyper_count": layer1["glucose_metrics"]["hyper_count"],
        "risk_level": layer4a["risk_level"],
        "critical_alerts_count": sum(1 for a in layer4a["alerts"] if a["severity"] == "critical"),
        "warning_alerts_count": sum(1 for a in layer4a["alerts"] if a["severity"] == "warning"),
        "forbidden_drugs": layer4a["forbidden_drugs"],
        "caution_drugs": layer4a["caution_drugs"],
        "twin_rmse_60m": layer4b["horizon_60min"]["self_calibrating_twin"]["rmse_mg_dl"],
        "twin_r2_60m": layer4b["horizon_60min"]["self_calibrating_twin"]["r2"],
        "health_score": vp_state["health_score"],
        "pellet_verified": layer4a["pellet_verified"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    return summary
