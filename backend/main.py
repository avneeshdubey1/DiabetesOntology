"""
FastAPI Backend for the DIKW Diabetes Digital Twin Platform
Features:
  - Signed Bearer Token RBAC (Doctor vs. Patient portals)
  - Dynamic Multi-Patient & Single-Patient Upload running the full 4-layer DIKW + Pellet + Twin pipeline
  - Interactive PHKG Explorer + Live Comorbidity & Prescribing Sandbox
  - Pellet SWRL-Vetted Multi-Factor What-If Simulator (Carbs, Fiber, GI, Steps, Allergies, Drugs)
  - Virtual Patient Anatomical State API & Doctor Care Notes
  - HL7 FHIR R5 JSON & Protégé 5.0 OWL 2 Export Endpoints
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response

from backend.auth import (
    assert_patient_access,
    authenticate_user,
    create_access_token,
    ensure_patient_user,
    get_current_user,
    require_doctor,
)
from backend.cohort_kg import (
    get_cohort_kg_summary,
    run_cohort_sparql,
    run_preset_cohort_query,
)
from backend.dikw_pipeline import run_comorbidity_sandbox, simulate_patient_what_if
from backend.explainer import (
    answer_why_question,
    get_patient_explainable_events,
    run_patient_sparql,
)
from backend.ontology_manager import (
    REFERENCE_OWL_PATH,
    TBOX_OWL_PATH,
    build_protege_zip_bundle,
    ensure_shared_ontologies,
)
from backend.schemas import (
    CareNoteRequest,
    CohortSparqlRequest,
    ComorbiditySandboxRequest,
    ExplainQuestionRequest,
    LoginRequest,
    LoginResponse,
    PatientProfileUpdate,
    PatientSparqlRequest,
    RecommendationOverrideRequest,
    RegisterPatientRequest,
    UploadStatusResponse,
    UserInfo,
    WhatIfRequest,
)
from backend.storage import (
    add_patient_note,
    ingest_uploaded_file,
    load_ablation_benchmark,
    load_patient_artifacts,
    load_patient_cgm,
    load_patient_model,
    load_patient_notes,
    load_registry,
    patient_dir,
    patient_exists,
    reset_recommendation_overrides,
    save_recommendation_overrides,
    update_patient_profile_and_rerun,
)
from backend.terminology import sanitize_iri

app = FastAPI(
    title="DIKW Diabetes Digital Twin API",
    version="2.0.0",
    description="Multi-Patient Neuro-Symbolic DIKW Digital Twin with RBAC, Pellet SWRL Reasoning, and Virtual Patient Telemetry",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    reg = load_registry()
    return {
        "status": "ok",
        "patients_loaded": len(reg),
        "patient_ids": sorted(reg.keys()),
    }


# =============================================================================
# AUTH & RBAC ENDPOINTS
# =============================================================================
@app.get("/api/auth/demo-accounts")
def get_demo_accounts() -> dict[str, Any]:
    """Return dynamic quick-login directory based on currently loaded cohort patients."""
    reg = load_registry()
    patients = []
    for pid in sorted(reg.keys()):
        s = reg[pid]
        patients.append(
            {
                "username": pid.lower(),
                "patient_id": pid,
                "label": f"{pid} · {s['age_years']}{s['sex']} · HbA1c {s['hba1c_pct']}%",
                "risk_level": s["risk_level"],
                "summary": s.get("primary_swrl_test_case", "")[:90],
            }
        )
    return {
        "doctor": {
            "username": "doctor",
            "display_name": "Dr. Elena Vance, MD",
            "hint_password": "doctor123",
        },
        "patients": patients,
        "patient_hint_password": "patient123",
    }


@app.post("/api/auth/login", response_model=LoginResponse)
def login(req: LoginRequest) -> LoginResponse:
    user = authenticate_user(req.username, req.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    token = create_access_token(user)
    return LoginResponse(access_token=token, user=user)


@app.post("/api/auth/register-patient", response_model=LoginResponse)
def register_patient(req: RegisterPatientRequest) -> LoginResponse:
    """Allow a new patient to create a personal account before uploading their own CGM CSV/XLSX."""
    pid = sanitize_iri(req.patient_id)
    ensure_patient_user(pid, display_name=req.full_name or f"Patient {pid}", password=req.password)
    user = authenticate_user(pid.lower(), req.password)
    assert user is not None
    return LoginResponse(access_token=create_access_token(user), user=user)


@app.get("/api/auth/me", response_model=UserInfo)
def auth_me(user: UserInfo = Depends(get_current_user)) -> UserInfo:
    return user


# =============================================================================
# COHORT (DOCTOR ONLY) & PATIENT DASHBOARD ENDPOINTS
# =============================================================================
@app.get("/api/cohort")
def get_cohort(user: UserInfo = Depends(require_doctor)) -> dict[str, Any]:
    reg = load_registry()
    patients = [reg[pid] for pid in sorted(reg.keys())]
    if not patients:
        return {"patients": [], "kpis": {"total_patients": 0}}

    total = len(patients)
    avg_tir = round(sum(p["tir_pct"] for p in patients) / total, 1)
    avg_rmse = round(sum(p["twin_rmse_60m"] for p in patients) / total, 2)
    critical_cnt = sum(1 for p in patients if p["risk_level"] == "critical")
    total_readings = sum(p["total_readings"] for p in patients)
    total_alerts = sum(p["critical_alerts_count"] + p["warning_alerts_count"] for p in patients)

    return {
        "patients": patients,
        "kpis": {
            "total_patients": total,
            "total_cgm_readings": total_readings,
            "avg_tir_pct": avg_tir,
            "avg_twin_rmse_60m": avg_rmse,
            "critical_patients": critical_cnt,
            "active_swrl_alerts": total_alerts,
        },
    }


@app.get("/api/patients/{patient_id}/dashboard")
def get_patient_dashboard(
    patient_id: str,
    user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    assert_patient_access(user, patient_id)
    if not patient_exists(patient_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No DIKW workspace data found for '{patient_id}'. Upload a CGM CSV/XLSX to initialize.",
        )
    return load_patient_artifacts(patient_id)


@app.get("/api/patients/{patient_id}/recommendations")
def get_patient_recommendations(
    patient_id: str,
    user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    assert_patient_access(user, patient_id)
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")
    return load_patient_artifacts(patient_id)["recommendations"]


@app.put("/api/patients/{patient_id}/recommendations")
def update_patient_recommendations(
    patient_id: str,
    req: RecommendationOverrideRequest,
    user: UserInfo = Depends(require_doctor),
) -> dict[str, Any]:
    """Doctor-only endpoint to customize food, activity, medication, sleep, hydration & custom recommendations."""
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")

    payload = req.model_dump(exclude_none=True)
    merged = save_recommendation_overrides(patient_id, payload, author=user.display_name)

    if req.notify_patient:
        dt = merged["nutrition"]["daily_targets"]
        act = merged["physical_activity"]
        pmw = act["post_meal_walk"]
        summary_parts = [
            req.doctor_summary_note.strip() if req.doctor_summary_note else "",
            f"Nutrition: {dt['carbs_g_min']}–{dt['carbs_g_max']}g carbs/day (≤{dt['carbs_per_meal_max_g']}g/meal), ≥{dt['fiber_g_min']}g fiber/day.",
            f"Activity: {act['target_daily_steps']:,} steps/day + {pmw['duration_minutes']}-min post-{pmw['trigger_session'].lower()} walk.",
        ]
        if merged.get("doctor_custom_items"):
            summary_parts.append(
                "Doctor Orders: " + "; ".join(f"{it['title']}: {it['instruction']}" for it in merged["doctor_custom_items"][:3])
            )
        add_patient_note(
            patient_id=patient_id,
            author=user.display_name,
            title=f"Updated Physician Recommendations ({patient_id})",
            body=" ".join(p for p in summary_parts if p),
            category="lifestyle",
        )

    return {
        "status": "updated",
        "recommendations": merged,
        "safety_warnings": merged.get("customization", {}).get("safety_warnings", []),
        "dashboard": load_patient_artifacts(patient_id),
    }


@app.delete("/api/patients/{patient_id}/recommendations/overrides")
def reset_patient_recommendations(
    patient_id: str,
    user: UserInfo = Depends(require_doctor),
) -> dict[str, Any]:
    """Doctor-only endpoint to reset recommendations back to baseline DIKW/SWRL defaults."""
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")
    base_recs = reset_recommendation_overrides(patient_id)
    return {
        "status": "reset",
        "recommendations": base_recs,
        "dashboard": load_patient_artifacts(patient_id),
    }


# =============================================================================
# NEURO-SYMBOLIC EXPLANATION ENGINE (NL "WHY?" -> LIVE PATIENT SPARQL)
# =============================================================================
@app.get("/api/patients/{patient_id}/explain/events")
def get_explainable_events(
    patient_id: str,
    user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    """Return SPARQL-extracted hyper/hypo events and tailored 'Why?' prompts for a patient."""
    assert_patient_access(user, patient_id)
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")
    return get_patient_explainable_events(patient_id)


@app.post("/api/patients/{patient_id}/explain/ask")
def ask_why_explanation(
    patient_id: str,
    req: ExplainQuestionRequest,
    user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    """Translate any plain-English 'Why?' question (or clicked event) into a live SPARQL causal proof."""
    assert_patient_access(user, patient_id)
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")
    try:
        return answer_why_question(
            patient_id=patient_id,
            question=req.question,
            event_obs_id=req.event_obs_id,
            is_doctor=(user.role == "doctor"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/patients/{patient_id}/explain/sparql")
def run_scoped_patient_sparql(
    patient_id: str,
    req: PatientSparqlRequest,
    user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    """Run a custom read-only SPARQL SELECT/ASK query strictly isolated to this patient's Named Graph."""
    assert_patient_access(user, patient_id)
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")
    try:
        return run_patient_sparql(patient_id=patient_id, query=req.query, limit=req.limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"SPARQL syntax/execution error: {exc}") from exc


