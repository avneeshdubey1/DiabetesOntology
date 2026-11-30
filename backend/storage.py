"""
Workspace Storage & Cohort Registry Manager
Persists per-patient DIKW artifacts under data/workspace/patients/<patient_id>/
and maintains registry.json without hardcoding any patient IDs or dataset paths.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from backend.auth import ensure_patient_user
from backend.cohort_kg import invalidate_cohort_kg_cache
from backend.dikw_pipeline import (
    build_virtual_patient_state,
    enrich_forecast_uncertainty_and_alerts,
    normalize_profile,
    parse_uploaded_dataset,
    run_full_patient_pipeline,
)
from backend.recommendations import apply_recommendation_overrides, build_patient_recommendations

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = PROJECT_ROOT / "data" / "workspace"
PATIENTS_DIR = WORKSPACE_DIR / "patients"
REGISTRY_PATH = WORKSPACE_DIR / "registry.json"
DEFAULT_COHORT_XLSX = PROJECT_ROOT / "data" / "raw" / "MultiPatient_Diabetes_DigitalTwin_Dataset.xlsx"
ABLATION_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "07_ablation_benchmark_results.json"


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def load_registry() -> dict[str, dict[str, Any]]:
    if not REGISTRY_PATH.exists():
        return {}
    return _read_json(REGISTRY_PATH)


def save_registry(reg: dict[str, dict[str, Any]]) -> None:
    _write_json(REGISTRY_PATH, reg)


def patient_dir(patient_id: str) -> Path:
    return PATIENTS_DIR / patient_id


def patient_exists(patient_id: str) -> bool:
    return (patient_dir(patient_id) / "layer1_audit.json").exists()


def load_patient_artifacts(patient_id: str) -> dict[str, Any]:
    pdir = patient_dir(patient_id)
    if not (pdir / "layer1_audit.json").exists():
        raise FileNotFoundError(f"Patient '{patient_id}' not found in workspace.")
    profile = _read_json(pdir / "profile.json")
    if "Body_Temperature_C" not in profile or "SpO2_pct" not in profile:
        profile = normalize_profile(profile, patient_id)
    layer1 = _read_json(pdir / "layer1_audit.json")
    layer4a = _read_json(pdir / "layer4a_deductive.json")
    layer4b = _read_json(pdir / "layer4b_twin.json")
    if "threshold_alert" not in layer4b or (
        layer4b.get("live_next_60m_forecast") and "ci_range" not in layer4b["live_next_60m_forecast"][0]
    ):
        layer4b = enrich_forecast_uncertainty_and_alerts(layer4b, profile)
    vp = _read_json(pdir / "virtual_patient.json")
    if "vitals" not in vp or "lungs" not in vp.get("organs", {}):
        vp = build_virtual_patient_state(patient_id, profile, layer1, layer4a, layer4b)
    rec_path = pdir / "recommendations.json"
    ov_path = pdir / "recommendation_overrides.json"
    recs = _read_json(rec_path) if rec_path.exists() else None
    if recs is None or "customization" not in recs:
        base_recs = build_patient_recommendations(patient_id, profile, layer1, layer4a, layer4b, vp)
        saved_ov = _read_json(ov_path) if ov_path.exists() else None
        recs = apply_recommendation_overrides(base_recs, saved_ov, layer4a) if saved_ov else base_recs
    return {
        "patient_id": patient_id,
        "profile": profile,
        "layer1_audit": layer1,
        "layer2_fhir": _read_json(pdir / "layer2_fhir_summary.json"),
        "layer3_phkg": _read_json(pdir / "layer3_phkg_summary.json"),
        "layer4a_deductive": layer4a,
        "layer4b_twin": layer4b,
        "virtual_patient": vp,
        "recommendations": recs,
        "notes": load_patient_notes(patient_id),
    }


def load_patient_cgm(patient_id: str) -> pd.DataFrame:
    csv_path = patient_dir(patient_id) / "cgm_normalized.csv"
    if not csv_path.exists():
        raise FileNotFoundError(f"CGM dataset for '{patient_id}' not found.")
    df = pd.read_csv(csv_path)
    df["Parsed_Time"] = pd.to_datetime(df["Parsed_Time"])
    for col in ["session", "Meal_GI_Category", "Insulin_Type", "Other_Med_Taken"]:
        if col in df.columns:
            df[col] = df[col].where(pd.notna(df[col]), None)
    return df


def load_patient_model(patient_id: str) -> dict[str, Any]:
    mpath = patient_dir(patient_id) / "twin_model.joblib"
    if not mpath.exists():
        raise FileNotFoundError(f"Trained Digital Twin model for '{patient_id}' not found.")
    return joblib.load(mpath)


def load_patient_notes(patient_id: str) -> list[dict[str, Any]]:
    npath = patient_dir(patient_id) / "care_notes.json"
    if not npath.exists():
        return []
    return _read_json(npath)


def add_patient_note(
    patient_id: str,
    author: str,
    title: str,
    body: str,
    category: str = "general",
) -> dict[str, Any]:
    notes = load_patient_notes(patient_id)
    note = {
        "id": str(uuid.uuid4())[:8],
        "author": author,
        "title": title,
        "body": body,
        "category": category,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    notes.insert(0, note)
    _write_json(patient_dir(patient_id) / "care_notes.json", notes)
    return note


def save_recommendation_overrides(
    patient_id: str,
    overrides_payload: dict[str, Any],
    author: str,
) -> dict[str, Any]:
    """Persist doctor-customized recommendation overrides, validate via Pellet SWRL, and rebuild recommendations.json."""
    pdir = patient_dir(patient_id)
    if not (pdir / "layer1_audit.json").exists():
        raise FileNotFoundError(f"Patient '{patient_id}' not found in workspace.")

    profile = _read_json(pdir / "profile.json")
    if "Body_Temperature_C" not in profile or "SpO2_pct" not in profile:
        profile = normalize_profile(profile, patient_id)
    layer1 = _read_json(pdir / "layer1_audit.json")
    layer4a = _read_json(pdir / "layer4a_deductive.json")
    layer4b = _read_json(pdir / "layer4b_twin.json")
    if "threshold_alert" not in layer4b or (
        layer4b.get("live_next_60m_forecast") and "ci_range" not in layer4b["live_next_60m_forecast"][0]
    ):
        layer4b = enrich_forecast_uncertainty_and_alerts(layer4b, profile)
    vp = _read_json(pdir / "virtual_patient.json")
    if "vitals" not in vp or "lungs" not in vp.get("organs", {}):
        vp = build_virtual_patient_state(patient_id, profile, layer1, layer4a, layer4b)

    ov_to_save = dict(overrides_payload)
    ov_to_save.pop("notify_patient", None)
    ov_to_save["customized_by"] = author
    ov_to_save["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_json(pdir / "recommendation_overrides.json", ov_to_save)

    base_recs = build_patient_recommendations(patient_id, profile, layer1, layer4a, layer4b, vp)
    merged = apply_recommendation_overrides(base_recs, ov_to_save, layer4a)
    _write_json(pdir / "recommendations.json", merged)
    return merged


def reset_recommendation_overrides(patient_id: str) -> dict[str, Any]:
    """Clear doctor overrides and restore baseline DIKW/SWRL recommendations for a patient."""
    pdir = patient_dir(patient_id)
    if not (pdir / "layer1_audit.json").exists():
        raise FileNotFoundError(f"Patient '{patient_id}' not found in workspace.")

    ov_path = pdir / "recommendation_overrides.json"
    if ov_path.exists():
        ov_path.unlink()

    profile = _read_json(pdir / "profile.json")
    if "Body_Temperature_C" not in profile or "SpO2_pct" not in profile:
        profile = normalize_profile(profile, patient_id)
    layer1 = _read_json(pdir / "layer1_audit.json")
    layer4a = _read_json(pdir / "layer4a_deductive.json")
    layer4b = _read_json(pdir / "layer4b_twin.json")
    if "threshold_alert" not in layer4b or (
        layer4b.get("live_next_60m_forecast") and "ci_range" not in layer4b["live_next_60m_forecast"][0]
    ):
        layer4b = enrich_forecast_uncertainty_and_alerts(layer4b, profile)
    vp = _read_json(pdir / "virtual_patient.json")
    if "vitals" not in vp or "lungs" not in vp.get("organs", {}):
        vp = build_virtual_patient_state(patient_id, profile, layer1, layer4a, layer4b)

    base_recs = build_patient_recommendations(patient_id, profile, layer1, layer4a, layer4b, vp)
    _write_json(pdir / "recommendations.json", base_recs)
    return base_recs


def ingest_uploaded_file(
    file_bytes: bytes,
    filename: str,
    default_patient_id: str | None = None,
    override_profile: dict[str, Any] | None = None,
    run_pellet: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """
    Ingest an uploaded .xlsx or .csv file, run the full 4-Layer DIKW pipeline
    for every patient in the upload, register them in registry.json, and ensure
    each patient gets a patient-role login account.
    """
    parsed_patients = parse_uploaded_dataset(
        file_bytes=file_bytes,
        filename=filename,
        default_patient_id=default_patient_id,
        override_profile=override_profile,
    )
    registry = load_registry()
    summaries: list[dict[str, Any]] = []
    created_logins: list[dict[str, str]] = []

    for pid, prof, cgm_df in parsed_patients:
        summary = run_full_patient_pipeline(
            patient_id=pid,
            profile=prof,
            cgm_df=cgm_df,
            patient_dir=patient_dir(pid),
            run_pellet=run_pellet,
        )
        registry[pid] = summary
        summaries.append(summary)
        login_info = ensure_patient_user(pid, display_name=f"Patient {pid} ({int(prof['Age_Years'])}{prof['Sex']})")
        created_logins.append(login_info)

    save_registry(registry)
    invalidate_cohort_kg_cache()
    return summaries, created_logins


def update_patient_profile_and_rerun(
    patient_id: str,
    updates: dict[str, Any],
    run_pellet: bool = True,
) -> dict[str, Any]:
    """Update a patient's static clinical profile and re-execute Layers 1–4B dynamically."""
    pdir = patient_dir(patient_id)
    current = _read_json(pdir / "profile.json")
    merged = dict(current)
    for k, v in updates.items():
        if v is not None:
            merged[k] = v
    # Recompute BMI if weight or height changed
    if "Weight_kg" in updates or "Height_cm" in updates:
        merged["BMI_kg_m2"] = None
    prof = normalize_profile(merged, patient_id)
    df = load_patient_cgm(patient_id)

    summary = run_full_patient_pipeline(
        patient_id=patient_id,
        profile=prof,
        cgm_df=df,
        patient_dir=pdir,
        run_pellet=run_pellet,
    )
    registry = load_registry()
    registry[patient_id] = summary
    save_registry(registry)
    invalidate_cohort_kg_cache()
    return summary


def seed_default_cohort_if_empty(run_pellet: bool = True) -> list[dict[str, Any]]:
    """Seed workspace from MultiPatient_Diabetes_DigitalTwin_Dataset.xlsx if present."""
    reg = load_registry()
    if reg:
        return list(reg.values())
    if not DEFAULT_COHORT_XLSX.exists():
        return []
    raw_bytes = DEFAULT_COHORT_XLSX.read_bytes()
    summaries, _ = ingest_uploaded_file(
        file_bytes=raw_bytes,
        filename=DEFAULT_COHORT_XLSX.name,
        run_pellet=run_pellet,
    )
    return summaries


def load_ablation_benchmark() -> dict[str, Any] | None:
    if ABLATION_JSON_PATH.exists():
        return _read_json(ABLATION_JSON_PATH)
    return None
