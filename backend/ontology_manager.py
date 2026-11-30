"""
Shared Modular OWL 2 Ontology Manager (TBox + Shared Reference ABox + Patient ABoxes)
====================================================================================
Implements the standard Semantic Web modular ontology architecture:
  1. Single Canonical TBox + SWRL Rules:
       File: ontology/diabetes_tbox.owl
       IRI : http://dikw-diabetes.org/ontology/tbox.owl
  2. Single Canonical Clinical Reference ABox (SNOMED Conditions, RxNorm Drugs, Allergies):
       File: ontology/diabetes_reference.owl
       IRI : http://dikw-diabetes.org/ontology/reference.owl
       owl:imports -> http://dikw-diabetes.org/ontology/tbox.owl
  3. Per-Patient Lightweight ABoxes:
       File: data/workspace/patients/<pid>/phkg_asserted.owl (and phkg_inferred.owl)
       IRI : http://dikw-diabetes.org/patients/<pid>/abox.owl
       owl:imports -> http://dikw-diabetes.org/ontology/reference.owl (transitively imports tbox.owl)

Also generates Protégé 5.0 XML catalogs (catalog-v001.xml) and self-contained Protégé ZIP
bundles so offline Protégé 5.0 resolves all owl:imports cleanly with zero network requests.
"""

from __future__ import annotations

import hashlib
import io
import json
import threading
import zipfile
from pathlib import Path
from typing import Any

from owlready2 import (
    AllDisjoint,
    DataProperty,
    FunctionalProperty,
    Imp,
    ObjectProperty,
    Thing,
    World,
)

