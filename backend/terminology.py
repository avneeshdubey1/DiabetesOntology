"""
Layer 2 & Layer 3 Semantic Terminology Registry
HL7 FHIR R5 + SNOMED CT + RxNorm + LOINC + FoodOn mappings aligned with
Ontology_Code_Dictionary and extensible to newly uploaded patient datasets.
"""

from __future__ import annotations

import re
from typing import Any

# LOINC codes for labs, vitals, CGM, and physical activity
LOINC_CODES: dict[str, dict[str, str]] = {
    "bmi": {"code": "39156-5", "display": "Body mass index (BMI) [Ratio]", "unit": "kg/m2"},
    "waist": {"code": "8280-0", "display": "Waist Circumference at umbilicus", "unit": "cm"},
    "hba1c": {"code": "4548-4", "display": "Hemoglobin A1c/Hemoglobin.total in Blood", "unit": "%"},
    "fasting_glucose": {"code": "1558-6", "display": "Fasting glucose [Mass/volume] in Serum or Plasma", "unit": "mg/dL"},
    "egfr": {"code": "33914-3", "display": "Glomerular filtration rate/1.73 sq M.predicted", "unit": "mL/min/1.73m2"},
    "creatinine": {"code": "2160-0", "display": "Creatinine [Mass/volume] in Serum or Plasma", "unit": "mg/dL"},
    "alt": {"code": "1742-6", "display": "Alanine aminotransferase [Enzymatic activity/volume]", "unit": "U/L"},
    "sbp": {"code": "8480-6", "display": "Systolic blood pressure", "unit": "mmHg"},
    "dbp": {"code": "8462-4", "display": "Diastolic blood pressure", "unit": "mmHg"},
    "body_temperature": {"code": "8310-5", "display": "Body temperature", "unit": "Cel"},
    "spo2": {"code": "59408-5", "display": "Oxygen saturation in Arterial blood by Pulse oximetry", "unit": "%"},
    "ldl": {"code": "2089-1", "display": "Cholesterol in LDL [Mass/volume]", "unit": "mg/dL"},
    "triglycerides": {"code": "2571-8", "display": "Triglyceride [Mass/volume]", "unit": "mg/dL"},
    "cgm_glucose": {"code": "14749-6", "display": "Glucose [Mass/volume] in Serum or Plasma (CGM)", "unit": "mg/dL"},
    "steps_15m": {"code": "41950-7", "display": "Number of steps in 15 minute window", "unit": "steps"},
}

# SNOMED CT condition definitions and OWL T-Box class mapping
CONDITION_REGISTRY: dict[str, dict[str, str]] = {
    "Type2_Diabetes": {
        "snomed": "44054006",
        "display": "Type 2 Diabetes Mellitus",
        "owl_class": "Type2_Diabetes",
        "organ": "pancreas",
    },
    "CKD_Stage_3b": {
        "snomed": "700379002",
        "display": "Chronic Kidney Disease Stage 3b",
        "owl_class": "CKD_Stage_3b",
        "organ": "kidneys",
    },
    "CKD_Stage_4": {
        "snomed": "431857002",
        "display": "Chronic Kidney Disease Stage 4",
        "owl_class": "CKD_Stage_4",
        "organ": "kidneys",
    },
    "Kidney_Disease": {
        "snomed": "236423003",
        "display": "Renal Impairment / Kidney Disease",
        "owl_class": "Kidney_Disease",
        "organ": "kidneys",
    },
    "Heart_Failure_NYHA_III": {
        "snomed": "84114007",
        "display": "Heart Failure (NYHA Class III)",
        "owl_class": "Heart_Failure_NYHA_III",
        "organ": "heart",
    },
    "NAFLD_Hepatic_Impairment": {
        "snomed": "197315008",
        "display": "NAFLD / Hepatic Impairment",
        "owl_class": "Hepatic_Disease",
        "organ": "liver",
    },
    "Asthma": {
        "snomed": "195967001",
        "display": "Asthma",
        "owl_class": "Respiratory_Disease",
        "organ": "lungs",
    },
    "PCOS": {
        "snomed": "237055002",
        "display": "Polycystic Ovary Syndrome (PCOS)",
        "owl_class": "Endocrine_Disease",
        "organ": "pancreas",
    },
    "Hypothyroidism": {
        "snomed": "40930008",
        "display": "Hypothyroidism",
        "owl_class": "Endocrine_Disease",
        "organ": "pancreas",
    },
    "Obstructive_Sleep_Apnea": {
        "snomed": "78275009",
        "display": "Obstructive Sleep Apnea (OSA)",
        "owl_class": "Sleep_Disorder",
        "organ": "brain",
    },
    "Hypertension": {
        "snomed": "38341003",
        "display": "Hypertension",
        "owl_class": "Cardiovascular_Disease",
        "organ": "heart",
    },
    "Dyslipidemia": {
        "snomed": "370992007",
        "display": "Dyslipidemia",
        "owl_class": "Metabolic_Disease",
        "organ": "heart",
    },
    "Coronary_Artery_Disease": {
        "snomed": "53741008",
        "display": "Coronary Artery Disease",
        "owl_class": "Cardiovascular_Disease",
        "organ": "heart",
    },
    "Diabetic_Neuropathy": {
        "snomed": "230572002",
        "display": "Diabetic Neuropathy",
        "owl_class": "Neuropathy",
        "organ": "brain",
    },
}

