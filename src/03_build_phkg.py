"""
Layer 3 (Knowledge): Personal Health Knowledge Graph (PHKG) Construction
Reads the Layer 2 HL7 FHIR R5 bundle (data/standardized/patient_14day_fhir.json)
and constructs an OWL 2 ontology (IRI: http://dikw-diabetes.org/phkg.owl) using
owlready2, saved in Protégé 5.0-compatible RDF/XML format at:
  ontology/diabetes_phkg_asserted.owl
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from owlready2 import (
    AllDisjoint,
    DataProperty,
    FunctionalProperty,
    ObjectProperty,
    Thing,
    World,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FHIR_BUNDLE_PATH = PROJECT_ROOT / "data" / "standardized" / "patient_14day_fhir.json"
OUTPUT_OWL_PATH = PROJECT_ROOT / "ontology" / "diabetes_phkg_asserted.owl"
ONTOLOGY_IRI = "http://dikw-diabetes.org/phkg.owl"

DRUG_METADATA = {
    "4821": {
        "iri_name": "Glynase_5mg",
        "class_name": "Sulfonylurea",
        "dose_mg": 5.0,
        "label": "RxNorm:4821 | Glipizide 5mg (GLYNASE - Sulfonylurea)",
    },
    "6809": {
        "iri_name": "Metformin_500mg",
        "class_name": "Biguanide",
        "dose_mg": 500.0,
        "label": "RxNorm:6809 | Metformin 500mg (METFORMIN - Biguanide)",
    },
    "596554": {
        "iri_name": "Vildagliptin_50mg",
        "class_name": "DPP4_Inhibitor",
        "dose_mg": 50.0,
        "label": "RxNorm:596554 | Vildagliptin 50mg (VILDA - DPP-4 Inhibitor)",
    },
}


def load_fhir_bundle(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"FHIR bundle not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def build_phkg() -> dict[str, Any]:
    bundle = load_fhir_bundle(FHIR_BUNDLE_PATH)
    entries = bundle.get("entry", [])

    world = World()
    onto = world.get_ontology(ONTOLOGY_IRI)

    with onto:
        # ------------------------------------------------------------------
        # T-Box: Classes
        # ------------------------------------------------------------------
        class Patient(Thing):
            pass

        class High_Hypoglycemia_Risk_Patient(Patient):
            pass

        class Observation(Thing):
            pass

        class Hyperglycemic_Episode(Observation):
            pass

        class Hypoglycemic_Episode(Observation):
            pass

        class Meal(Thing):
            pass

        class High_Carb_Meal(Meal):
            pass

        class Low_Fiber_Risk_Meal(Meal):
            pass

        class Drug(Thing):
            pass

        class Sulfonylurea(Drug):
            pass

        class Biguanide(Drug):
            pass

        class DPP4_Inhibitor(Drug):
            pass

        class Disease(Thing):
            pass

        class Type2_Diabetes(Disease):
            pass

        class Kidney_Disease(Disease):
            pass

        # Disjointness axioms
        AllDisjoint([Sulfonylurea, Biguanide, DPP4_Inhibitor])
        AllDisjoint([Patient, Observation, Meal, Drug, Disease])

        # ------------------------------------------------------------------
        # T-Box: Object Properties (explicit domains, ranges, and inverse)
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

        class hasCondition(ObjectProperty):
            domain = [Patient]
            range = [Disease]

        class hasForbiddenFood(ObjectProperty):
            domain = [Patient]
            range = [Meal]

        class hasForbiddenDrug(ObjectProperty):
            domain = [Patient]
            range = [Drug]

        # ------------------------------------------------------------------
        # T-Box: Functional Data Properties (explicit domains and ranges)
        # ------------------------------------------------------------------
        class hasGlucoseValue(DataProperty, FunctionalProperty):
            domain = [Observation]
            range = [float]

        class hasTimestamp(DataProperty, FunctionalProperty):
            domain = [Observation]
            range = [str]

        class hasCarbsGrams(DataProperty, FunctionalProperty):
            domain = [Meal]
            range = [float]

        class hasFiberGrams(DataProperty, FunctionalProperty):
            domain = [Meal]
            range = [float]

        class hasEnergyKcal(DataProperty, FunctionalProperty):
            domain = [Meal]
            range = [float]

        class hasDoseMg(DataProperty, FunctionalProperty):
            domain = [Drug]
            range = [float]

        # ------------------------------------------------------------------
        # A-Box: Populate from Layer 2 HL7 FHIR R5 Bundle
        # ------------------------------------------------------------------
        drug_class_map = {
            "Sulfonylurea": Sulfonylurea,
            "Biguanide": Biguanide,
            "DPP4_Inhibitor": DPP4_Inhibitor,
        }

        patient_id = "P_14Day"
        for entry in entries:
            res = entry.get("resource", {})
            if res.get("resourceType") == "Patient":
                identifiers = res.get("identifier", [])
                if identifiers and identifiers[0].get("value"):
                    patient_id = identifiers[0]["value"]
                break

        patient_ind = Patient(patient_id)
        patient_ind.label = [f"Patient {patient_id} | 14-Day CGM Digital Twin"]

        # Condition: Type 2 Diabetes Mellitus
        t2dm_ind = Type2_Diabetes("Type2_Diabetes_Mellitus")
        t2dm_ind.label = ["SNOMED:44054006 | Type 2 Diabetes Mellitus"]
        patient_ind.hasCondition.append(t2dm_ind)

        obs_count = 0
        meal_count = 0
        seen_rxnorm_codes: set[str] = set()
        drug_admin_counts: dict[str, int] = {}

        for entry in entries:
            res = entry.get("resource", {})
            res_type = res.get("resourceType")

            if res_type == "Observation":
                obs_count += 1
                glucose_val = float(res["valueQuantity"]["value"])
                ts = str(res["effectiveDateTime"])

                obs_ind = Observation(f"Obs_{obs_count:04d}")
                obs_ind.hasGlucoseValue = glucose_val
                obs_ind.hasTimestamp = ts
                obs_ind.label = [f"LOINC:14749-6 | Glucose {glucose_val:.1f} mg/dL | {ts}"]
                patient_ind.hasObservation.append(obs_ind)

            elif res_type == "NutritionIntake":
                meal_count += 1
                session_coding = res.get("code", {}).get("coding", [{}])[0]
                session_code = session_coding.get("code", "M")
                session_display = session_coding.get("display", "Meal")
                ts = str(res.get("occurrenceDateTime", ""))

                nutrients: dict[str, float] = {}
                for item in res.get("consumedItem", []):
                    item_code = item.get("type", {}).get("coding", [{}])[0].get("code", "")
                    amount_val = float(item.get("amount", {}).get("value", 0.0))
                    nutrients[item_code] = amount_val

                meal_ind = Meal(f"Meal_{meal_count:02d}")
                meal_ind.hasCarbsGrams = float(nutrients.get("carbohydrates", 0.0))
                meal_ind.hasFiberGrams = float(nutrients.get("fiber", 0.0))
                meal_ind.hasEnergyKcal = float(nutrients.get("energy", 0.0))
                meal_ind.label = [f"Session:{session_code} ({session_display}) | {ts}"]
                patient_ind.consumedMeal.append(meal_ind)

            elif res_type == "MedicationAdministration":
                rxnorm_code = (
                    res.get("medication", {})
                    .get("concept", {})
                    .get("coding", [{}])[0]
                    .get("code", "")
                )
                if rxnorm_code in DRUG_METADATA:
                    seen_rxnorm_codes.add(rxnorm_code)
                    drug_admin_counts[rxnorm_code] = drug_admin_counts.get(rxnorm_code, 0) + 1

        # Create Drug instances and link to patient via tookDrug
        created_drugs: list[str] = []
        for rxnorm_code in ["4821", "6809", "596554"]:
            if rxnorm_code in seen_rxnorm_codes:
                meta = DRUG_METADATA[rxnorm_code]
                drug_cls = drug_class_map[meta["class_name"]]
                drug_ind = drug_cls(meta["iri_name"])
                drug_ind.hasDoseMg = float(meta["dose_mg"])
                drug_ind.label = [meta["label"]]
                patient_ind.tookDrug.append(drug_ind)
                created_drugs.append(meta["iri_name"])

    OUTPUT_OWL_PATH.parent.mkdir(parents=True, exist_ok=True)
    onto.save(file=str(OUTPUT_OWL_PATH), format="rdfxml")

    classes = list(onto.classes())
    obj_props = list(onto.object_properties())
    data_props = list(onto.data_properties())
    individuals = list(onto.individuals())

    return {
        "ontology_iri": ONTOLOGY_IRI,
        "output_path": str(OUTPUT_OWL_PATH.relative_to(PROJECT_ROOT)),
        "file_size_kb": round(OUTPUT_OWL_PATH.stat().st_size / 1024.0, 2),
        "classes_count": len(classes),
        "classes": [c.name for c in classes],
        "object_properties_count": len(obj_props),
        "object_properties": [p.name for p in obj_props],
        "data_properties_count": len(data_props),
        "data_properties": [p.name for p in data_props],
        "individuals_total": len(individuals),
        "breakdown": {
            "Patient": 1,
            "Disease": 1,
            "Observation": obs_count,
            "Meal": meal_count,
            "Drug": len(created_drugs),
        },
        "drugs_linked": created_drugs,
        "fhir_drug_administrations_seen": drug_admin_counts,
    }


def main() -> None:
    stats = build_phkg()
    sep = "=" * 72
    sub_sep = "-" * 72
    print(sep)
    print("  LAYER 3 (KNOWLEDGE) — PHKG OWL 2 CONSTRUCTION SUMMARY")
    print(sep)
    print(f"  Ontology IRI       : {stats['ontology_iri']}")
    print(f"  Output OWL File    : {stats['output_path']} ({stats['file_size_kb']} KB, RDF/XML)")
    print(sub_sep)
    print(f"  Classes ({stats['classes_count']:>2})        : {', '.join(stats['classes'])}")
    print(f"  Object Props ({stats['object_properties_count']:>2})   : {', '.join(stats['object_properties'])}")
    print(f"  Data Props ({stats['data_properties_count']:>2})     : {', '.join(stats['data_properties'])}")
    print(sub_sep)
    print("  A-BOX INDIVIDUALS CREATED")
    print(sub_sep)
    for k, v in stats["breakdown"].items():
        print(f"  {k:<24} : {v:>6,}")
    print(f"  {'-'*24}   {'-'*6}")
    print(f"  {'TOTAL INDIVIDUALS':<24} : {stats['individuals_total']:>6,}")
    print(f"  Linked Drugs             : {', '.join(stats['drugs_linked'])}")
    print(sep)


if __name__ == "__main__":
    main()