from backend.terminology import (
    ALLERGY_REGISTRY,
    CONDITION_REGISTRY,
    DRUG_REGISTRY,
    sanitize_iri,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY_DIR = PROJECT_ROOT / "ontology"
TBOX_OWL_PATH = ONTOLOGY_DIR / "diabetes_tbox.owl"
REFERENCE_OWL_PATH = ONTOLOGY_DIR / "diabetes_reference.owl"
ONTOLOGY_CATALOG_PATH = ONTOLOGY_DIR / "catalog-v001.xml"
ONTOLOGY_MANIFEST_PATH = ONTOLOGY_DIR / "modular_manifest.json"

TBOX_IRI = "http://dikw-diabetes.org/ontology/tbox.owl"
REFERENCE_IRI = "http://dikw-diabetes.org/ontology/reference.owl"
PATIENT_ABOX_IRI_BASE = "http://dikw-diabetes.org/patients"

SCHEMA_VERSION = "2.0.0-modular-tbox"

CLINICAL_SWRL_RULES: list[tuple[str, str]] = [
    (
        "Rule_1_Hyperglycemia",
        "Patient(?p), hasObservation(?p, ?obs), hasGlucoseValue(?obs, ?g), greaterThan(?g, 180.0) -> Hyperglycemic_Episode(?obs)",
    ),
    (
        "Rule_2_Hypoglycemia",
        "Patient(?p), hasObservation(?p, ?obs), hasGlucoseValue(?obs, ?g), lessThan(?g, 70.0) -> Hypoglycemic_Episode(?obs)",
    ),
    (
        "Rule_3A_HighCarb_ForbiddenMeal",
        "Patient(?p), consumedMeal(?p, ?m), hasCarbsGrams(?m, ?c), greaterThan(?c, 75.0) -> High_Carb_Meal(?m), hasForbiddenFood(?p, ?m)",
    ),
    (
        "Rule_3B_LowFiber_CarbRisk",
        "Patient(?p), consumedMeal(?p, ?m), hasCarbsGrams(?m, ?c), greaterThan(?c, 50.0), hasFiberGrams(?m, ?f), lessThan(?f, 8.0) -> Low_Fiber_Risk_Meal(?m)",
    ),
    (
        "Rule_3C_Steroid_HighGI_Spike",
        "Patient(?p), tookDrug(?p, ?st), Corticosteroid(?st), consumedMeal(?p, ?m), High_GI_Meal(?m) -> Steroid_HighGI_Spike_Risk_Patient(?p)",
    ),
    (
        "Rule_4_Sulfonylurea_HypoGuardrail",
        "Patient(?p), tookDrug(?p, ?d), Sulfonylurea(?d), hasObservation(?p, ?obs), Hypoglycemic_Episode(?obs) -> High_Hypoglycemia_Risk_Patient(?p)",
    ),
    (
        "Rule_5A_SevereRenal_eGFR_MetforminBlock",
        "Patient(?p), hasEGFRValue(?p, ?egfr), lessThan(?egfr, 30.0), Biguanide(?d) -> hasForbiddenDrug(?p, ?d)",
    ),
    (
        "Rule_5B_CKD4_MetforminBlock",
        "Patient(?p), hasCondition(?p, ?c), CKD_Stage_4(?c), Biguanide(?d) -> hasForbiddenDrug(?p, ?d)",
    ),
    (
        "Rule_5C_ModerateRenal_MetforminCaution",
        "Patient(?p), hasEGFRValue(?p, ?egfr), greaterThanOrEqual(?egfr, 30.0), lessThan(?egfr, 45.0), Biguanide(?d) -> hasCautionDrug(?p, ?d)",
    ),
    (
        "Rule_6A_Hepatic_ALT_VildaBlock",
        "Patient(?p), hasALTValue(?p, ?alt), greaterThan(?alt, 80.0), DPP4_Inhibitor(?d) -> hasForbiddenDrug(?p, ?d)",
    ),
    (
        "Rule_6B_NAFLD_VildaCaution",
        "Patient(?p), hasCondition(?p, ?c), Hepatic_Disease(?c), DPP4_Inhibitor(?d) -> hasCautionDrug(?p, ?d)",
    ),
    (
        "Rule_7A_MaskedHypo_BetaBlocker",
        "Patient(?p), tookDrug(?p, ?su), Sulfonylurea(?su), tookDrug(?p, ?bb), NonSelective_BetaBlocker(?bb) -> Masked_Hypoglycemia_Risk_Patient(?p)",
    ),
    (
        "Rule_7B_Elderly_RelaxedTarget",
        "Patient(?p), hasAgeYears(?p, ?age), greaterThan(?age, 70.0) -> Elderly_Relaxed_Target_Patient(?p)",
    ),
    (
        "Rule_8A_HeartFailure_TZDBlock",
        "Patient(?p), hasCondition(?p, ?c), Heart_Failure_NYHA_III(?c), Thiazolidinedione(?d) -> hasForbiddenDrug(?p, ?d)",
    ),
    (
        "Rule_8B_Thiazide_Hyperglycemia",
        "Patient(?p), tookDrug(?p, ?th), Thiazide_Diuretic(?th) -> Drug_Induced_Hyperglycemia_Risk_Patient(?p)",
    ),
    (
        "Rule_9_SulfaAllergy_SUBlock",
        "Patient(?p), hasAllergy(?p, ?al), Sulfa_Allergy(?al), Sulfonylurea(?d) -> hasForbiddenDrug(?p, ?d)",
    ),
]

_INIT_LOCK = threading.Lock()


def patient_abox_iri(patient_id: str) -> str:
    pid_iri = sanitize_iri(patient_id)
    return f"{PATIENT_ABOX_IRI_BASE}/{pid_iri}/abox.owl"


def _compute_schema_fingerprint() -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "tbox_iri": TBOX_IRI,
        "reference_iri": REFERENCE_IRI,
        "rules": CLINICAL_SWRL_RULES,
        "conditions": CONDITION_REGISTRY,
        "drugs": DRUG_REGISTRY,
        "allergies": ALLERGY_REGISTRY,
    }
    raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _define_tbox_schema(onto: Any) -> None:
    """Define the canonical OWL 2 T-Box classes, disjointness axioms, properties, and SWRL rules."""
    with onto:
        # ------------------------------------------------------------------
        # Classes
        # ------------------------------------------------------------------
        class Patient(Thing): pass
        class High_Hypoglycemia_Risk_Patient(Patient): pass
        class Masked_Hypoglycemia_Risk_Patient(Patient): pass
        class Elderly_Relaxed_Target_Patient(Patient): pass
        class Steroid_HighGI_Spike_Risk_Patient(Patient): pass
        class Drug_Induced_Hyperglycemia_Risk_Patient(Patient): pass
        class Nocturnal_Hypoglycemia_Risk_Patient(Patient): pass
        class Dawn_Phenomenon_Risk_Patient(Patient): pass

        class Clinical_Event(Thing): pass
        class Observation(Clinical_Event): pass
        class Hyperglycemic_Episode(Observation): pass
        class Hypoglycemic_Episode(Observation): pass

        class Meal(Clinical_Event): pass
        class High_Carb_Meal(Meal): pass
        class Low_Fiber_Risk_Meal(Meal): pass
        class High_GI_Meal(Meal): pass

        class Medication_Event(Clinical_Event): pass
        class Calibration_Residual_Event(Clinical_Event): pass
        class Postprandial_HighCarb_Underestimation(Calibration_Residual_Event): pass
        class LowFiber_RapidAbsorption_Spike(Calibration_Residual_Event): pass
        class Postprandial_Delayed_Absorption(Calibration_Residual_Event): pass
        class Hypoglycemia_Rebound_Overshoot(Calibration_Residual_Event): pass
        class Sulfonylurea_Potency_Overestimation(Calibration_Residual_Event): pass
        class Medication_Potency_Overestimation(Calibration_Residual_Event): pass
        class Unexplained_Latent_Factor_Spike(Calibration_Residual_Event): pass
        class Unexplained_Latent_Factor_Drop(Calibration_Residual_Event): pass

        class Drug(Thing): pass
        class Sulfonylurea(Drug): pass
        class Biguanide(Drug): pass
        class DPP4_Inhibitor(Drug): pass
        class Rapid_Acting_Insulin(Drug): pass
        class Basal_Insulin(Drug): pass
        class Thiazolidinedione(Drug): pass
        class Corticosteroid(Drug): pass
        class Thiazide_Diuretic(Drug): pass
        class NonSelective_BetaBlocker(Drug): pass
        class Antihypertensive(Drug): pass
        class Statin(Drug): pass
        class Thyroid_Hormone(Drug): pass

        class Disease(Thing): pass
        class Type2_Diabetes(Disease): pass
        class Kidney_Disease(Disease): pass
        class CKD_Stage_3b(Kidney_Disease): pass
        class CKD_Stage_4(Kidney_Disease): pass
        class Hepatic_Disease(Disease): pass
        class Cardiovascular_Disease(Disease): pass
        class Heart_Failure_NYHA_III(Cardiovascular_Disease): pass
        class Respiratory_Disease(Disease): pass
        class Endocrine_Disease(Disease): pass
        class Metabolic_Disease(Disease): pass
        class Sleep_Disorder(Disease): pass
        class Neuropathy(Disease): pass

        class Allergy_Or_Restriction(Thing): pass
        class Sulfa_Allergy(Allergy_Or_Restriction): pass
        class Lactose_Intolerant(Allergy_Or_Restriction): pass
        class Nut_Allergy(Allergy_Or_Restriction): pass
        class Low_Potassium_Restriction(Allergy_Or_Restriction): pass
        class Low_Sodium_Restriction(Allergy_Or_Restriction): pass

        AllDisjoint([Patient, Clinical_Event, Drug, Disease, Allergy_Or_Restriction])
        AllDisjoint([Observation, Meal, Medication_Event, Calibration_Residual_Event])
        AllDisjoint([
            Sulfonylurea, Biguanide, DPP4_Inhibitor, Rapid_Acting_Insulin,
            Basal_Insulin, Thiazolidinedione, Corticosteroid, Thiazide_Diuretic,
            NonSelective_BetaBlocker, Antihypertensive, Statin, Thyroid_Hormone,
        ])

        # ------------------------------------------------------------------
        # Object Properties
        # ------------------------------------------------------------------
        class hasObservation(ObjectProperty):
            domain = [Patient]
            range = [Observation]

        class isObservationOf(ObjectProperty):
            domain = [Observation]
            range = [Patient]
            inverse_property = hasObservation

        class consumedMeal(ObjectProperty):
            domain = [Patient]
            range = [Meal]

        class tookDrug(ObjectProperty):
            domain = [Patient]
            range = [Drug]

        class hadMedicationEvent(ObjectProperty):
            domain = [Patient]
            range = [Medication_Event]

        class administeredDrug(ObjectProperty, FunctionalProperty):
            domain = [Medication_Event]
            range = [Drug]

        class hasCondition(ObjectProperty):
            domain = [Patient]
            range = [Disease]

        class hasAllergy(ObjectProperty):
            domain = [Patient]
            range = [Allergy_Or_Restriction]

        class hasForbiddenFood(ObjectProperty):
            domain = [Patient]
            range = [Meal]

        class hasForbiddenDrug(ObjectProperty):
            domain = [Patient]
            range = [Drug]

        class hasCautionDrug(ObjectProperty):
            domain = [Patient]
            range = [Drug]

        class hasCalibrationEvent(ObjectProperty):
            domain = [Patient]
            range = [Calibration_Residual_Event]

        class precededByMeal(ObjectProperty):
            domain = [Calibration_Residual_Event]
            range = [Meal]

        class precededByMedEvent(ObjectProperty):
            domain = [Calibration_Residual_Event]
            range = [Medication_Event]

        class precededByObservation(ObjectProperty):
            domain = [Calibration_Residual_Event]
            range = [Observation]

        # ------------------------------------------------------------------
        # Functional Data Properties
        # ------------------------------------------------------------------
        class hasAgeYears(DataProperty, FunctionalProperty):
            domain = [Patient]; range = [float]

        class hasBMI(DataProperty, FunctionalProperty):
            domain = [Patient]; range = [float]

        class hasHbA1cValue(DataProperty, FunctionalProperty):
            domain = [Patient]; range = [float]

        class hasEGFRValue(DataProperty, FunctionalProperty):
            domain = [Patient]; range = [float]

        class hasALTValue(DataProperty, FunctionalProperty):
            domain = [Patient]; range = [float]

        class hasSleepHours(DataProperty, FunctionalProperty):
            domain = [Patient]; range = [float]

        class hasGlucoseValue(DataProperty, FunctionalProperty):
            domain = [Observation]; range = [float]

        class hasStepCount15Min(DataProperty, FunctionalProperty):
            domain = [Observation]; range = [float]

        class hasTimestamp(DataProperty, FunctionalProperty):
            domain = [Clinical_Event]; range = [str]

        class hasCarbsGrams(DataProperty, FunctionalProperty):
            domain = [Meal]; range = [float]

        class hasProteinGrams(DataProperty, FunctionalProperty):
            domain = [Meal]; range = [float]

        class hasFatGrams(DataProperty, FunctionalProperty):
            domain = [Meal]; range = [float]

        class hasFiberGrams(DataProperty, FunctionalProperty):
            domain = [Meal]; range = [float]

        class hasEnergyKcal(DataProperty, FunctionalProperty):
            domain = [Meal]; range = [float]

        class hasMealSession(DataProperty, FunctionalProperty):
            domain = [Meal]; range = [str]

        class hasGICategory(DataProperty, FunctionalProperty):
            domain = [Meal]; range = [str]

        class hasDoseMg(DataProperty, FunctionalProperty):
            domain = [Drug]; range = [float]

        class hasAdminDoseMg(DataProperty, FunctionalProperty):
            domain = [Medication_Event]; range = [float]

        class hasPredictedGlucose(DataProperty, FunctionalProperty):
            domain = [Calibration_Residual_Event]; range = [float]

        class hasActualGlucose(DataProperty, FunctionalProperty):
            domain = [Calibration_Residual_Event]; range = [float]

        class hasResidualError(DataProperty, FunctionalProperty):
            domain = [Calibration_Residual_Event]; range = [float]

        class hasDiagnosedFactor(DataProperty, FunctionalProperty):
            domain = [Calibration_Residual_Event]; range = [str]

        class hasLoggedCausalContext(DataProperty, FunctionalProperty):
            domain = [Calibration_Residual_Event]; range = [bool]

        # ------------------------------------------------------------------
        # Canonical Clinical SWRL Safety Rules (stored ONCE in the TBox)
        # ------------------------------------------------------------------
        for rname, rstr in CLINICAL_SWRL_RULES:
            rule = Imp(rname)
            rule.set_as_rule(rstr)