# RxNorm medication catalog (diabetes + non-diabetes interacting drugs)
DRUG_REGISTRY: dict[str, dict[str, Any]] = {
    "Glynase": {
        "iri_name": "Glynase_5mg",
        "rxnorm": "4821",
        "display": "Glipizide (Glynase 5mg)",
        "owl_class": "Sulfonylurea",
        "default_dose": 5.0,
        "unit": "mg",
        "column": "Drug-1 - GLYNASE",
        "category": "Antidiabetic (Sulfonylurea)",
    },
    "Metformin": {
        "iri_name": "Metformin_500mg",
        "rxnorm": "6809",
        "display": "Metformin (500mg)",
        "owl_class": "Biguanide",
        "default_dose": 500.0,
        "unit": "mg",
        "column": "Drug-2 - METFORMIN",
        "category": "Antidiabetic (Biguanide)",
    },
    "Vildagliptin": {
        "iri_name": "Vildagliptin_50mg",
        "rxnorm": "596554",
        "display": "Vildagliptin (Vilda 50mg)",
        "owl_class": "DPP4_Inhibitor",
        "default_dose": 50.0,
        "unit": "mg",
        "column": "Drug-3 - VILDA",
        "category": "Antidiabetic (DPP-4 Inhibitor)",
    },
    "Insulin_Lispro": {
        "iri_name": "Insulin_Lispro",
        "rxnorm": "86009",
        "display": "Insulin Lispro (Rapid-Acting)",
        "owl_class": "Rapid_Acting_Insulin",
        "default_dose": 6.0,
        "unit": "U",
        "column": "Insulin_Units",
        "category": "Insulin (Prandial Bolus)",
    },
    "Insulin_Glargine": {
        "iri_name": "Insulin_Glargine",
        "rxnorm": "274783",
        "display": "Insulin Glargine (Basal)",
        "owl_class": "Basal_Insulin",
        "default_dose": 14.0,
        "unit": "U",
        "column": "Insulin_Units",
        "category": "Insulin (Basal)",
    },
    "Pioglitazone": {
        "iri_name": "Pioglitazone_15mg",
        "rxnorm": "33738",
        "display": "Pioglitazone (TZD 15mg)",
        "owl_class": "Thiazolidinedione",
        "default_dose": 15.0,
        "unit": "mg",
        "column": None,
        "category": "Antidiabetic (TZD)",
    },
    "Prednisone": {
        "iri_name": "Prednisone_10mg",
        "rxnorm": "8640",
        "display": "Prednisone (Corticosteroid)",
        "owl_class": "Corticosteroid",
        "default_dose": 10.0,
        "unit": "mg",
        "column": "Other_Med_Dose_mg",
        "category": "Glucose-Affecting (Steroid)",
    },
    "Hydrochlorothiazide": {
        "iri_name": "Hydrochlorothiazide_25mg",
        "rxnorm": "5487",
        "display": "Hydrochlorothiazide (Thiazide Diuretic)",
        "owl_class": "Thiazide_Diuretic",
        "default_dose": 25.0,
        "unit": "mg",
        "column": "Other_Med_Dose_mg",
        "category": "Glucose-Affecting (Thiazide)",
    },
    "Propranolol": {
        "iri_name": "Propranolol_40mg",
        "rxnorm": "8787",
        "display": "Propranolol (Non-Selective Beta-Blocker)",
        "owl_class": "NonSelective_BetaBlocker",
        "default_dose": 40.0,
        "unit": "mg",
        "column": "Other_Med_Dose_mg",
        "category": "Cardiovascular (Beta-Blocker)",
    },
    "Amlodipine": {
        "iri_name": "Amlodipine_5mg",
        "rxnorm": "17767",
        "display": "Amlodipine 5mg",
        "owl_class": "Antihypertensive",
        "default_dose": 5.0,
        "unit": "mg",
        "column": "Other_Med_Dose_mg",
        "category": "Cardiovascular (CCB)",
    },
    "Telmisartan": {
        "iri_name": "Telmisartan_40mg",
        "rxnorm": "73494",
        "display": "Telmisartan 40mg",
        "owl_class": "Antihypertensive",
        "default_dose": 40.0,
        "unit": "mg",
        "column": "Other_Med_Dose_mg",
        "category": "Cardiovascular (ARB)",
    },
    "Atorvastatin": {
        "iri_name": "Atorvastatin_20mg",
        "rxnorm": "83367",
        "display": "Atorvastatin",
        "owl_class": "Statin",
        "default_dose": 20.0,
        "unit": "mg",
        "column": "Other_Med_Dose_mg",
        "category": "Lipid-Lowering (Statin)",
    },
    "Levothyroxine": {
        "iri_name": "Levothyroxine_50mcg",
        "rxnorm": "10582",
        "display": "Levothyroxine",
        "owl_class": "Thyroid_Hormone",
        "default_dose": 0.05,
        "unit": "mg",
        "column": "Other_Med_Dose_mg",
        "category": "Endocrine (Thyroid)",
    },
}

