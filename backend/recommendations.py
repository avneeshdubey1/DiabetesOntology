"""
Layer 4C — Personalized Neuro-Symbolic DIKW Clinical & Lifestyle Recommendation Engine
======================================================================================
Synthesizes actionable, safety-vetted recommendations across 6 clinical pillars directly from:
  - Layer 1 (CGM / AGP / Meal Sessions / Activity Steps)
  - Layer 2 (FHIR R5 Labs & Core Vitals: BP, HbA1c, eGFR, ALT, LDL, Temp, SpO2)
  - Layer 3 & 4A (OWL 2 PHKG Comorbidities, Allergies, Pellet SWRL Forbidden/Caution Drugs)
  - Layer 4B (Digital Twin 60m Forecast & KG Residual Root Causes)
"""

from __future__ import annotations

import copy
import uuid
from typing import Any

from backend.terminology import (
    DRUG_REGISTRY,
    SESSION_LABELS,
    match_condition_key,
    match_drug_key,
    split_semicolon_field,
)


# Allergy/restriction-aware food bank so recommendations NEVER violate PHKG dietary shields
def _filter_food_items(
    items: list[dict[str, Any]],
    restrictions: set[str],
) -> list[dict[str, Any]]:
    safe: list[dict[str, Any]] = []
    for item in items:
        tags = set(item.get("tags", []))
        if "lactose_intolerant" in restrictions and "dairy" in tags:
            continue
        if "nut_allergy" in restrictions and "nuts" in tags:
            continue
        if "low_potassium" in restrictions and "high_potassium" in tags:
            continue
        if "low_sodium" in restrictions and "high_sodium" in tags:
            continue
        safe.append(item)
    return safe


def _estimate_daily_calories(profile: dict[str, Any]) -> int:
    age = float(profile.get("Age_Years", 52.0))
    sex = str(profile.get("Sex", "M")).upper()
    weight = float(profile.get("Weight_kg", 75.0))
    height = float(profile.get("Height_cm", 170.0))
    bmi = float(profile.get("BMI_kg_m2", 26.0))
    activity = str(profile.get("Physical_Activity_Level", "Moderate")).lower()

    # Mifflin-St Jeor BMR
    bmr = (10.0 * weight) + (6.25 * height) - (5.0 * age) + (5.0 if sex.startswith("M") else -161.0)
    act_mult = 1.25 if "sedentary" in activity else 1.45 if "high" in activity or "active" in activity else 1.35
    tdee = bmr * act_mult

    # Gentle calorie deficit if BMI >= 28 for insulin sensitivity improvement
    if bmi >= 30.0:
        target = tdee - 350.0
    elif bmi >= 27.5:
        target = tdee - 200.0
    else:
        target = tdee

    return int(round(max(1350.0, min(2500.0, target)) / 50.0) * 50)