def render_protege_catalog_xml(tbox_uri: str, reference_uri: str) -> str:
    """Render a Protégé 5.0 XML Catalog mapping logical ontology IRIs to local file paths."""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
        '<catalog prefer="public" xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">\n'
        f'    <uri name="{TBOX_IRI}" uri="{tbox_uri}"/>\n'
        f'    <uri name="{REFERENCE_IRI}" uri="{reference_uri}"/>\n'
        "</catalog>\n"
    )


def write_protege_catalog(target_dir: Path, tbox_uri: str, reference_uri: str) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    catalog_path = target_dir / "catalog-v001.xml"
    catalog_path.write_text(
        render_protege_catalog_xml(tbox_uri=tbox_uri, reference_uri=reference_uri),
        encoding="utf-8",
    )
    return catalog_path


def write_patient_protege_catalog(patient_dir: Path) -> Path:
    """Write a catalog-v001.xml inside a patient directory pointing to shared ontology/ files."""
    rel_ontology = Path("../../../../ontology")
    try:
        rel_path = ONTOLOGY_DIR.relative_to(patient_dir)
        tbox_rel = (rel_path / TBOX_OWL_PATH.name).as_posix()
        ref_rel = (rel_path / REFERENCE_OWL_PATH.name).as_posix()
    except ValueError:
        import os

        tbox_rel = Path(os.path.relpath(TBOX_OWL_PATH, patient_dir)).as_posix()
        ref_rel = Path(os.path.relpath(REFERENCE_OWL_PATH, patient_dir)).as_posix()
    _ = rel_ontology
    return write_protege_catalog(patient_dir, tbox_uri=tbox_rel, reference_uri=ref_rel)


