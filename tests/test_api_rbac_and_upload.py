"""End-to-end verification tests for RBAC isolation, Pellet SWRL accuracy, and dynamic patient CSV uploads."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.main import app

client = TestClient(app)


def _login(username: str, password: str) -> str:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def test_cohort_and_swrl_clinical_phenotypes():
    doc_tok = _login("doctor", "doctor123")
    headers = {"Authorization": f"Bearer {doc_tok}"}

    res = client.get("/api/cohort", headers=headers)
    assert res.status_code == 200
    cohort = res.json()
    by_id = {p["patient_id"]: p for p in cohort["patients"]}

    # Verify all 10 cohort patients were seeded & Pellet-verified
    for i in range(1, 11):
        pid = f"P_{i:03d}"
        assert pid in by_id, f"Missing {pid}"
        assert by_id[pid]["pellet_verified"] is True, f"Pellet did not verify {pid}"

    # Verify key SWRL clinical test cases
    assert "Metformin_500mg" in by_id["P_003"]["forbidden_drugs"], "P_003 CKD4 must block Metformin"
    assert "Metformin_500mg" in by_id["P_002"]["caution_drugs"], "P_002 CKD3b must flag Metformin caution"
    assert "Vildagliptin_50mg" in by_id["P_004"]["forbidden_drugs"], "P_004 ALT>80 must block Vildagliptin"
    assert "Pioglitazone_15mg" in by_id["P_007"]["forbidden_drugs"], "P_007 HF NYHA III must block Pioglitazone"
    assert "Glynase_5mg" in by_id["P_008"]["forbidden_drugs"], "P_008 Sulfa Allergy must block Glynase"

    # Negative control P_006 must have 0 critical alerts and 0 forbidden drugs
    assert by_id["P_006"]["critical_alerts_count"] == 0
    assert by_id["P_006"]["forbidden_drugs"] == []

    # Verify P_005 Masked Hypoglycemia + Elderly target
    p5 = client.get("/api/patients/P_005/dashboard", headers=headers).json()
    p5_cls = set(p5["layer4a_deductive"]["inferred_patient_classes"])
    assert "Masked_Hypoglycemia_Risk_Patient" in p5_cls
    assert "Elderly_Relaxed_Target_Patient" in p5_cls


def test_strict_rbac_isolation():
    p1_tok = _login("p_001", "patient123")
    p1_headers = {"Authorization": f"Bearer {p1_tok}"}

    # Patient CAN read own dashboard & virtual patient
    own = client.get("/api/patients/P_001/dashboard", headers=p1_headers)
    assert own.status_code == 200
    assert own.json()["virtual_patient"]["patient_id"] == "P_001"

    # Patient CANNOT read cohort or another patient or doctor sandbox/notes
    assert client.get("/api/cohort", headers=p1_headers).status_code == 403
    assert client.get("/api/patients/P_002/dashboard", headers=p1_headers).status_code == 403
    assert client.post("/api/patients/P_001/sandbox", headers=p1_headers, json={}).status_code == 403
    assert (
        client.post(
            "/api/patients/P_001/notes",
            headers=p1_headers,
            json={"title": "Hack", "body": "Should fail", "category": "general"},
        ).status_code
        == 403
    )


def test_dynamic_patient_frontend_upload_end_to_end():
    # Register a brand-new patient account
    reg = client.post(
        "/api/auth/register-patient",
        json={"patient_id": "P_UploadTest", "full_name": "Test Upload Patient", "password": "patient123"},
    )
    assert reg.status_code == 200, reg.text
    tok = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    # Generate a 60-row synthetic CGM CSV (15-min intervals = 15 hours)
    lines = [
        "Time,Historic Glucose (mg/dL),session,Total Energy (Kcal),Protein_g,"
        "Carbohydrates by difference_g,Total Fat_g,Total Dietary Fibre_g,"
        "Drug-1 - GLYNASE,Drug-2 - METFORMIN,Drug-3 - VILDA,Meal_GI_Category,Activity_Steps_15min"
    ]
    for i in range(60):
        hr = 7 + (i * 15) // 60
        mn = (i * 15) % 60
        g = 115 + (i % 12) * 8 + (30 if i in (8, 9, 10) else 0)
        if i == 6:
            lines.append(f"2024/05/01 {hr:02d}:{mn:02d},{g},B,580,18,86,16,5,0,500,50,High_GI,90")
        elif i == 24:
            lines.append(f"2024/05/01 {hr:02d}:{mn:02d},{g},L,420,24,44,12,13,0,500,0,Low_GI,350")
        else:
            lines.append(f"2024/05/01 {hr:02d}:{mn:02d},{g},,0,0,0,0,0,0,0,0,,110")

    csv_bytes = "\n".join(lines).encode("utf-8")
    profile_payload = {
        "Age_Years": 66,
        "Sex": "F",
        "Height_cm": 162,
        "Weight_kg": 72,
        "eGFR_mL_min": 26,
        "ALT_U_L": 30,
        "Comorbidities": "CKD_Stage_4",
        "Food_Allergies_Restrictions": "Lactose_Intolerant",
    }

    up = client.post(
        "/api/upload",
        headers=headers,
        files={"file": ("my_cgm.csv", csv_bytes, "text/csv")},
        data={"profile_json": json.dumps(profile_payload), "run_pellet": "true"},
    )
    assert up.status_code == 200, up.text
    up_data = up.json()
    assert up_data["patients_processed"] == ["P_UploadTest"]
    assert up_data["summaries"][0]["pellet_verified"] is True
    assert "Metformin_500mg" in up_data["summaries"][0]["forbidden_drugs"]

    # Verify full dashboard + Virtual Patient + What-If Lactose block works immediately!
    dash = client.get("/api/patients/P_UploadTest/dashboard", headers=headers)
    assert dash.status_code == 200
    djson = dash.json()
    assert djson["virtual_patient"]["organs"]["kidneys"]["status"] == "critical"

    wif_block = client.post(
        "/api/patients/P_UploadTest/what-if",
        headers=headers,
        json={
            "new_carbs_g": 45,
            "new_fiber_g": 12,
            "new_gi_category": "Low_GI",
            "post_meal_walk_steps": 1000,
            "proposed_food_tags": ["dairy"],
        },
    )
    assert wif_block.status_code == 200
    assert wif_block.json()["approved"] is False

    wif_ok = client.post(
        "/api/patients/P_UploadTest/what-if",
        headers=headers,
        json={
            "new_carbs_g": 45,
            "new_fiber_g": 14,
            "new_gi_category": "Low_GI",
            "post_meal_walk_steps": 1500,
            "proposed_food_tags": [],
        },
    )
    assert wif_ok.status_code == 200
    assert wif_ok.json()["approved"] is True

    # Verify FHIR & OWL downloads work for newly uploaded patient
    assert client.get("/api/patients/P_UploadTest/export/fhir", headers=headers).status_code == 200
    assert client.get("/api/patients/P_UploadTest/export/owl_inferred", headers=headers).status_code == 200
