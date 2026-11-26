"""
Layer 2 (Information): HL7 FHIR R5 Standardization
Converts data/raw/CGM_14Day_Continued_Dataset-v2.xlsx (sheet: CGM_Data) into a
validated HL7 FHIR R5 JSON Bundle saved at data/standardized/patient_14day_fhir.json.

Standard Terminology Bindings (per PROJECT_BLUEPRINT.md):
  - Type 2 Diabetes Mellitus : SNOMED CT 44054006
  - Blood Glucose (mg/dL)    : LOINC 14749-6
  - GLYNASE 5mg (Glipizide)  : RxNorm 4821
  - METFORMIN 500mg          : RxNorm 6809
  - VILDA 50mg (Vildagliptin): RxNorm 596554
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import fhir.resources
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
from fhir.resources.patient import Patient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DATA_PATH = PROJECT_ROOT / "data" / "raw" / "CGM_14Day_Continued_Dataset-v2.xlsx"
OUTPUT_FHIR_PATH = PROJECT_ROOT / "data" / "standardized" / "patient_14day_fhir.json"

SHEET_NAME = "CGM_Data"

# FHIR R5 resource IDs must match ^[A-Za-z0-9\-.]{1,64}$ (underscores are disallowed).
# We use "P-14Day" as the FHIR id and preserve the logical identifier "P_14Day" in Patient.identifier.
PATIENT_FHIR_ID = "P-14Day"
PATIENT_LOGICAL_ID = "P_14Day"
PATIENT_REF = {"reference": f"Patient/{PATIENT_FHIR_ID}", "display": PATIENT_LOGICAL_ID}

# Use IST (+05:30) timezone offset for FHIR dateTime compliance
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))

SESSION_MAP = {
    "B": ("B", "Breakfast"),
    "L": ("L", "Lunch"),
    "E": ("E", "Evening Snack"),
    "D": ("D", "Dinner"),
}

NUTRIENT_SPECS = [
    ("Total Energy (Kcal)", "energy", "Total Energy", "208-0", "kcal", "kcal"),
    ("Carbohydrates by difference_g", "carbohydrates", "Carbohydrates", "205-6", "g", "g"),
    ("Protein_g", "protein", "Protein", "203-1", "g", "g"),
    ("Total Fat_g", "fat", "Total Fat", "204-9", "g", "g"),
    ("Total Dietary Fibre_g", "fiber", "Total Dietary Fibre", "291-6", "g", "g"),
]

DRUG_SPECS = [
    {
        "column": "Drug-1 - GLYNASE",
        "slug": "glynase",
        "rxnorm_code": "4821",
        "display": "Glipizide (GLYNASE 5mg - Sulfonylurea)",
        "drug_class": "Sulfonylurea",
    },
    {
        "column": "Drug-2 - METFORMIN",
        "slug": "metformin",
        "rxnorm_code": "6809",
        "display": "Metformin (METFORMIN 500mg - Biguanide)",
        "drug_class": "Biguanide",
    },
    {
        "column": "Drug-3 - VILDA",
        "slug": "vilda",
        "rxnorm_code": "596554",
        "display": "Vildagliptin (VILDA 50mg - DPP-4 Inhibitor)",
        "drug_class": "DPP-4 Inhibitor",
    },
]


def to_fhir_datetime(ts: pd.Timestamp) -> str:
    dt = datetime(ts.year, ts.month, ts.day, ts.hour, ts.minute, ts.second, tzinfo=LOCAL_TZ)
    return dt.isoformat()


def build_patient() -> Patient:
    return Patient(
        id=PATIENT_FHIR_ID,
        active=True,
        identifier=[
            {
                "system": "urn:dikw:diabetes-digital-twin:patient-id",
                "value": PATIENT_LOGICAL_ID,
            }
        ],
    )


def build_t2dm_condition(onset_dt: str) -> Condition:
    return Condition(
        id="cond-t2dm-p-14day",
        clinicalStatus={
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                    "code": "active",
                    "display": "Active",
                }
            ]
        },
        verificationStatus={
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                    "code": "confirmed",
                    "display": "Confirmed",
                }
            ]
        },
        category=[
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/condition-category",
                        "code": "encounter-diagnosis",
                        "display": "Encounter Diagnosis",
                    }
                ]
            }
        ],
        code={
            "coding": [
                {
                    "system": "http://snomed.info/sct",
                    "code": "44054006",
                    "display": "Diabetes mellitus type 2",
                }
            ],
            "text": "Type 2 Diabetes Mellitus",
        },
        subject=PATIENT_REF,
        recordedDate=onset_dt,
    )


def build_cgm_observation(idx: int, dt_iso: str, glucose_val: float) -> Observation:
    return Observation(
        id=f"obs-cgm-{idx:04d}",
        status="final",
        category=[
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                        "code": "laboratory",
                        "display": "Laboratory",
                    }
                ]
            }
        ],
        code={
            "coding": [
                {
                    "system": "http://loinc.org",
                    "code": "14749-6",
                    "display": "Glucose [Mass/volume] in Serum or Plasma",
                }
            ],
            "text": "Historic Blood Glucose (CGM)",
        },
        subject=PATIENT_REF,
        effectiveDateTime=dt_iso,
        valueQuantity={
            "value": round(float(glucose_val), 2),
            "unit": "mg/dL",
            "system": "http://unitsofmeasure.org",
            "code": "mg/dL",
        },
    )


def build_nutrition_intake(meal_idx: int, dt_iso: str, row: pd.Series) -> NutritionIntake:
    session_code = str(row["session"]).strip()
    code_val, label = SESSION_MAP.get(session_code, (session_code, session_code))

    consumed_items: list[NutritionIntakeConsumedItem] = []
    for col, slug, display_name, nutrient_code, unit, ucum_code in NUTRIENT_SPECS:
        val = round(float(row[col]), 4)
        consumed_items.append(
            NutritionIntakeConsumedItem(
                type={
                    "coding": [
                        {
                            "system": "urn:dikw:nutrition:macronutrient-type",
                            "code": slug,
                            "display": display_name,
                        }
                    ],
                    "text": display_name,
                },
                nutritionProduct={
                    "concept": {
                        "coding": [
                            {
                                "system": "urn:dikw:nutrition:usda-nutrient",
                                "code": nutrient_code,
                                "display": display_name,
                            }
                        ],
                        "text": f"{display_name} ({unit})",
                    }
                },
                amount={
                    "value": val,
                    "unit": unit,
                    "system": "http://unitsofmeasure.org",
                    "code": ucum_code,
                },
            )
        )

    return NutritionIntake(
        id=f"nut-meal-{meal_idx:03d}-{code_val.lower()}",
        status="completed",
        code={
            "coding": [
                {
                    "system": "urn:dikw:nutrition:meal-session",
                    "code": code_val,
                    "display": label,
                }
            ],
            "text": f"Meal Session: {label} ({code_val})",
        },
        subject=PATIENT_REF,
        occurrenceDateTime=dt_iso,
        consumedItem=consumed_items,
    )


def build_medication_admin(
    med_idx: int, dt_iso: str, spec: dict[str, str], dose_mg: float
) -> MedicationAdministration:
    return MedicationAdministration(
        id=f"med-{spec['slug']}-{med_idx:03d}",
        status="completed",
        medication={
            "concept": {
                "coding": [
                    {
                        "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                        "code": spec["rxnorm_code"],
                        "display": spec["display"],
                    }
                ],
                "text": spec["display"],
            }
        },
        subject=PATIENT_REF,
        occurenceDateTime=dt_iso,
        dosage=MedicationAdministrationDosage(
            text=f"{dose_mg:g} mg ({spec['drug_class']})",
            dose={
                "value": round(float(dose_mg), 2),
                "unit": "mg",
                "system": "http://unitsofmeasure.org",
                "code": "mg",
            },
        ),
    )


def standardize_to_fhir() -> tuple[Bundle, Counter[str]]:
    if not RAW_DATA_PATH.exists():
        raise FileNotFoundError(f"Raw dataset not found: {RAW_DATA_PATH}")

    df = pd.read_excel(RAW_DATA_PATH, sheet_name=SHEET_NAME)
    df["Parsed_Time"] = pd.to_datetime(df["Time"], format="%Y/%m/%d %H:%M", errors="raise")

    entries: list[BundleEntry] = []
    counts: Counter[str] = Counter()

    def add_resource(res: Any) -> None:
        res_type = res.get_resource_type()
        entries.append(
            BundleEntry(
                fullUrl=f"urn:dikw:fhir:{res_type}:{res.id}",
                resource=res,
            )
        )
        counts[res_type] += 1

    # 1. Patient & Condition
    patient = build_patient()
    add_resource(patient)

    first_dt_iso = to_fhir_datetime(df["Parsed_Time"].iloc[0])
    condition = build_t2dm_condition(first_dt_iso)
    add_resource(condition)

    # 2. CGM Observations, NutritionIntakes, and MedicationAdministrations
    meal_counter = 0
    med_counters = {spec["slug"]: 0 for spec in DRUG_SPECS}

    for row_idx, row in df.iterrows():
        dt_iso = to_fhir_datetime(row["Parsed_Time"])

        # CGM Observation
        if pd.notna(row["Historic Glucose (mg/dL)"]):
            obs = build_cgm_observation(int(row_idx) + 1, dt_iso, float(row["Historic Glucose (mg/dL)"]))
            add_resource(obs)

        # NutritionIntake for meal sessions
        if pd.notna(row["session"]):
            meal_counter += 1
            nut = build_nutrition_intake(meal_counter, dt_iso, row)
            add_resource(nut)

        # MedicationAdministration for non-zero drug doses
        for spec in DRUG_SPECS:
            dose_val = float(row[spec["column"]])
            if dose_val > 0:
                med_counters[spec["slug"]] += 1
                med_admin = build_medication_admin(
                    med_counters[spec["slug"]], dt_iso, spec, dose_val
                )
                add_resource(med_admin)

    bundle = Bundle(
        id="bundle-p-14day-cgm",
        type="collection",
        entry=entries,
    )

    # Serialize and round-trip validate with fhir.resources Pydantic validator
    json_str = bundle.model_dump_json(indent=2, exclude_none=True)
    validated_bundle = Bundle.model_validate_json(json_str)

    OUTPUT_FHIR_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FHIR_PATH.write_text(json_str, encoding="utf-8")

    return validated_bundle, counts


def main() -> None:
    validated_bundle, counts = standardize_to_fhir()
    total_resources = sum(counts.values())
    file_size_mb = OUTPUT_FHIR_PATH.stat().st_size / (1024 * 1024)

    sep = "=" * 72
    sub_sep = "-" * 72
    print(sep)
    print("  LAYER 2 (INFORMATION) — HL7 FHIR R5 STANDARDIZATION SUMMARY")
    print(sep)
    print(f"  fhir.resources Version : {fhir.resources.__version__} (FHIR R5)")
    print(f"  Patient Resource ID    : {PATIENT_FHIR_ID} (Identifier: {PATIENT_LOGICAL_ID})")
    print(f"  Output Bundle Path     : {OUTPUT_FHIR_PATH.relative_to(PROJECT_ROOT)}")
    print(f"  Output File Size       : {file_size_mb:.2f} MB")
    print(f"  Bundle Validation      : PASSED (Bundle.model_validate_json)")
    print(sub_sep)
    print(f"  {'FHIR Resource Type':<36} {'Count':>12}")
    print(f"  {'-'*36} {'-'*12}")
    for res_type in [
        "Patient",
        "Condition",
        "Observation",
        "NutritionIntake",
        "MedicationAdministration",
    ]:
        print(f"  {res_type:<36} {counts.get(res_type, 0):>12,}")
    print(f"  {'-'*36} {'-'*12}")
    print(f"  {'TOTAL BUNDLE ENTRIES':<36} {total_resources:>12,}")
    print(f"  {'VALIDATED ENTRY COUNT':<36} {len(validated_bundle.entry or []):>12,}")
    print(sep)


if __name__ == "__main__":
    main()