def _build_tbox_and_reference_files() -> dict[str, Any]:
    """Build ontology/diabetes_tbox.owl, ontology/diabetes_reference.owl, and catalog-v001.xml."""
    ONTOLOGY_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Build Shared TBox (+ SWRL Rules)
    w_tbox = World()
    tbox_onto = w_tbox.get_ontology(TBOX_IRI)
    _define_tbox_schema(tbox_onto)
    tbox_onto.save(file=str(TBOX_OWL_PATH), format="rdfxml")

    tbox_classes = list(tbox_onto.classes())
    tbox_obj_props = list(tbox_onto.object_properties())
    tbox_data_props = list(tbox_onto.data_properties())

    # 2. Build Shared Reference ABox (importing TBox by canonical IRI)
    w_ref = World()
    with TBOX_OWL_PATH.open("rb") as f:
        tbox_loaded = w_ref.get_ontology(TBOX_IRI).load(fileobj=f)

    ref_onto = w_ref.get_ontology(REFERENCE_IRI)
    ref_onto.imported_ontologies.append(tbox_loaded)

    with ref_onto:
        # Canonical Conditions (SNOMED CT)
        for ck, meta in CONDITION_REGISTRY.items():
            cls_obj = getattr(tbox_loaded, meta["owl_class"], tbox_loaded.Disease)
            c_ind = cls_obj(f"Cond_{sanitize_iri(ck)}")
            c_ind.label = [f"SNOMED:{meta['snomed']} | {meta['display']}"]

        # Canonical Allergies & Dietary Restrictions (SNOMED CT)
        for ak, meta in ALLERGY_REGISTRY.items():
            cls_obj = getattr(tbox_loaded, meta["owl_class"], tbox_loaded.Allergy_Or_Restriction)
            a_ind = cls_obj(f"Allergy_{sanitize_iri(ak)}")
            a_ind.label = [f"SNOMED:{meta['snomed']} | {meta['display']}"]

        # Canonical Drug Catalog (RxNorm) — canonical unit/default strength only;
        # patient-specific doses live on Medication_Event.hasAdminDoseMg
        for dk, meta in DRUG_REGISTRY.items():
            cls_obj = getattr(tbox_loaded, meta["owl_class"], tbox_loaded.Drug)
            d_ind = cls_obj(meta["iri_name"])
            d_ind.hasDoseMg = float(meta["default_dose"])
            d_ind.label = [f"RxNorm:{meta['rxnorm']} | {meta['display']}"]

    ref_onto.save(file=str(REFERENCE_OWL_PATH), format="rdfxml")

    # 3. Write Protégé 5.0 XML Catalog in ontology/
    write_protege_catalog(
        ONTOLOGY_DIR,
        tbox_uri=TBOX_OWL_PATH.name,
        reference_uri=REFERENCE_OWL_PATH.name,
    )

    ref_individuals = [i for i in ref_onto.individuals() if not isinstance(i, Imp)]
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "fingerprint": _compute_schema_fingerprint(),
        "architecture": "modular_shared_tbox_reference_patient_abox",
        "tbox": {
            "iri": TBOX_IRI,
            "file": str(TBOX_OWL_PATH.relative_to(PROJECT_ROOT)).replace("\\", "/"),
            "file_size_kb": round(TBOX_OWL_PATH.stat().st_size / 1024.0, 2),
            "classes_count": len(tbox_classes),
            "object_properties_count": len(tbox_obj_props),
            "data_properties_count": len(tbox_data_props),
            "swrl_rules_count": len(CLINICAL_SWRL_RULES),
        },
        "reference_abox": {
            "iri": REFERENCE_IRI,
            "imports": [TBOX_IRI],
            "file": str(REFERENCE_OWL_PATH.relative_to(PROJECT_ROOT)).replace("\\", "/"),
            "file_size_kb": round(REFERENCE_OWL_PATH.stat().st_size / 1024.0, 2),
            "individuals_count": len(ref_individuals),
            "conditions_count": len(CONDITION_REGISTRY),
            "allergies_count": len(ALLERGY_REGISTRY),
            "drugs_count": len(DRUG_REGISTRY),
        },
        "protege_catalog": str(ONTOLOGY_CATALOG_PATH.relative_to(PROJECT_ROOT)).replace("\\", "/"),
    }
    ONTOLOGY_MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def ensure_shared_ontologies(force: bool = False) -> dict[str, Any]:
    """
    Thread-safely ensure the shared TBox, Reference ABox, and Protégé catalog exist
    and match the current schema fingerprint.
    """
    with _INIT_LOCK:
        expected_fp = _compute_schema_fingerprint()
        if (
            not force
            and TBOX_OWL_PATH.exists()
            and REFERENCE_OWL_PATH.exists()
            and ONTOLOGY_CATALOG_PATH.exists()
            and ONTOLOGY_MANIFEST_PATH.exists()
        ):
            try:
                manifest = json.loads(ONTOLOGY_MANIFEST_PATH.read_text(encoding="utf-8"))
                if manifest.get("fingerprint") == expected_fp:
                    return manifest
            except Exception:
                pass
        return _build_tbox_and_reference_files()


