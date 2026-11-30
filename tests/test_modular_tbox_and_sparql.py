"""
Verification tests for the Shared Modular Ontology Architecture:
  - 1 Canonical TBox + 16 SWRL Rules (ontology/diabetes_tbox.owl)
  - 1 Canonical Reference ABox (ontology/diabetes_reference.owl)
  - N Lightweight Patient ABoxes using owl:imports (0 duplicated TBox axioms/rules)
  - Cross-Patient Cohort SPARQL via Named Graphs (rdflib.Dataset)
  - Protégé 5.0 offline ZIP bundle & RBAC protection
"""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.main import app
from backend.ontology_manager import (
    ONTOLOGY_CATALOG_PATH,
    REFERENCE_IRI,
    REFERENCE_OWL_PATH,
    TBOX_IRI,
    TBOX_OWL_PATH,
)

client = TestClient(app)


def _login(username: str, password: str) -> str:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def test_shared_tbox_and_reference_files_exist_and_zero_tbox_duplication():
    assert TBOX_OWL_PATH.exists(), "Shared TBox file missing"
    assert REFERENCE_OWL_PATH.exists(), "Shared Reference ABox file missing"
    assert ONTOLOGY_CATALOG_PATH.exists(), "Shared Protégé catalog-v001.xml missing"

    tbox_xml = TBOX_OWL_PATH.read_text(encoding="utf-8")
    ref_xml = REFERENCE_OWL_PATH.read_text(encoding="utf-8")

    # TBox defines canonical classes, properties, and SWRL rules ONCE
    assert f'rdf:about="{TBOX_IRI}"' in tbox_xml
    assert "<owl:Class" in tbox_xml
    assert "Rule_5A_SevereRenal_eGFR_MetforminBlock" in tbox_xml

    # Reference ABox imports TBox and defines shared Drugs/Conditions/Allergies ONCE
    assert f'rdf:about="{REFERENCE_IRI}"' in ref_xml
    assert f'<owl:imports rdf:resource="{TBOX_IRI}"/>' in ref_xml
    assert 'rdf:about="#Metformin_500mg"' in ref_xml
    assert 'rdf:about="#Cond_CKD_Stage_4"' in ref_xml
    assert "<owl:Class" not in ref_xml

    # Every cohort patient ABox imports reference.owl and duplicates ZERO TBox axioms/rules
    patients_dir = PROJECT_ROOT / "data" / "workspace" / "patients"
    for i in range(1, 11):
        pid = f"P_{i:03d}"
        pdir = patients_dir / pid
        asserted_xml = (pdir / "phkg_asserted.owl").read_text(encoding="utf-8")
        inferred_xml = (pdir / "phkg_inferred.owl").read_text(encoding="utf-8")
        assert (pdir / "catalog-v001.xml").exists(), f"Missing Protégé catalog for {pid}"

        for label, xml_txt in [("asserted", asserted_xml), ("inferred", inferred_xml)]:
            assert f'<owl:imports rdf:resource="{REFERENCE_IRI}"/>' in xml_txt, (
                f"{pid} ({label}) missing owl:imports to shared reference.owl"
            )
            assert "<owl:Class" not in xml_txt, f"{pid} ({label}) duplicated owl:Class!"
            assert "<owl:ObjectProperty" not in xml_txt, f"{pid} ({label}) duplicated ObjectProperty!"
            assert "<owl:DatatypeProperty" not in xml_txt, f"{pid} ({label}) duplicated DatatypeProperty!"
            assert "<swrl:Imp" not in xml_txt, f"{pid} ({label}) duplicated SWRL rules!"
            assert f"{TBOX_IRI}#Patient" in xml_txt, f"{pid} ({label}) not typed with canonical TBox Patient!"

    # P_003 inferred ABox must link directly to canonical ref:Metformin_500mg
    p3_inf = (patients_dir / "P_003" / "phkg_inferred.owl").read_text(encoding="utf-8")
    assert f'rdf:resource="{REFERENCE_IRI}#Metformin_500mg"' in p3_inf