@app.get("/api/patients/{patient_id}/timeseries")
def get_patient_timeseries(
    patient_id: str,
    day_start: int = Query(1, ge=1),
    day_end: int = Query(14, ge=1),
    user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    assert_patient_access(user, patient_id)
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")

    df = load_patient_cgm(patient_id)
    max_day = int(df["day_num"].max())
    d_lo = max(1, min(day_start, max_day))
    d_hi = max(d_lo, min(day_end, max_day))
    sub = df[(df["day_num"] >= d_lo) & (df["day_num"] <= d_hi)]

    points = []
    for _, r in sub.iterrows():
        carbs = float(r["Carbohydrates by difference_g"])
        fiber = float(r["Total Dietary Fibre_g"])
        meal_flag = None
        if r["session"] is not None:
            if carbs > 75.0:
                meal_flag = "forbidden"
            elif carbs > 50.0 and fiber < 8.0:
                meal_flag = "low_fiber"
            else:
                meal_flag = "safe"

        meds_taken = []
        if float(r["Drug-1 - GLYNASE"]) > 0:
            meds_taken.append(f"Glynase {r['Drug-1 - GLYNASE']:g}mg")
        if float(r["Drug-2 - METFORMIN"]) > 0:
            meds_taken.append(f"Metformin {r['Drug-2 - METFORMIN']:g}mg")
        if float(r["Drug-3 - VILDA"]) > 0:
            meds_taken.append(f"Vilda {r['Drug-3 - VILDA']:g}mg")
        if float(r["Insulin_Units"]) > 0 and r["Insulin_Type"]:
            meds_taken.append(f"{str(r['Insulin_Type']).replace('_', ' ')} {r['Insulin_Units']:g}U")
        if float(r["Other_Med_Dose_mg"]) > 0 and r["Other_Med_Taken"]:
            meds_taken.append(f"{r['Other_Med_Taken']} {r['Other_Med_Dose_mg']:g}mg")

        points.append(
            {
                "time": r["Parsed_Time"].strftime("%Y-%m-%d %H:%M"),
                "short_time": r["Parsed_Time"].strftime("D%d %H:%M") if d_hi - d_lo <= 4 else r["Parsed_Time"].strftime("%m/%d %H:%M"),
                "day": int(r["day_num"]),
                "glucose": round(float(r["Historic Glucose (mg/dL)"]), 1),
                "session": r["session"],
                "carbs": round(carbs, 1) if r["session"] is not None else 0.0,
                "fiber": round(fiber, 1) if r["session"] is not None else 0.0,
                "energy": round(float(r["Total Energy (Kcal)"]), 0) if r["session"] is not None else 0.0,
                "gi": r["Meal_GI_Category"],
                "meal_flag": meal_flag,
                "steps": int(r["Activity_Steps_15min"]),
                "meds": meds_taken,
                "has_med": len(meds_taken) > 0,
            }
        )

    return {
        "patient_id": patient_id,
        "day_start": d_lo,
        "day_end": d_hi,
        "max_day": max_day,
        "count": len(points),
        "points": points,
    }


# =============================================================================
# DYNAMIC UPLOAD (RUNS FULL 4-LAYER DIKW + PELLET + DIGITAL TWIN LIVE!)
# =============================================================================
@app.post("/api/upload", response_model=UploadStatusResponse)
async def upload_patient_dataset(
    file: UploadFile = File(...),
    patient_id: str | None = Form(default=None),
    profile_json: str | None = Form(default=None),
    run_pellet: bool = Form(default=True),
    user: UserInfo = Depends(get_current_user),
) -> UploadStatusResponse:
    """
    Dynamic upload endpoint for BOTH Doctors and Patients:
      - Doctors can upload a multi-patient Excel workbook or any single-patient CSV/XLSX.
      - Patients can upload their own CGM CSV/XLSX (scoped to their own patient_id)
        with optional clinical profile overrides; the full 4-layer DIKW pipeline runs live.
    """
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    override_profile: dict[str, Any] | None = None
    if profile_json:
        try:
            override_profile = json.loads(profile_json)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid profile_json: {exc}") from exc

    # RBAC enforcement: patient uploads are strictly bound to their own patient_id
    target_pid = patient_id
    if user.role == "patient":
        target_pid = user.patient_id
        # Merge existing profile if patient already has one and only uploaded fresh CGM data
        if target_pid and patient_exists(target_pid):
            existing_prof = load_patient_artifacts(target_pid)["profile"]
            merged_prof = dict(existing_prof)
            if override_profile:
                merged_prof.update({k: v for k, v in override_profile.items() if v is not None and v != ""})
            override_profile = merged_prof

    try:
        summaries, logins = ingest_uploaded_file(
            file_bytes=raw_bytes,
            filename=file.filename or "uploaded_cgm.csv",
            default_patient_id=target_pid,
            override_profile=override_profile,
            run_pellet=run_pellet,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DIKW pipeline error: {exc}") from exc

    # If a patient accidentally uploaded a multi-patient sheet, filter response cleanly
    if user.role == "patient" and user.patient_id:
        summaries = [s for s in summaries if s["patient_id"] == user.patient_id] or summaries[:1]
        logins = [l for l in logins if l["patient_id"] == user.patient_id]

    return UploadStatusResponse(
        status="completed",
        patients_processed=[s["patient_id"] for s in summaries],
        summaries=summaries,
        created_patient_logins=logins,
    )


@app.put("/api/patients/{patient_id}/profile")
def update_profile(
    patient_id: str,
    req: PatientProfileUpdate,
    user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    assert_patient_access(user, patient_id)
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")
    updates = req.model_dump(exclude_none=True)
    summary = update_patient_profile_and_rerun(patient_id, updates, run_pellet=True)
    return {"status": "updated", "summary": summary, "dashboard": load_patient_artifacts(patient_id)}


# =============================================================================
# WHAT-IF SIMULATOR & DOCTOR PHKG COMORBIDITY SANDBOX
# =============================================================================
@app.post("/api/patients/{patient_id}/what-if")
def run_what_if(
    patient_id: str,
    req: WhatIfRequest,
    user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    assert_patient_access(user, patient_id)
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")

    arts = load_patient_artifacts(patient_id)
    df = load_patient_cgm(patient_id)
    model_bundle = load_patient_model(patient_id)

    return simulate_patient_what_if(
        profile=arts["profile"],
        df=df,
        layer4a=arts["layer4a_deductive"],
        model_bundle=model_bundle,
        meal_id=req.meal_id,
        meal_timestamp=req.meal_timestamp,
        new_carbs=req.new_carbs_g,
        new_fiber=req.new_fiber_g,
        new_gi=req.new_gi_category,
        post_meal_walk_steps=req.post_meal_walk_steps,
        proposed_food_tags=req.proposed_food_tags,
        proposed_drug=req.proposed_drug,
        horizon_minutes=req.horizon_minutes,
        insulin_dose_delta_u=req.insulin_dose_delta_u,
        proposed_drug_dose_mg=req.proposed_drug_dose_mg,
    )


@app.post("/api/patients/{patient_id}/sandbox")
def run_sandbox(
    patient_id: str,
    req: ComorbiditySandboxRequest,
    user: UserInfo = Depends(require_doctor),
) -> dict[str, Any]:
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")

    arts = load_patient_artifacts(patient_id)
    df = load_patient_cgm(patient_id)
    return run_comorbidity_sandbox(
        patient_id=patient_id,
        profile=arts["profile"],
        df=df,
        audit=arts["layer1_audit"],
        layer4a=arts["layer4a_deductive"],
        inject_conditions=req.inject_conditions,
        inject_drugs=req.inject_drugs,
        inject_allergies=req.inject_allergies,
        override_egfr=req.override_egfr,
        override_alt=req.override_alt,
        show_low_fiber=req.show_low_fiber,
    )


# =============================================================================
# CLINICAL CARE NOTES (DOCTOR WRITES, PATIENT & DOCTOR READ)
# =============================================================================
@app.get("/api/patients/{patient_id}/notes")
def get_notes(patient_id: str, user: UserInfo = Depends(get_current_user)) -> dict[str, Any]:
    assert_patient_access(user, patient_id)
    return {"patient_id": patient_id, "notes": load_patient_notes(patient_id)}


@app.post("/api/patients/{patient_id}/notes")
def create_note(
    patient_id: str,
    req: CareNoteRequest,
    user: UserInfo = Depends(require_doctor),
) -> dict[str, Any]:
    if not patient_exists(patient_id):
        raise HTTPException(status_code=404, detail=f"Patient '{patient_id}' not found.")
    note = add_patient_note(
        patient_id=patient_id,
        author=user.display_name,
        title=req.title,
        body=req.body,
        category=req.category,
    )
    return {"status": "created", "note": note}


# =============================================================================
# SHARED MODULAR ONTOLOGY (TBOX + REFERENCE) & COHORT SPARQL ENDPOINTS
# =============================================================================
@app.get("/api/ontology/summary")
def get_shared_ontology_summary(user: UserInfo = Depends(get_current_user)) -> dict[str, Any]:
    """Return canonical shared TBox + Reference ABox manifest."""
    return ensure_shared_ontologies()


@app.get("/api/ontology/tbox")
def download_shared_tbox(user: UserInfo = Depends(get_current_user)):
    """Download the single canonical OWL 2 TBox + 16 Clinical SWRL rules."""
    ensure_shared_ontologies()
    return FileResponse(
        path=str(TBOX_OWL_PATH),
        media_type="application/rdf+xml",
        filename="diabetes_tbox.owl",
    )


@app.get("/api/ontology/reference")
def download_shared_reference(user: UserInfo = Depends(get_current_user)):
    """Download the single canonical Clinical Reference ABox (RxNorm Drugs, SNOMED Diseases/Allergies)."""
    ensure_shared_ontologies()
    return FileResponse(
        path=str(REFERENCE_OWL_PATH),
        media_type="application/rdf+xml",
        filename="diabetes_reference.owl",
    )


@app.get("/api/cohort/kg")
def get_cohort_kg_info(user: UserInfo = Depends(require_doctor)) -> dict[str, Any]:
    """Doctor-only summary of the unified Named-Graph Cohort KG and preset SPARQL queries."""
    return get_cohort_kg_summary()


@app.post("/api/cohort/sparql")
def execute_cohort_sparql(
    req: CohortSparqlRequest,
    user: UserInfo = Depends(require_doctor),
) -> dict[str, Any]:
    """Doctor-only cross-patient SPARQL query engine over shared TBox + Reference + Patient ABoxes."""
    try:
        if req.preset:
            return run_preset_cohort_query(
                preset_id=req.preset,
                patient_ids=req.patient_ids,
                limit=req.limit,
            )
        if not req.query:
            raise HTTPException(
                status_code=400,
                detail="Provide either a 'query' SPARQL string or a 'preset' query id.",
            )
        return run_cohort_sparql(
            query=req.query,
            patient_ids=req.patient_ids,
            limit=req.limit,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"SPARQL execution error: {exc}") from exc


# =============================================================================
# FHIR R5 / PROTÉGÉ OWL EXPORTS & SAMPLE CSV TEMPLATE & BENCHMARKS
# =============================================================================
@app.get("/api/patients/{patient_id}/export/{artifact}")
def export_artifact(
    patient_id: str,
    artifact: str,
    user: UserInfo = Depends(get_current_user),
):
    assert_patient_access(user, patient_id)
    pdir = patient_dir(patient_id)

    if artifact in {"protege_bundle", "protege_bundle_asserted"}:
        variant = "inferred" if artifact == "protege_bundle" else "asserted"
        try:
            zip_bytes = build_protege_zip_bundle(patient_id, pdir, variant=variant)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": f"attachment; filename={patient_id}_protege_modular_phkg_{variant}.zip"
            },
        )

    mapping = {
        "fhir": (pdir / "fhir_bundle.json", "application/fhir+json", f"{patient_id}_fhir_r5_bundle.json"),
        "owl_asserted": (pdir / "phkg_asserted.owl", "application/rdf+xml", f"{patient_id}_phkg_asserted.owl"),
        "owl_inferred": (pdir / "phkg_inferred.owl", "application/rdf+xml", f"{patient_id}_phkg_inferred.owl"),
        "cgm_csv": (pdir / "cgm_normalized.csv", "text/csv", f"{patient_id}_cgm_normalized.csv"),
    }
    if artifact not in mapping:
        raise HTTPException(status_code=400, detail=f"Unknown export artifact '{artifact}'.")
    fpath, media_type, fname = mapping[artifact]
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Artifact not found.")
    return FileResponse(path=str(fpath), media_type=media_type, filename=fname)


@app.get("/api/template/csv")
def download_csv_template() -> PlainTextResponse:
    sample = (
        "Time,Historic Glucose (mg/dL),session,Total Energy (Kcal),Protein_g,"
        "Carbohydrates by difference_g,Total Fat_g,Total Dietary Fibre_g,"
        "Drug-1 - GLYNASE,Drug-2 - METFORMIN,Drug-3 - VILDA,Meal_GI_Category,"
        "Insulin_Type,Insulin_Units,Other_Med_Taken,Other_Med_Dose_mg,Activity_Steps_15min\n"
        "2024/03/01 07:00,118,,0,0,0,0,0,0,0,0,,,,0,0,120\n"
        "2024/03/01 07:15,121,B,410,16,52,14,9,5,500,50,Low_GI,,,Amlodipine,5,85\n"
        "2024/03/01 07:30,134,,0,0,0,0,0,0,0,0,,,,0,0,420\n"
    )
    return PlainTextResponse(
        content=sample,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=cgm_upload_template.csv"},
    )


@app.get("/api/benchmarks/ablation")
def get_ablation_benchmark(user: UserInfo = Depends(require_doctor)) -> dict[str, Any]:
    data = load_ablation_benchmark()
    return {"available": data is not None, "data": data}