def create_patient_abox_context(patient_id: str) -> tuple[World, Any, Any, Any, dict[str, Any]]:
    """
    Create an isolated owlready2 World preloaded with the single canonical TBox and
    Reference ABox, plus a fresh Patient ABox ontology that `owl:imports` reference.owl.

    Returns:
        (world, tbox_onto, ref_onto, abox_onto, shared_manifest)
    """
    manifest = ensure_shared_ontologies()
    world = World()
    with TBOX_OWL_PATH.open("rb") as f_tbox:
        tbox_onto = world.get_ontology(TBOX_IRI).load(fileobj=f_tbox)
    with REFERENCE_OWL_PATH.open("rb") as f_ref:
        ref_onto = world.get_ontology(REFERENCE_IRI).load(fileobj=f_ref)

    abox_onto = world.get_ontology(patient_abox_iri(patient_id))
    abox_onto.imported_ontologies.append(ref_onto)
    return world, tbox_onto, ref_onto, abox_onto, manifest


def build_protege_zip_bundle(
    patient_id: str,
    patient_dir: Path,
    variant: str = "inferred",
) -> bytes:
    """
    Package a self-contained, offline-ready Protégé 5.0 ZIP archive containing:
      - diabetes_tbox.owl
      - diabetes_reference.owl
      - <patient_id>_phkg_<variant>.owl
      - catalog-v001.xml (flat local IRI resolution)
    """
    ensure_shared_ontologies()
    abox_file = patient_dir / ("phkg_inferred.owl" if variant == "inferred" else "phkg_asserted.owl")
    if not abox_file.exists():
        raise FileNotFoundError(f"Patient ABox OWL file not found: {abox_file}")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(TBOX_OWL_PATH, arcname=TBOX_OWL_PATH.name)
        zf.write(REFERENCE_OWL_PATH, arcname=REFERENCE_OWL_PATH.name)
        zf.write(abox_file, arcname=f"{patient_id}_phkg_{variant}.owl")
        zf.writestr(
            "catalog-v001.xml",
            render_protege_catalog_xml(
                tbox_uri=TBOX_OWL_PATH.name,
                reference_uri=REFERENCE_OWL_PATH.name,
            ),
        )
        zf.writestr(
            "README_PROTEGE.txt",
            (
                f"DIKW Modular Diabetes PHKG Bundle for {patient_id}\n"
                "====================================================\n"
                "1. Extract all files into a single folder.\n"
                f"2. Open '{patient_id}_phkg_{variant}.owl' in Protege 5.0+.\n"
                "3. Protege will automatically use catalog-v001.xml to resolve:\n"
                f"   - {REFERENCE_IRI} -> {REFERENCE_OWL_PATH.name}\n"
                f"   - {TBOX_IRI} -> {TBOX_OWL_PATH.name}\n"
                "4. All 16 SWRL rules and shared RxNorm/SNOMED entities load offline.\n"
            ),
        )
    return buf.getvalue()