ALLERGY_REGISTRY: dict[str, dict[str, str]] = {
    "Sulfa_Allergy": {
        "snomed": "387406002",
        "display": "Sulfonamide / Sulfa Drug Allergy",
        "category": "medication",
        "owl_class": "Sulfa_Allergy",
    },
    "Lactose_Intolerant": {
        "snomed": "267425008",
        "display": "Lactose Intolerance (Dairy Restriction)",
        "category": "food",
        "owl_class": "Lactose_Intolerant",
    },
    "Nut_Allergy": {
        "snomed": "91934008",
        "display": "Tree Nut / Peanut Allergy",
        "category": "food",
        "owl_class": "Nut_Allergy",
    },
    "Low_Potassium": {
        "snomed": "182955007",
        "display": "Renal Low-Potassium Dietary Restriction",
        "category": "food",
        "owl_class": "Low_Potassium_Restriction",
    },
    "Low_Sodium": {
        "snomed": "386619000",
        "display": "Cardiac Low-Sodium Dietary Restriction",
        "category": "food",
        "owl_class": "Low_Sodium_Restriction",
    },
}

SESSION_LABELS: dict[str, str] = {
    "B": "Breakfast",
    "L": "Lunch",
    "E": "Evening Snack",
    "D": "Dinner",
}


def sanitize_iri(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_]", "_", str(name).strip())
    if not clean or clean[0].isdigit():
        clean = f"E_{clean}"
    return clean


def sanitize_fhir_id(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9\-.]", "-", str(name).strip())
    return clean[:64] or "patient-1"


def split_semicolon_field(val: Any) -> list[str]:
    if val is None:
        return []
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "null", "n/a", "-"}:
        return []
    parts = [p.strip() for p in re.split(r"[;,|]", s) if p.strip()]
    return [p for p in parts if p.lower() not in {"none", "nan", "n/a"}]


def match_condition_key(raw: str) -> str:
    low = raw.lower().replace(" ", "_")
    for key in CONDITION_REGISTRY:
        if key.lower() == low or key.lower() in low or low in key.lower():
            return key
    if "ckd" in low and "4" in low:
        return "CKD_Stage_4"
    if "ckd" in low and ("3" in low or "3b" in low):
        return "CKD_Stage_3b"
    if "renal" in low or "kidney" in low:
        return "Kidney_Disease"
    if "nafld" in low or "hepatic" in low or "liver" in low or "fatty" in low:
        return "NAFLD_Hepatic_Impairment"
    if "heart_failure" in low or "hf" in low:
        return "Heart_Failure_NYHA_III"
    if "sleep_apnea" in low or "osa" in low:
        return "Obstructive_Sleep_Apnea"
    if "neuropathy" in low:
        return "Diabetic_Neuropathy"
    if "coronary" in low or "cad" in low:
        return "Coronary_Artery_Disease"
    if "hypertension" in low or "htn" in low:
        return "Hypertension"
    if "dyslipidemia" in low:
        return "Dyslipidemia"
    if "asthma" in low:
        return "Asthma"
    if "pcos" in low:
        return "PCOS"
    if "hypothyroid" in low:
        return "Hypothyroidism"
    return sanitize_iri(raw)


def match_drug_key(raw: str) -> str | None:
    low = str(raw or "").lower()
    if not low or low in {"nan", "none"}:
        return None
    if "glynase" in low or "glipizide" in low or "sulfonylurea" in low:
        return "Glynase"
    if "metformin" in low:
        return "Metformin"
    if "vilda" in low:
        return "Vildagliptin"
    if "lispro" in low:
        return "Insulin_Lispro"
    if "glargine" in low:
        return "Insulin_Glargine"
    if "pioglitazone" in low or "tzd" in low:
        return "Pioglitazone"
    if "prednisone" in low or "steroid" in low:
        return "Prednisone"
    if "hydrochlorothiazide" in low or "hctz" in low or "thiazide" in low:
        return "Hydrochlorothiazide"
    if "propranolol" in low:
        return "Propranolol"
    if "amlodipine" in low:
        return "Amlodipine"
    if "telmisartan" in low:
        return "Telmisartan"
    if "atorvastatin" in low:
        return "Atorvastatin"
    if "levothyroxine" in low:
        return "Levothyroxine"
    return None