def build_patient_recommendations(
    patient_id: str,
    profile: dict[str, Any],
    audit: dict[str, Any],
    layer4a: dict[str, Any],
    layer4b: dict[str, Any],
    virtual_patient: dict[str, Any],
) -> dict[str, Any]:
    """Generate personalized, Pellet SWRL-vetted recommendations across 6 clinical pillars."""
    gm = audit.get("glucose_metrics", {})
    meals_audit = audit.get("meals", {})
    by_session = meals_audit.get("by_session", {})
    avg_steps = float(audit.get("activity", {}).get("avg_daily_steps", 0.0))

    age = float(profile.get("Age_Years", 52.0))
    weight_kg = float(profile.get("Weight_kg", 75.0))
    bmi = float(profile.get("BMI_kg_m2", 26.0))
    hba1c = float(profile.get("Baseline_HbA1c_pct", 7.0))
    egfr = float(profile.get("eGFR_mL_min", 85.0))
    alt = float(profile.get("ALT_U_L", 28.0))
    sbp = float(profile.get("Systolic_BP_mmHg", 126.0))
    dbp = float(profile.get("Diastolic_BP_mmHg", 80.0))
    ldl = float(profile.get("LDL_Cholesterol_mg_dL", 105.0))
    tg = float(profile.get("Triglycerides_mg_dL", 145.0))
    sleep_h = float(profile.get("Sleep_Avg_Hours", 7.0))
    sens = str(profile.get("Insulin_Sensitivity_Profile", "Moderate"))
    t_min = float(profile.get("Target_Glucose_Min", 70.0))
    t_max = float(profile.get("Target_Glucose_Max", 180.0))

    vitals = virtual_patient.get("vitals", {})
    body_temp_c = float(vitals.get("body_temp_c", profile.get("Body_Temperature_C", 36.8)))
    spo2_pct = float(vitals.get("spo2_pct", profile.get("SpO2_pct", 98.0)))

    inferred_cls = set(layer4a.get("inferred_patient_classes", []))
    forb_drugs = set(layer4a.get("forbidden_drugs", []))
    caut_drugs = set(layer4a.get("caution_drugs", []))
    cond_keys = {c["key"] for c in layer4a.get("conditions", [])}
    for raw_c in split_semicolon_field(profile.get("Comorbidities")):
        cond_keys.add(match_condition_key(raw_c))

    allergy_keys_raw = [a["key"] for a in layer4a.get("allergies", [])]
    restrictions = {a.lower() for a in allergy_keys_raw}
    # Auto-enable renal/cardiac dietary guards even if not explicitly listed in Food_Allergies
    has_ckd = bool({"CKD_Stage_3b", "CKD_Stage_4", "Kidney_Disease"} & cond_keys) or egfr < 45.0
    has_ckd4 = "CKD_Stage_4" in cond_keys or egfr < 30.0
    has_hf = "Heart_Failure_NYHA_III" in cond_keys
    has_nafld = "NAFLD_Hepatic_Impairment" in cond_keys or alt > 50.0
    has_osa = "Obstructive_Sleep_Apnea" in cond_keys
    has_asthma = "Asthma" in cond_keys
    has_neuropathy = "Diabetic_Neuropathy" in cond_keys
    has_htn = "Hypertension" in cond_keys or sbp >= 135.0
    has_cad = "Coronary_Artery_Disease" in cond_keys
    is_elderly = age >= 70.0 or "Elderly_Relaxed_Target_Patient" in inferred_cls

    if has_ckd4:
        restrictions.add("low_potassium")
    if has_hf or has_htn:
        restrictions.add("low_sodium")

    active_drugs = layer4a.get("active_drugs", [])
    active_drug_keys = {d["key"] for d in active_drugs}
    on_steroid = "Prednisone" in active_drug_keys or "Steroid_HighGI_Spike_Risk_Patient" in inferred_cls
    on_sulfonylurea = "Glynase" in active_drug_keys
    on_insulin = bool({"Insulin_Lispro", "Insulin_Glargine"} & active_drug_keys)
    on_propranolol = "Propranolol" in active_drug_keys or "Masked_Hypoglycemia_Risk_Patient" in inferred_cls
    on_thiazide = "Hydrochlorothiazide" in active_drug_keys or "Drug_Induced_Hyperglycemia_Risk_Patient" in inferred_cls

    # =========================================================================
    # PILLAR 1: NUTRITION & MEAL BLUEPRINT (FOOD RECOMMENDATIONS)
    # =========================================================================
    daily_kcal = _estimate_daily_calories(profile)

    # Carb ceiling: always <= 75g/meal (SWRL Rule 3A), tightened for low sensitivity / steroid / high HbA1c
    if on_steroid or sens == "Very_Low" or hba1c >= 8.2:
        meal_carb_cap = 45
        daily_carb_min, daily_carb_max = 110, 145
        carb_cap_reason = (
            "Tightened to ≤45g/meal due to steroid-induced insulin resistance / elevated HbA1c "
            "(strictly under SWRL Rule 3A 75g ceiling)."
        )
    elif sens == "Low" or hba1c >= 7.5 or gm.get("tir_pct", 100.0) < 70.0:
        meal_carb_cap = 50
        daily_carb_min, daily_carb_max = 125, 165
        carb_cap_reason = (
            "Calibrated to ≤50g/meal to dampen postprandial excursions and raise Time-in-Range above 75%."
        )
    else:
        meal_carb_cap = 55
        daily_carb_min, daily_carb_max = 140, 185
        carb_cap_reason = (
            "Balanced ≤55g/meal glycemic budget keeping every meal safely below SWRL Rule 3A (75g limit)."
        )

    # Fiber target (SWRL Rule 3B requires >= 8g fiber when carbs > 50g)
    fiber_per_meal = 10 if on_steroid or sens in {"Low", "Very_Low"} else 8
    daily_fiber_min = 30 if not has_ckd4 else 24

    # Protein target: 0.8 g/kg for CKD Stage 3b/4 (KDIGO), 1.0-1.2 g/kg otherwise
    if has_ckd:
        prot_min = int(round(weight_kg * 0.75))
        prot_max = int(round(weight_kg * 0.85))
        prot_note = f"Renal-protective KDIGO cap (~0.8 g/kg) due to eGFR {egfr:.0f} mL/min — avoid excessive protein loading."
    else:
        prot_min = int(round(weight_kg * 1.0))
        prot_max = int(round(weight_kg * 1.25))
        prot_note = "Lean protein (1.0–1.25 g/kg) slows gastric emptying, preserves muscle GLUT4 mass, and blunts glucose spikes."

    healthy_fat_max = int(round((daily_kcal * 0.30) / 9.0))
    preferred_gi = "Strictly Low GI (<55)" if on_steroid else "Low-to-Moderate GI (<60)"

    # Allergy-safe sample plates per meal session
    plate_catalog = {
        "B": [
            {"text": "Vegetable moong-dal chilla / besan omelette + flaxseed chutney (Low GI)", "tags": []},
            {"text": "Steel-cut oats cooked in unsweetened soy/oat milk + chia seeds & berries", "tags": []},
            {"text": "Egg-white & spinach scramble with 1 slice sprouted multigrain toast", "tags": []},
            {"text": "Greek yogurt bowl with cinnamon, pumpkin seeds & raspberries", "tags": ["dairy"]},
        ],
        "L": [
            {"text": "1 cup quinoa or barley + grilled chicken/tofu + roasted broccoli & olive-oil salad", "tags": []},
            {"text": "2 small multigrain rotis + yellow dal (high fiber) + cucumber-mint salad + sautéed greens", "tags": []},
            {"text": "Baked salmon / lentil bowl with cauliflower rice & steamed green beans", "tags": []},
        ],
        "E": [
            {"text": "Roasted chana (chickpeas) + sliced cucumber with lemon & black pepper", "tags": []},
            {"text": "Apple slices with roasted pumpkin/sunflower seed butter", "tags": []},
            {"text": "Small handful of unsalted almonds & walnuts + green tea", "tags": ["nuts"]},
            {"text": "Spiced buttermilk (chaas) with roasted cumin + cucumber sticks", "tags": ["dairy"]},
        ],
        "D": [
            {"text": "Clear vegetable-lentil soup + grilled fish or paneer/tofu tikka + sautéed zucchini & greens", "tags": []},
            {"text": "Stir-fried tofu/chicken with bell peppers, mushrooms & ½ cup brown rice or millet", "tags": []},
            {"text": "Herb-roasted chicken breast + mashed cauliflower + steamed asparagus", "tags": []},
        ],
    }

    session_target_share = {"B": 0.25, "L": 0.33, "E": 0.14, "D": 0.28}
    meal_plan_by_session = []
    worst_session = None
    worst_excess = -999.0

    for code in ["B", "L", "E", "D"]:
        s_data = by_session.get(code, {})
        label = SESSION_LABELS.get(code, code)
        actual_c = float(s_data.get("avg_carbs_g", 0.0))
        actual_f = float(s_data.get("avg_fiber_g", 0.0))
        target_c = min(meal_carb_cap, int(round(daily_carb_max * session_target_share[code])))
        if code == "E":
            target_c = min(22, target_c)
        target_f = 5 if code == "E" else fiber_per_meal

        excess = actual_c - target_c
        if actual_c > 0 and excess > worst_excess:
            worst_excess = excess
            worst_session = (code, label, actual_c, target_c)

        if actual_c > 75.0 or excess >= 15.0:
            st = "high_risk"
            tip = f"Cut ~{int(round(actual_c - target_c))}g carbs here and add +{max(2, int(round(target_f - actual_f)))}g fiber; eat protein & vegetables first."
        elif excess > 4.0 or (actual_c > 35.0 and actual_f < target_f - 1.5):
            st = "adjust"
            tip = f"Trim refined starch slightly (target ≤{target_c}g carbs) and boost soluble fiber to ≥{target_f}g."
        else:
            st = "on_target"
            tip = f"Well aligned with target (≤{target_c}g carbs). Keep pairing with lean protein & low-GI fiber."

        safe_plates = _filter_food_items(plate_catalog[code], restrictions)
        chosen_plate = safe_plates[0]["text"] if safe_plates else "Lean protein + non-starchy vegetables + controlled Low-GI whole grain"

        meal_plan_by_session.append(
            {
                "code": code,
                "session": label,
                "logged_count": int(s_data.get("count", 0)),
                "actual_avg_carbs_g": round(actual_c, 1),
                "target_carbs_g": target_c,
                "actual_avg_fiber_g": round(actual_f, 1),
                "target_fiber_g": target_f,
                "status": st,
                "action_tip": tip,
                "suggested_plate": chosen_plate,
            }
        )

    # Smart Food Swaps (allergy/restriction-filtered)
    raw_swaps = [
        {
            "replace": "White rice, maida flatbreads, sugary breakfast cereals (High GI)",
            "with_item": "Barley, quinoa, steel-cut oats, or multigrain roti + lentils (Low GI)",
            "benefit": "Flattens 60-min postprandial glucose peak by ~18–30 mg/dL & adds soluble fiber",
            "tags": [],
        },
        {
            "replace": "Fruit juices, sweetened tea/coffee, soda",
            "with_item": "Infused lemon-mint water, unsweetened green tea, or whole berries/apple",
            "benefit": "Eliminates rapid liquid-sugar spikes without triggering SWRL Rule 3B",
            "tags": [],
        },
        {
            "replace": "Creamy dairy gravies & sweetened yogurt",
            "with_item": "Unsweetened soy/oat-based bowls or olive-oil herb dressings",
            "benefit": "Lactose-safe & lower saturated fat for cardiovascular/lipid protection",
            "tags": [],
        },
        {
            "replace": "Fried snacks, chips, packaged biscuits",
            "with_item": "Roasted chickpeas (chana), cucumber-hummus, or pumpkin seeds",
            "benefit": "High-fiber, low-sodium crunch that stabilizes afternoon glycemia",
            "tags": [],
        },
        {
            "replace": "High-potassium bananas, potatoes, and orange juice",
            "with_item": "Low-potassium berries, apples, cabbage, cauliflower, and green beans",
            "benefit": "Protects kidneys against hyperkalemia in CKD",
            "tags": [],
            "only_if_ckd": True,
        },
    ]
    smart_swaps = [
        {"replace": s["replace"], "with_item": s["with_item"], "benefit": s["benefit"]}
        for s in raw_swaps
        if (not s.get("only_if_ckd") or has_ckd)
    ]

    prioritize_pool = [
        {"name": "Non-starchy greens (broccoli, cauliflower, zucchini, green beans, cucumber)", "reason": "Virtually zero glycemic load + high prebiotic fiber", "tags": []},
        {"name": "Low-GI legumes (moong dal, chickpeas, lentils) in portioned ½-cup servings", "reason": "Slow-release carbs + resistant starch", "tags": ["high_potassium"] if has_ckd4 else []},
        {"name": "Omega-3 rich fish (salmon, mackerel) or extra-virgin olive oil & flax/chia seeds", "reason": "Improves insulin sensitivity, NAFLD liver fat, and triglycerides", "tags": []},
        {"name": "Low-GI berries, apples, pears (whole fruit with skin)", "reason": "Antioxidants + pectin fiber without sharp glucose spikes", "tags": []},
        {"name": "Unsalted almonds, walnuts & pistachios", "reason": "Healthy monounsaturated fats blunt meal glycemic excursion", "tags": ["nuts"]},
        {"name": "Plain unsweetened Greek yogurt / probiotic curd", "reason": "High protein + gut microbiome glycemic support", "tags": ["dairy"]},
    ]
    foods_to_prioritize = _filter_food_items(prioritize_pool, restrictions)

    foods_to_avoid = [
        {"name": f"Any single meal exceeding {meal_carb_cap}g carbs (Hard SWRL Rule 3A limit: 75g)", "reason": "Triggers postprandial hyperglycemia (>180 mg/dL)"},
        {"name": "Refined High-GI carbs paired with <8g fiber (white bread, pastries, sugary drinks)", "reason": "Flagged by SWRL Rule 3B (Low_Fiber_Risk_Meal)"},
    ]
    if on_steroid:
        foods_to_avoid.append({"name": "All High-GI meals during Prednisone window (midday–evening)", "reason": "SWRL Rule 3C: Steroids amplify High-GI glucose spikes"})
    if "lactose_intolerant" in restrictions:
        foods_to_avoid.append({"name": "Milk, cheese, whey, and lactose-containing dairy", "reason": "SNOMED 267425008: Documented Lactose Intolerance"})
    if "nut_allergy" in restrictions:
        foods_to_avoid.append({"name": "Peanuts, tree nuts (almonds, cashews, walnuts) & nut oils", "reason": "SNOMED 91934008: Documented Nut Allergy"})
    if has_ckd or "low_potassium" in restrictions:
        foods_to_avoid.append({"name": "High-potassium foods (bananas, potatoes, tomatoes, coconut water) & salt substitutes", "reason": "Renal protection (CKD / Low-Potassium restriction)"})
    if has_hf or has_htn or "low_sodium" in restrictions:
        foods_to_avoid.append({"name": "High-sodium foods (>1,500–2,000 mg/day: pickles, processed meats, canned soups)", "reason": f"BP {sbp:.0f}/{dbp:.0f} mmHg & cardiac volume management"})
    if has_nafld or tg >= 150.0:
        foods_to_avoid.append({"name": "Fructose syrups, trans fats, and alcohol", "reason": f"Hepatic protection (ALT {alt:.0f} U/L, Triglycerides {tg:.0f} mg/dL)"})

    # =========================================================================
    # PILLAR 2: PHYSICAL ACTIVITY & EXERCISE PRESCRIPTION
    # =========================================================================
    if has_hf or spo2_pct < 94.0:
        target_steps = max(int(round(avg_steps / 500.0) * 500) + 750, 4500)
        target_steps = min(target_steps, 6000)
        weekly_aerobic = 100
        strength_sessions = 2
        intensity = "Low-to-Moderate Paced (Borg RPE 11–12; monitor SpO₂)"
    elif is_elderly or has_neuropathy:
        target_steps = max(int(round(avg_steps / 500.0) * 500) + 1000, 5500)
        target_steps = min(target_steps, 7500)
        weekly_aerobic = 120
        strength_sessions = 2
        intensity = "Moderate Low-Impact (joint & foot safe)"
    else:
        target_steps = max(int(round(avg_steps / 500.0) * 500) + 1500, 7500)
        target_steps = min(target_steps, 10000)
        weekly_aerobic = 150
        strength_sessions = 3
        intensity = "Moderate-to-Brisk (50–70% max HR)"

    step_delta = max(0, target_steps - int(round(avg_steps)))
    trigger_label = worst_session[1] if worst_session else "Dinner"
    walk_steps = 1200 if (has_hf or is_elderly) else 1800
    walk_mins = 12 if (has_hf or is_elderly) else 18
    est_drop = round((walk_steps / 1000.0) * 11.5, 0)

    exercise_types = [
        {
            "name": f"Post-Meal GLUT4 Walk ({walk_mins} min after {trigger_label})",
            "frequency": "Daily (1–2x after largest meals)",
            "benefit": f"Activates non-insulin muscle glucose uptake, cutting post-meal peak by ~{int(est_drop)} mg/dL",
        },
        {
            "name": "Resistance / Strength Training (bands, light weights, bodyweight squats)"
            if not has_hf
            else "Seated Resistance Band & Light Upper/Lower Toning",
            "frequency": f"{strength_sessions}x / week (non-consecutive days)",
            "benefit": "Increases skeletal muscle glycogen storage and raises 24–48h insulin sensitivity",
        },
        {
            "name": "Low-Impact Aerobic (cycling, swimming, or elliptical)"
            if (has_neuropathy or bmi >= 30.0)
            else "Brisk Aerobic Walking / Cycling",
            "frequency": f"{weekly_aerobic} min / week total",
            "benefit": "Lowers HbA1c by ~0.5–0.7%, reduces systolic BP and visceral/hepatic fat",
        },
        {
            "name": "Mobility, Balance & Core Flexibility (Tai Chi / gentle yoga)",
            "frequency": "2–3x / week (10–15 min)",
            "benefit": "Improves autonomic tone, balance, and joint range (essential for long-term adherence)",
        },
    ]

    activity_guardrails = []
    if on_propranolol:
        activity_guardrails.append(
            "CRITICAL (Masked Hypoglycemia — Propranolol): Beta-blockers hide rapid heartbeat & tremor. "
            "Check CGM before, mid-way, and after exercise; do NOT rely on symptoms or heart-rate zones."
        )
    if on_sulfonylurea or on_insulin:
        activity_guardrails.append(
            "Hypoglycemia Protocol: Verify CGM is ≥100 mg/dL before starting. If <100 mg/dL, take 15g fast carbs first; always carry glucose tablets."
        )
    if has_neuropathy:
        activity_guardrails.append(
            "Diabetic Neuropathy Protection: Inspect feet before & after walks, wear cushioned seamless socks/shoes, and prefer cycling/swimming over high-impact jogging."
        )
    if has_hf or has_asthma or spo2_pct < 95.0:
        activity_guardrails.append(
            f"Cardiopulmonary / SpO₂ Guard (Current SpO₂ {spo2_pct:.1f}%): Warm up 5 min, avoid breath-holding/heavy straining, keep inhaler accessible if asthmatic, and stop if SpO₂ drops <90% or dyspnea occurs."
        )
    if body_temp_c >= 38.0:
        activity_guardrails.append(
            f"Febrile Rest Rule (Body Temp {body_temp_c:.1f}°C): Pause strenuous exercise during fever/infection until afebrile for 24h."
        )
    if not activity_guardrails:
        activity_guardrails.append(
            "Break up prolonged sitting every 30–45 minutes with 2–3 minutes of light walking or calf raises."
        )

    # =========================================================================
    # PILLAR 3: MEDICATION SAFETY, OPTIMIZATION & ADHERENCE (SWRL-VETTED)
    # =========================================================================
    urgent_med_actions = []
    caution_med_actions = []
    cleared_med_guidance = []
    cross_disease_notes = []

    DRUG_ALTERNATIVES = {
        "Metformin_500mg": (
            f"eGFR {egfr:.0f} mL/min (<30 / CKD Stage 4) carries lactic acidosis risk (SWRL Rule 5A/5B). "
            "Clinician review: discontinue Metformin and evaluate renally-safe GLP-1 RA, renal-adjusted DPP-4i (Linagliptin), or basal-bolus insulin adjustment."
        ),
        "Vildagliptin_50mg": (
            f"ALT {alt:.0f} U/L (>80 U/L) contraindicates Vildagliptin due to hepatotoxicity risk (SWRL Rule 6A). "
            "Clinician review: substitute with hepatically-favorable GLP-1 RA or SGLT2i (which also improves NAFLD steatosis)."
        ),
        "Pioglitazone_15mg": (
            "Heart Failure NYHA Class III hard-blocks Thiazolidinediones due to fluid retention & decompensation risk (SWRL Rule 8A). "
            "Clinician review: replace with an SGLT2 inhibitor (cardioprotective guideline-directed therapy for HF + T2DM)."
        ),
        "Glynase_5mg": (
            "Documented Sulfa Allergy contraindicates Sulfonylureas (SWRL Rule 9). "
            "Clinician review: transition to non-sulfa agent (Metformin, DPP-4i, SGLT2i, or GLP-1 RA depending on renal/hepatic profile)."
        ),
    }

    TIMING_TIPS = {
        "Metformin": "Take WITH meals (or switch to extended-release) to minimize GI upset; check Vitamin B12 annually.",
        "Glynase": "Take 30 minutes before meals and NEVER skip a meal afterward to prevent hypoglycemia.",
        "Vildagliptin": "Can be taken with or without food at consistent morning/evening intervals.",
        "Insulin_Lispro": "Inject 10–15 minutes before carbohydrate-containing meals; match bolus to meal carb load.",
        "Insulin_Glargine": "Administer at the same time daily; monitor fasting & 3 AM glucose to titrate without nocturnal lows.",
        "Amlodipine": "Take once daily at the same time; monitor home BP & ankle swelling.",
        "Telmisartan": "Cardio-renal protective ARB; monitor serum potassium & creatinine after dose changes.",
        "Atorvastatin": "Take consistently daily for LDL cardiovascular risk reduction.",
        "Levothyroxine": "Take on an empty stomach with plain water 30–60 min before breakfast; separate from calcium/iron by 4h.",
    }

    seen_forb = set()
    for d in active_drugs:
        iri = d["iri_name"]
        key = d["key"]
        if d["status"] == "forbidden":
            seen_forb.add(iri)
            urgent_med_actions.append(
                {
                    "drug": d["display"],
                    "rxnorm": d["rxnorm"],
                    "severity": "critical",
                    "action": "DISCONTINUE / SUBSTITUTE (Physician Review Required)",
                    "clinical_rationale": DRUG_ALTERNATIVES.get(
                        iri, f"Hard-blocked by Pellet SWRL ontology guardrail for {patient_id}."
                    ),
                    "patient_guidance": f"Your Digital Twin flagged {d['display']} as unsafe for your current labs/conditions. Contact your doctor promptly before changing or stopping any dose.",
                }
            )
        elif d["status"] == "caution":
            if iri == "Metformin_500mg":
                rat = f"CKD Stage 3b (eGFR {egfr:.0f} mL/min, SWRL Rule 5C): cap total daily Metformin at ≤1,000 mg/day, hold during dehydration/contrast imaging, and recheck eGFR every 3–6 months."
            elif iri == "Vildagliptin_50mg":
                rat = f"NAFLD / Hepatic disease (ALT {alt:.0f} U/L, SWRL Rule 6B): monitor liver transaminases (ALT/AST) every 3 months; stop if ALT exceeds 3× ULN."
            else:
                rat = "Flagged for clinical dose monitoring by Pellet SWRL rules."
            caution_med_actions.append(
                {
                    "drug": d["display"],
                    "rxnorm": d["rxnorm"],
                    "action": "DOSE CAP & LAB MONITORING",
                    "clinical_rationale": rat,
                    "patient_guidance": f"Continue {d['display']} only at your doctor's renal/liver-adjusted dose and keep upcoming lab checks.",
                }
            )
        else:
            cleared_med_guidance.append(
                {
                    "drug": d["display"],
                    "rxnorm": d["rxnorm"],
                    "category": d["category"],
                    "timing_tip": TIMING_TIPS.get(key, "Take consistently as prescribed and log doses alongside CGM readings."),
                }
            )

    # Also include forbidden drugs NOT currently prescribed (prophylactic prescribing guard)
    for f_iri in sorted(forb_drugs - seen_forb):
        disp = f_iri.replace("_", " ")
        urgent_med_actions.append(
            {
                "drug": disp,
                "rxnorm": "SWRL Guard",
                "severity": "warning",
                "action": "DO NOT PRESCRIBE (Prophylactic PHKG Block)",
                "clinical_rationale": DRUG_ALTERNATIVES.get(f_iri, f"Contraindicated by Pellet SWRL for {patient_id}."),
                "patient_guidance": f"Avoid {disp} in any future prescription changes; notify new doctors/pharmacists of this safety block.",
            }
        )

    if on_steroid:
        cross_disease_notes.append(
            {
                "title": "Prednisone Corticosteroid Glycemic Surge (SWRL Rule 3C)",
                "detail": "Morning steroid dosing typically peaks glucose 4–8 hours later (afternoon/evening). Discuss steroid-sparing asthma controller or targeted lunch/dinner bolus timing with your physician.",
            }
        )
    if on_propranolol:
        cross_disease_notes.append(
            {
                "title": "Propranolol Masked Hypoglycemia (SWRL Rule 7A)",
                "detail": "Non-selective beta-blockade masks adrenergic hypo warning signs when paired with Sulfonylurea. Consider switching to a cardioselective beta-1 blocker (e.g., Bisoprolol/Metoprolol) or lowering Sulfonylurea dose, and enable CGM low-glucose alarms at 80 mg/dL.",
            }
        )
    if on_thiazide:
        cross_disease_notes.append(
            {
                "title": "Hydrochlorothiazide Mild Hyperglycemia (SWRL Rule 8B)",
                "detail": "Thiazide diuretics can mildly elevate fasting glucose and lower potassium. Monitor serum K+ and discuss ACEi/ARB/CCB optimization if hypertension control permits.",
            }
        )
    if is_elderly:
        cross_disease_notes.append(
            {
                "title": "Elderly De-Intensification Guardrail (SWRL Rule 7B)",
                "detail": f"At age {int(age)}y, ADA guidelines prioritize hypoglycemia avoidance (relaxed target {int(t_min)}–{int(t_max)} mg/dL, HbA1c <7.5–8.0%). Avoid overly aggressive sulfonylurea/insulin titration.",
            }
        )

    # =========================================================================
    # PILLAR 4: SLEEP, CIRCADIAN RHYTHM & STRESS HYGIENE
    # =========================================================================
    dawn_rise = float(gm.get("dawn_rise_mg_dl", 0.0))
    noct_hypos = int(gm.get("nocturnal_hypo_count", 0))
    sleep_recs = []

    if sleep_h < 7.0:
        sleep_recs.append(
            f"Extend sleep from {sleep_h:.1f}h to 7.0–8.0h/night — sleeping <6.5h increases next-day cortisol and insulin resistance by 15–25%."
        )
    else:
        sleep_recs.append(
            f"Maintain your healthy {sleep_h:.1f}h sleep duration with consistent bed/wake times (±30 min) to stabilize circadian insulin sensitivity."
        )
    if has_osa:
        sleep_recs.append(
            "Obstructive Sleep Apnea (OSA): Use CPAP nightly for ≥6h — consistent CPAP reduces overnight SpO₂ desaturation and cuts dawn glucose surge."
        )
    if dawn_rise >= 15.0:
        sleep_recs.append(
            f"Dawn Phenomenon (+{dawn_rise:.0f} mg/dL 04:00–08:00 rise): Finish dinner ≥3 hours before bed, take a 15-min post-dinner walk, and favor a protein-first breakfast."
        )
    if noct_hypos > 0 or "Nocturnal_Hypoglycemia_Risk_Patient" in inferred_cls:
        sleep_recs.append(
            f"Nocturnal Hypoglycemia Guard ({noct_hypos} overnight lows): Set CGM overnight low alarm to 75–80 mg/dL, avoid alcohol on an empty stomach, and check bedtime glucose (add a small protein+complex-carb snack if <105 mg/dL)."
        )
    sleep_recs.append(
        "Stress & Cortisol Down-Regulation: Practice 5–10 minutes of slow diaphragmatic breathing (4s inhale / 6s exhale) in the evening to blunt sympathetic cortisol glucose release."
    )

    sleep_status = "critical" if noct_hypos >= 3 else "warning" if (sleep_h < 6.5 or has_osa or dawn_rise >= 20.0) else "healthy"

    # =========================================================================
    # PILLAR 5: HYDRATION, VITALS & PREVENTIVE MONITORING SCHEDULE
    # =========================================================================
    if has_hf or has_ckd4:
        fluid_restricted = True
        hydration_target = "1.2–1.5 L/day (Physician Fluid Cap)"
        hydration_note = (
            "Heart Failure / CKD Stage 4 requires individualized fluid budgeting to avoid edema or pulmonary congestion — follow your cardiologist/nephrologist daily fluid limit and weigh yourself each morning."
        )
    else:
        fluid_restricted = False
        liters = round(max(2.0, min(3.2, weight_kg * 0.032)), 1)
        hydration_target = f"{liters:.1f} L/day"
        hydration_note = "Steady plain-water hydration supports renal glucose clearance and prevents dehydration-driven blood glucose concentration."

    vitals_targets = [
        {
            "metric": "Blood Pressure",
            "current": f"{sbp:.0f}/{dbp:.0f} mmHg",
            "target": "<130/80 mmHg" if not is_elderly else "<140/85 mmHg",
            "status": "warning" if sbp >= 140 or dbp >= 90 else "healthy",
            "tip": "Measure seated morning & evening BP; restrict sodium <2,000 mg/day" if has_htn else "Maintain balanced sodium & regular aerobic activity",
        },
        {
            "metric": "Oxygen Saturation (SpO₂)",
            "current": f"{spo2_pct:.1f}%",
            "target": "≥95% (alert if <92%)",
            "status": vitals.get("spo2_status", "healthy"),
            "tip": "Track pulse oximetry daily & overnight if symptomatic" if (has_hf or has_osa or has_asthma or spo2_pct < 95.0) else "Healthy cardiopulmonary oxygenation; recheck if respiratory symptoms occur",
        },
        {
            "metric": "Body Temperature & Sick-Day Rule",
            "current": f"{body_temp_c:.1f}°C",
            "target": "36.1–37.2°C",
            "status": vitals.get("body_temp_status", "healthy"),
            "tip": "Diabetes Sick-Day Protocol: if temp ≥38.0°C, monitor CGM every 2–3h, hydrate, check ketones if glucose >250 mg/dL, and hold Metformin/SGLT2i if vomiting.",
        },
        {
            "metric": "LDL Cholesterol & Triglycerides",
            "current": f"LDL {ldl:.0f} · TG {tg:.0f} mg/dL",
            "target": "LDL <70 mg/dL" if (has_cad or has_hf or has_ckd) else "LDL <100 · TG <150 mg/dL",
            "status": "warning" if (ldl >= 100 or tg >= 150) else "healthy",
            "tip": "Pair statin adherence with omega-3 rich foods and lower refined carbs to drop triglycerides.",
        },
    ]

    preventive_schedule = [
        {"item": "HbA1c Lab Check", "cadence": "Every 3 months" if hba1c >= 7.0 else "Every 6 months", "priority": "high" if hba1c >= 7.5 else "routine", "reason": f"Current HbA1c {hba1c:.1f}% (CGM GMI {gm.get('gmi_pct', hba1c)}%)"},
        {"item": "Renal Panel (eGFR + Urine ACR)", "cadence": "Every 3 months" if has_ckd else "Annually", "priority": "high" if has_ckd else "routine", "reason": f"Current eGFR {egfr:.0f} mL/min"},
        {"item": "Hepatic Panel (ALT / AST)", "cadence": "Every 3 months" if has_nafld else "Annually", "priority": "high" if has_nafld else "routine", "reason": f"Current ALT {alt:.0f} U/L"},
        {"item": "Dilated Retinal Eye Exam", "cadence": "Annually", "priority": "routine", "reason": "Early diabetic retinopathy screening"},
        {"item": "Comprehensive Monofilament Foot Exam", "cadence": "Every clinic visit + daily self-check" if has_neuropathy else "Annually", "priority": "high" if has_neuropathy else "routine", "reason": "Diabetic Neuropathy active" if has_neuropathy else "Preventive neurovascular check"},
    ]

    # =========================================================================
    # PILLAR 6: TIME-OF-DAY SMART ROUTINE & INTERACTIVE DAILY CHECKLIST
    # =========================================================================
    b_target = meal_plan_by_session[0]["target_carbs_g"]
    l_target = meal_plan_by_session[1]["target_carbs_g"]
    d_target = meal_plan_by_session[3]["target_carbs_g"]

    daily_routine = [
        {
            "window": "Morning (06:30 – 09:30)",
            "focus": "Dawn Stabilization & Protein-First Start",
            "actions": [
                f"Check fasting CGM & morning vitals (BP / SpO₂ {spo2_pct:.0f}% / Temp).",
                f"Breakfast ≤{b_target}g Low-GI carbs + ≥{fiber_per_meal}g fiber + lean protein.",
                "Take morning medications per schedule" + (" (Prednisone with breakfast to buffer GI/glucose)." if on_steroid else "."),
            ],
        },
        {
            "window": "Midday (12:30 – 15:30)",
            "focus": "Post-Lunch Peak Control",
            "actions": [
                f"Lunch ≤{l_target}g carbs; eat vegetables & protein before starch (food-order trick cuts peaks ~20%).",
                f"Walk {walk_mins} min ({walk_steps:,} steps) starting 15–20 min after lunch.",
                "Hydrate steadily" + (" within your daily fluid allowance." if fluid_restricted else " (aim for half your daily water target by 3 PM)."),
            ],
        },
        {
            "window": "Evening (18:30 – 21:00)",
            "focus": "Lighter Dinner & GLUT4 Clearance",
            "actions": [
                f"Dinner ≤{d_target}g carbs + ≥{fiber_per_meal}g fiber, finished ≥3 hours before bedtime.",
                "Take a relaxed 10–15 min post-dinner stroll to flatten overnight baseline glucose.",
                "Avoid late-night refined snacks or alcohol on an empty stomach.",
            ],
        },
        {
            "window": "Bedtime (21:30 – 23:00)",
            "focus": "Overnight Safety & Recovery",
            "actions": [
                "Review CGM trend arrow before sleep" + (" & ensure low-glucose alarm is ON (≥75–80 mg/dL)." if (on_sulfonylurea or on_insulin or noct_hypos > 0) else "."),
                "5-min slow breathing wind-down" + (" + wear CPAP consistently." if has_osa else " for 7–8h restorative sleep."),
            ],
        },
    ]

    daily_checklist = [
        {"id": "carb_cap", "category": "food", "label": f"Keep every meal ≤ {meal_carb_cap}g carbs (Low-GI, vegetables/protein first)"},
        {"id": "fiber_goal", "category": "food", "label": f"Hit ≥ {daily_fiber_min}g daily dietary fiber (≥ {fiber_per_meal}g at main meals)"},
        {"id": "post_meal_walk", "category": "activity", "label": f"Complete {walk_mins}-min post-{trigger_label.lower()} walk (~{walk_steps:,} steps)"},
        {"id": "step_target", "category": "activity", "label": f"Reach {target_steps:,} daily steps ({intensity.split('(')[0].strip()})"},
        {
            "id": "med_check",
            "category": "medication",
            "label": (
                f"Review urgent SWRL drug alert ({urgent_med_actions[0]['drug']}) with physician"
                if urgent_med_actions
                else "Take prescribed medications on time & log with CGM"
            ),
        },
        {"id": "hydration_vitals", "category": "monitoring", "label": f"Hydration ({hydration_target}) + log BP, SpO₂ & Temp"},
        {"id": "sleep_hygiene", "category": "sleep", "label": "Finish dinner ≥3h before bed & aim for 7–8h sleep" + (" with CPAP" if has_osa else "")},
    ]

    # Top-line Executive Summary
    top_priorities = []
    if urgent_med_actions:
        top_priorities.append(
            {
                "pillar": "Medication Safety",
                "urgency": "critical",
                "headline": f"{len(urgent_med_actions)} SWRL Drug Contraindication(s) — Review {urgent_med_actions[0]['drug']}",
            }
        )
    if worst_session and worst_excess > 5.0:
        top_priorities.append(
            {
                "pillar": "Nutrition",
                "urgency": "high",
                "headline": f"Trim {worst_session[1]} carbs from {worst_session[2]:.0f}g → ≤{worst_session[3]}g & add fiber",
            }
        )
    if step_delta > 0:
        top_priorities.append(
            {
                "pillar": "Physical Activity",
                "urgency": "medium",
                "headline": f"Add +{step_delta:,} steps/day (target {target_steps:,}) + {walk_mins}-min post-{trigger_label.lower()} walk",
            }
        )
    if sleep_status != "healthy":
        top_priorities.append(
            {
                "pillar": "Sleep & Circadian",
                "urgency": "medium",
                "headline": f"Address {'nocturnal lows' if noct_hypos > 0 else 'OSA / dawn surge'} & target 7–8h sleep",
            }
        )

    current_tir = float(gm.get("tir_pct", 70.0))
    projected_tir = round(min(96.0, current_tir + max(4.0, min(18.0, (92.0 - current_tir) * 0.45))), 1)

    active_shields = sorted(
        {a.replace("_", " ") for a in allergy_keys_raw}
        | ({f"CKD (eGFR {egfr:.0f})"} if has_ckd else set())
        | ({"Heart Failure NYHA III"} if has_hf else set())
        | ({"NAFLD Hepatic Guard"} if has_nafld else set())
        | ({"Steroid High-GI Guard"} if on_steroid else set())
    )

    return {
        "patient_id": patient_id,
        "summary": {
            "current_tir_pct": current_tir,
            "projected_tir_pct": projected_tir,
            "projected_tir_gain_pct": round(projected_tir - current_tir, 1),
            "urgent_med_alerts": len(urgent_med_actions),
            "active_safety_shields": active_shields,
            "top_priorities": top_priorities[:4],
        },
        "nutrition": {
            "daily_targets": {
                "calories_kcal": daily_kcal,
                "carbs_g_min": daily_carb_min,
                "carbs_g_max": daily_carb_max,
                "carbs_per_meal_max_g": meal_carb_cap,
                "fiber_g_min": daily_fiber_min,
                "fiber_per_meal_min_g": fiber_per_meal,
                "protein_g_min": prot_min,
                "protein_g_max": prot_max,
                "protein_note": prot_note,
                "healthy_fat_g_max": healthy_fat_max,
                "preferred_gi": preferred_gi,
                "carb_cap_reason": carb_cap_reason,
            },
            "meal_plan_by_session": meal_plan_by_session,
            "smart_swaps": smart_swaps,
            "foods_to_prioritize": foods_to_prioritize,
            "foods_to_avoid": foods_to_avoid,
        },
        "physical_activity": {
            "current_daily_steps": int(round(avg_steps)),
            "target_daily_steps": target_steps,
            "step_delta": step_delta,
            "weekly_aerobic_minutes": weekly_aerobic,
            "strength_sessions_per_week": strength_sessions,
            "intensity_level": intensity,
            "post_meal_walk": {
                "trigger_session": trigger_label,
                "start_after_minutes": 15,
                "duration_minutes": walk_mins,
                "target_steps": walk_steps,
                "estimated_peak_drop_mg_dl": int(est_drop),
            },
            "exercise_types": exercise_types,
            "safety_guardrails": activity_guardrails,
        },
        "medication": {
            "urgent_actions": urgent_med_actions,
            "caution_adjustments": caution_med_actions,
            "cross_disease_interactions": cross_disease_notes,
            "active_regimen_guidance": cleared_med_guidance,
            "custom_orders": [],
            "clinical_disclaimer": (
                "Generated from Pellet OWL 2 SWRL clinical safety rules and patient labs. "
                "Always confirm medication changes or dose adjustments with the prescribing physician."
            ),
        },
        "sleep_and_stress": {
            "current_sleep_h": round(sleep_h, 1),
            "target_sleep_range": "7.0–8.0 hours",
            "dawn_rise_mg_dl": round(dawn_rise, 1),
            "nocturnal_hypo_count": noct_hypos,
            "status": sleep_status,
            "recommendations": sleep_recs,
        },
        "hydration_and_monitoring": {
            "hydration": {
                "target": hydration_target,
                "fluid_restricted": fluid_restricted,
                "guidance": hydration_note,
            },
            "vitals_targets": vitals_targets,
            "preventive_schedule": preventive_schedule,
        },
        "daily_routine": daily_routine,
        "daily_checklist": daily_checklist,
        "doctor_custom_items": [],
        "customization": {
            "is_customized": False,
            "customized_by": None,
            "updated_at": None,
            "doctor_summary_note": "",
            "safety_warnings": [],
            "raw_overrides": {},
        },
    }