def test_cross_patient_cohort_sparql_and_rbac():
    doc_tok = _login("doctor", "doctor123")
    doc_headers = {"Authorization": f"Bearer {doc_tok}"}

    # 1. Cohort KG inventory endpoint
    kg_res = client.get("/api/cohort/kg", headers=doc_headers)
    assert kg_res.status_code == 200, kg_res.text
    kg_info = kg_res.json()
    assert kg_info["named_graphs"]["patient_count"] >= 10
    assert kg_info["shared_ontology"]["tbox"]["iri"] == TBOX_IRI
    assert kg_info["shared_ontology"]["reference_abox"]["iri"] == REFERENCE_IRI

    # 2. Preset: Forbidden Drugs across ALL patients via shared canonical IRIs
    forb_res = client.post(
        "/api/cohort/sparql",
        headers=doc_headers,
        json={"preset": "forbidden_drugs_cohort"},
    )
    assert forb_res.status_code == 200, forb_res.text
    forb_rows = forb_res.json()["rows"]
    pairs = {(r["patient"], r["drug"]) for r in forb_rows}
    assert ("P_003", "Metformin_500mg") in pairs
    assert ("P_004", "Vildagliptin_50mg") in pairs
    assert ("P_007", "Pioglitazone_15mg") in pairs
    assert ("P_008", "Glynase_5mg") in pairs
    # Confirm canonical reference IRI is used across patients
    p3_row = next(r for r in forb_rows if r["patient"] == "P_003" and r["drug"] == "Metformin_500mg")
    assert p3_row["drug_uri"] == f"{REFERENCE_IRI}#Metformin_500mg"
    assert p3_row["graph"] == "urn:dikw:patient:P_003"

    # 3. Preset: Shared drug utilization proves cross-patient entity identity
    util_res = client.post(
        "/api/cohort/sparql",
        headers=doc_headers,
        json={"preset": "shared_drug_utilization"},
    )
    assert util_res.status_code == 200, util_res.text
    util_by_drug = {r["drug"]: r for r in util_res.json()["rows"]}
    assert "Metformin_500mg" in util_by_drug
    assert util_by_drug["Metformin_500mg"]["drug_uri"] == f"{REFERENCE_IRI}#Metformin_500mg"
    assert int(util_by_drug["Metformin_500mg"]["patientCount"]) >= 5

    # 4. Custom cross-patient SPARQL SELECT + ASK
    custom_res = client.post(
        "/api/cohort/sparql",
        headers=doc_headers,
        json={
            "query": (
                "SELECT ?p ?egfr WHERE { "
                "?p a tbox:Patient ; tbox:hasForbiddenDrug ref:Metformin_500mg ; tbox:hasEGFRValue ?egfr . "
                "} ORDER BY ?p"
            )
        },
    )
    assert custom_res.status_code == 200, custom_res.text
    matched_patients = {r["p"] for r in custom_res.json()["rows"]}
    assert "P_003" in matched_patients

    ask_res = client.post(
        "/api/cohort/sparql",
        headers=doc_headers,
        json={"query": "ASK { ?p tbox:hasForbiddenDrug ref:Pioglitazone_15mg . }"},
    )
    assert ask_res.status_code == 200
    assert ask_res.json()["boolean"] is True

    # 5. Read-only guard rejects SPARQL update statements
    bad_res = client.post(
        "/api/cohort/sparql",
        headers=doc_headers,
        json={"query": "DELETE WHERE { ?s ?p ?o }"},
    )
    assert bad_res.status_code == 400

    # 6. Strict RBAC: Patients CANNOT access cohort SPARQL endpoints
    p1_tok = _login("p_001", "patient123")
    p1_headers = {"Authorization": f"Bearer {p1_tok}"}
    assert client.get("/api/cohort/kg", headers=p1_headers).status_code == 403
    assert (
        client.post(
            "/api/cohort/sparql",
            headers=p1_headers,
            json={"preset": "forbidden_drugs_cohort"},
        ).status_code
        == 403
    )


def test_shared_ontology_downloads_and_protege_zip_bundle():
    doc_tok = _login("doctor", "doctor123")
    headers = {"Authorization": f"Bearer {doc_tok}"}

    summary_res = client.get("/api/ontology/summary", headers=headers)
    assert summary_res.status_code == 200
    assert summary_res.json()["tbox"]["iri"] == TBOX_IRI

    assert client.get("/api/ontology/tbox", headers=headers).status_code == 200
    assert client.get("/api/ontology/reference", headers=headers).status_code == 200

    # Self-contained offline Protégé 5.0 ZIP bundle
    zip_res = client.get("/api/patients/P_003/export/protege_bundle", headers=headers)
    assert zip_res.status_code == 200
    assert zip_res.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(io.BytesIO(zip_res.content), "r") as zf:
        names = set(zf.namelist())
        assert "diabetes_tbox.owl" in names
        assert "diabetes_reference.owl" in names
        assert "P_003_phkg_inferred.owl" in names
        assert "catalog-v001.xml" in names
        cat_txt = zf.read("catalog-v001.xml").decode("utf-8")
        assert TBOX_IRI in cat_txt
        assert REFERENCE_IRI in cat_txt
