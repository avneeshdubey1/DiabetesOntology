"""Pydantic schemas for the DIKW Diabetes Digital Twin API."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterPatientRequest(BaseModel):
    patient_id: str = Field(..., min_length=2, max_length=32)
    password: str = Field(default="patient123", min_length=4)
    full_name: str | None = None
    age_years: float = 50.0
    sex: str = "M"
    height_cm: float = 170.0
    weight_kg: float = 75.0


class UserInfo(BaseModel):
    username: str
    role: Literal["doctor", "patient"]
    display_name: str
    patient_id: str | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserInfo


class PatientProfileUpdate(BaseModel):
    Age_Years: float | None = None
    Sex: str | None = None
    Height_cm: float | None = None
    Weight_kg: float | None = None
    Waist_Circumference_cm: float | None = None
    Diabetes_Type: str | None = None
    Duration_of_Diabetes_Years: float | None = None
    Smoking_Alcohol_Status: str | None = None
    Baseline_HbA1c_pct: float | None = None
    Fasting_Glucose_mg_dL: float | None = None
    eGFR_mL_min: float | None = None
    Serum_Creatinine_mg_dL: float | None = None
    ALT_U_L: float | None = None
    Systolic_BP_mmHg: float | None = None
    Diastolic_BP_mmHg: float | None = None
    Body_Temperature_C: float | None = None
    SpO2_pct: float | None = None
    LDL_Cholesterol_mg_dL: float | None = None
    Triglycerides_mg_dL: float | None = None
    Comorbidities: str | None = None
    Prescribed_Diabetes_Regimen: str | None = None
    Non_Diabetes_Meds: str | None = None
    Drug_Allergies: str | None = None
    Dietary_Pattern: str | None = None
    Food_Allergies_Restrictions: str | None = None
    Physical_Activity_Level: str | None = None
    Sleep_Avg_Hours: float | None = None
    Target_Glucose_Min: float | None = None
    Target_Glucose_Max: float | None = None
    Insulin_Sensitivity_Profile: str | None = None


class WhatIfRequest(BaseModel):
    meal_id: str | None = None
    meal_timestamp: str | None = None
    new_carbs_g: float = Field(45.0, ge=0.0, le=200.0)
    new_fiber_g: float = Field(14.0, ge=0.0, le=60.0)
    new_gi_category: Literal["Low_GI", "Medium_GI", "High_GI"] = "Low_GI"
    post_meal_walk_steps: int = Field(0, ge=0, le=6000)
    proposed_food_tags: list[str] = Field(default_factory=list)
    proposed_drug: str | None = None
    proposed_drug_dose_mg: float | None = Field(default=None, ge=0.0, le=2500.0)
    insulin_dose_delta_u: float = Field(default=0.0, ge=-8.0, le=10.0)
    horizon_minutes: int = Field(180, ge=60, le=240)


class ComorbiditySandboxRequest(BaseModel):
    inject_conditions: list[str] = Field(default_factory=list)
    inject_drugs: list[str] = Field(default_factory=list)
    inject_allergies: list[str] = Field(default_factory=list)
    override_egfr: float | None = None
    override_alt: float | None = None
    show_low_fiber: bool = True


class CareNoteRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=120)
    body: str = Field(..., min_length=2, max_length=2000)
    category: Literal["medication", "nutrition", "lifestyle", "alert", "general"] = "general"


class UploadStatusResponse(BaseModel):
    status: str
    patients_processed: list[str]
    summaries: list[dict[str, Any]]
    created_patient_logins: list[dict[str, str]]


class CohortSparqlRequest(BaseModel):
    query: str | None = None
    preset: str | None = None
    patient_ids: list[str] | None = None
    limit: int = Field(default=250, ge=1, le=2000)


class DoctorCustomRecommendationItem(BaseModel):
    id: str | None = None
    category: Literal["food", "activity", "medication", "sleep", "monitoring", "general"] = "general"
    priority: Literal["high", "routine"] = "routine"
    title: str = Field(..., min_length=2, max_length=140)
    instruction: str = Field(..., min_length=2, max_length=1000)


class CustomMedicationOrder(BaseModel):
    id: str | None = None
    drug: str = Field(..., min_length=2, max_length=120)
    dose: str = Field(default="", max_length=80)
    timing: str = Field(default="", max_length=160)
    instruction: str = Field(default="", max_length=500)


class MealSessionOverride(BaseModel):
    target_carbs_g: float | None = None
    target_fiber_g: float | None = None
    action_tip: str | None = None
    suggested_plate: str | None = None


class RecommendationOverrideRequest(BaseModel):
    # Nutrition target overrides
    calories_kcal: int | None = None
    carbs_g_min: int | None = None
    carbs_g_max: int | None = None
    carbs_per_meal_max_g: int | None = None
    fiber_g_min: int | None = None
    fiber_per_meal_min_g: int | None = None
    protein_g_min: int | None = None
    protein_g_max: int | None = None
    healthy_fat_g_max: int | None = None
    preferred_gi: str | None = None
    session_overrides: dict[str, MealSessionOverride] = Field(default_factory=dict)
    extra_foods_to_prioritize: list[str] = Field(default_factory=list)
    extra_foods_to_avoid: list[str] = Field(default_factory=list)

    # Physical activity overrides
    target_daily_steps: int | None = None
    weekly_aerobic_minutes: int | None = None
    strength_sessions_per_week: int | None = None
    intensity_level: str | None = None
    post_meal_walk_session: str | None = None
    post_meal_walk_minutes: int | None = None
    post_meal_walk_steps: int | None = None
    extra_activity_guardrails: list[str] = Field(default_factory=list)

    # Medication orders
    custom_medication_orders: list[CustomMedicationOrder] = Field(default_factory=list)

    # Sleep & Hydration overrides
    target_sleep_range: str | None = None
    hydration_target: str | None = None
    extra_sleep_notes: list[str] = Field(default_factory=list)

    # Free-form custom recommendations & checklist items
    doctor_custom_items: list[DoctorCustomRecommendationItem] = Field(default_factory=list)
    extra_checklist_items: list[str] = Field(default_factory=list)
    doctor_summary_note: str | None = None
    notify_patient: bool = False


class ExplainQuestionRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=500)
    event_obs_id: str | None = None


class PatientSparqlRequest(BaseModel):
    query: str = Field(..., min_length=5, max_length=6000)
    limit: int = Field(default=80, ge=1, le=500)