def apply_recommendation_overrides(
    base_recs: dict[str, Any],
    overrides: dict[str, Any] | None,
    layer4a: dict[str, Any],
) -> dict[str, Any]:
    """
    Merge doctor-authored recommendation overrides onto the baseline DIKW recommendations
    while running real-time Pellet SWRL & PHKG allergy/contraindication safety validation.
    """
    merged = copy.deepcopy(base_recs)
    if not overrides:
        return merged

    safety_warnings: list[dict[str, str]] = []
    forb_drugs = set(layer4a.get("forbidden_drugs", []))
    caut_drugs = set(layer4a.get("caution_drugs", []))
    allergies = {a["key"].lower() for a in layer4a.get("allergies", [])}

    # 1. Nutrition daily targets
    dt = merged["nutrition"]["daily_targets"]
    for key in [
        "calories_kcal",
        "carbs_g_min",
        "carbs_g_max",
        "carbs_per_meal_max_g",
        "fiber_g_min",
        "fiber_per_meal_min_g",
        "protein_g_min",
        "protein_g_max",
        "healthy_fat_g_max",
        "preferred_gi",
    ]:
        val = overrides.get(key)
        if val is not None and val != "":
            dt[key] = val

    if dt["carbs_per_meal_max_g"] > 75:
        safety_warnings.append(
            {
                "severity": "warning",
                "rule": "SWRL Rule 3A (High_Carb_Meal)",
                "message": (
                    f"Custom per-meal carb cap ({dt['carbs_per_meal_max_g']}g) exceeds the 75g SWRL Rule 3A threshold."
                ),
            }
        )
    if dt["carbs_per_meal_max_g"] > 50 and dt["fiber_per_meal_min_g"] < 8:
        safety_warnings.append(
            {
                "severity": "warning",
                "rule": "SWRL Rule 3B (Low_Fiber_Risk_Meal)",
                "message": (
                    f"Per-meal carb cap ({dt['carbs_per_meal_max_g']}g > 50g) paired with fiber min "
                    f"({dt['fiber_per_meal_min_g']}g < 8g) may trigger rapid glycemic surges."
                ),
            }
        )

    # Per-session meal plan overrides
    sess_ov = overrides.get("session_overrides") or {}
    for meal in merged["nutrition"]["meal_plan_by_session"]:
        ov = sess_ov.get(meal["code"])
        if not ov:
            continue
        if ov.get("target_carbs_g") is not None:
            meal["target_carbs_g"] = int(round(float(ov["target_carbs_g"])))
            if meal["target_carbs_g"] > 75:
                safety_warnings.append(
                    {
                        "severity": "warning",
                        "rule": "SWRL Rule 3A",
                        "message": f"{meal['session']} target ({meal['target_carbs_g']}g) exceeds 75g high-carb ceiling.",
                    }
                )
        if ov.get("target_fiber_g") is not None:
            meal["target_fiber_g"] = int(round(float(ov["target_fiber_g"])))
        if ov.get("action_tip"):
            meal["action_tip"] = str(ov["action_tip"]).strip()
        if ov.get("suggested_plate"):
            plate_txt = str(ov["suggested_plate"]).strip()
            meal["suggested_plate"] = plate_txt
            low_p = plate_txt.lower()
            if any("lactose" in a for a in allergies) and any(
                w in low_p for w in ["milk", "cheese", "yogurt", "paneer", "curd", "dairy", "butter"]
            ):
                safety_warnings.append(
                    {
                        "severity": "critical",
                        "rule": "SWRL Allergy Guard (Lactose_Intolerant)",
                        "message": f"{meal['session']} custom plate mentions dairy/lactose for a Lactose-Intolerant patient.",
                    }
                )
            if any("nut" in a for a in allergies) and any(
                w in low_p for w in ["almond", "walnut", "peanut", "cashew", "pistachio", "nut"]
            ):
                safety_warnings.append(
                    {
                        "severity": "critical",
                        "rule": "SWRL Allergy Guard (Nut_Allergy)",
                        "message": f"{meal['session']} custom plate mentions nuts for a Nut-Allergy patient.",
                    }
                )
        meal["doctor_customized"] = True

    # Extra foods to prioritize / avoid
    for food in overrides.get("extra_foods_to_prioritize") or []:
        f_txt = str(food).strip()
        if f_txt:
            merged["nutrition"]["foods_to_prioritize"].insert(
                0, {"name": f_txt, "reason": "Doctor-prescribed nutrition recommendation", "doctor_added": True}
            )
    for food in overrides.get("extra_foods_to_avoid") or []:
        f_txt = str(food).strip()
        if f_txt:
            merged["nutrition"]["foods_to_avoid"].insert(
                0, {"name": f_txt, "reason": "Doctor-added clinical restriction", "doctor_added": True}
            )

    # 2. Physical Activity overrides
    act = merged["physical_activity"]
    if overrides.get("target_daily_steps") is not None:
        act["target_daily_steps"] = int(overrides["target_daily_steps"])
        act["step_delta"] = max(0, act["target_daily_steps"] - int(act["current_daily_steps"]))
    if overrides.get("weekly_aerobic_minutes") is not None:
        act["weekly_aerobic_minutes"] = int(overrides["weekly_aerobic_minutes"])
    if overrides.get("strength_sessions_per_week") is not None:
        act["strength_sessions_per_week"] = int(overrides["strength_sessions_per_week"])
    if overrides.get("intensity_level"):
        act["intensity_level"] = str(overrides["intensity_level"]).strip()

    pmw = act["post_meal_walk"]
    if overrides.get("post_meal_walk_session"):
        pmw["trigger_session"] = str(overrides["post_meal_walk_session"]).strip()
    if overrides.get("post_meal_walk_minutes") is not None:
        pmw["duration_minutes"] = int(overrides["post_meal_walk_minutes"])
    if overrides.get("post_meal_walk_steps") is not None:
        pmw["target_steps"] = int(overrides["post_meal_walk_steps"])
        pmw["estimated_peak_drop_mg_dl"] = int(round((pmw["target_steps"] / 1000.0) * 11.5))

    for note in overrides.get("extra_activity_guardrails") or []:
        n_txt = str(note).strip()
        if n_txt:
            act["safety_guardrails"].insert(0, f"[Doctor Order] {n_txt}")

    # 3. Custom Medication Orders with live Pellet SWRL Drug Safety Check!
    custom_orders = []
    for raw_ord in overrides.get("custom_medication_orders") or []:
        drug_name = str(raw_ord.get("drug", "")).strip()
        if not drug_name:
            continue
        dkey = match_drug_key(drug_name)
        swrl_status = "safe"
        swrl_note = "Cleared by Pellet SWRL ontology"
        rxnorm = DRUG_REGISTRY[dkey]["rxnorm"] if (dkey and dkey in DRUG_REGISTRY) else "Custom"
        if dkey and dkey in DRUG_REGISTRY:
            iri = DRUG_REGISTRY[dkey]["iri_name"]
            if iri in forb_drugs:
                swrl_status = "forbidden"
                swrl_note = f"SWRL HARD BLOCK: {DRUG_REGISTRY[dkey]['display']} is contraindicated for this patient's PHKG!"
                safety_warnings.append(
                    {
                        "severity": "critical",
                        "rule": "Pellet SWRL Drug Contraindication",
                        "message": swrl_note,
                    }
                )
            elif iri in caut_drugs:
                swrl_status = "caution"
                swrl_note = f"SWRL CAUTION: {DRUG_REGISTRY[dkey]['display']} requires organ-clearance dose monitoring."
                safety_warnings.append(
                    {
                        "severity": "warning",
                        "rule": "Pellet SWRL Drug Caution",
                        "message": swrl_note,
                    }
                )
        custom_orders.append(
            {
                "id": raw_ord.get("id") or str(uuid.uuid4())[:8],
                "drug": drug_name,
                "dose": str(raw_ord.get("dose", "")).strip(),
                "timing": str(raw_ord.get("timing", "")).strip(),
                "instruction": str(raw_ord.get("instruction", "")).strip(),
                "rxnorm": rxnorm,
                "swrl_status": swrl_status,
                "swrl_note": swrl_note,
            }
        )
    merged["medication"]["custom_orders"] = custom_orders

    # 4. Sleep & Hydration overrides
    if overrides.get("target_sleep_range"):
        merged["sleep_and_stress"]["target_sleep_range"] = str(overrides["target_sleep_range"]).strip()
    for s_note in overrides.get("extra_sleep_notes") or []:
        stxt = str(s_note).strip()
        if stxt:
            merged["sleep_and_stress"]["recommendations"].insert(0, f"[Doctor Guidance] {stxt}")

    if overrides.get("hydration_target"):
        merged["hydration_and_monitoring"]["hydration"]["target"] = str(overrides["hydration_target"]).strip()

    # 5. Free-form Custom Doctor Recommendations
    custom_items = []
    for item in overrides.get("doctor_custom_items") or []:
        title = str(item.get("title", "")).strip()
        instr = str(item.get("instruction", "")).strip()
        if not title or not instr:
            continue
        custom_items.append(
            {
                "id": item.get("id") or str(uuid.uuid4())[:8],
                "category": item.get("category", "general"),
                "priority": item.get("priority", "routine"),
                "title": title,
                "instruction": instr,
            }
        )
    merged["doctor_custom_items"] = custom_items

    # 6. Extra Checklist Items added by Doctor
    for idx, chk in enumerate(overrides.get("extra_checklist_items") or []):
        c_txt = str(chk).strip()
        if c_txt:
            merged["daily_checklist"].insert(
                0,
                {
                    "id": f"doc_chk_{idx}_{abs(hash(c_txt)) % 10000}",
                    "category": "doctor",
                    "label": f"[Doctor] {c_txt}",
                },
            )

    # Update top summary priorities if doctor added a summary note
    doc_note = str(overrides.get("doctor_summary_note") or "").strip()
    if doc_note:
        merged["summary"]["top_priorities"].insert(
            0,
            {
                "pillar": "Physician Order",
                "urgency": "high",
                "headline": doc_note,
            },
        )
        merged["summary"]["top_priorities"] = merged["summary"]["top_priorities"][:4]

    merged["customization"] = {
        "is_customized": True,
        "customized_by": overrides.get("customized_by") or "Attending Physician",
        "updated_at": overrides.get("updated_at"),
        "doctor_summary_note": doc_note,
        "safety_warnings": safety_warnings,
        "raw_overrides": overrides,
    }
    return merged
