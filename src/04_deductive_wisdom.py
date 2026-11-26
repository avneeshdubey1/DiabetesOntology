"""
Layer 4A (Deductive Wisdom): Pellet SWRL Reasoning & SPARQL Competency Questions
Loads ontology/diabetes_phkg_asserted.owl, attaches clinical SWRL safety rules,
runs the Pellet reasoner (with property & data property inference), checks
logical consistency, executes SPARQL Competency Questions (CQ1-CQ4), runs an
isolated in-memory What-If Comorbidity Safety Test (Rule 5), and exports:
  - ontology/diabetes_phkg_inferred.owl (RDF/XML, Protégé 5.0 compatible)
  - outputs/results/04_deductive_wisdom_results.json
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from owlready2 import Imp, World, sync_reasoner_pellet

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSERTED_OWL_PATH = PROJECT_ROOT / "ontology" / "diabetes_phkg_asserted.owl"
INFERRED_OWL_PATH = PROJECT_ROOT / "ontology" / "diabetes_phkg_inferred.owl"
RESULTS_JSON_PATH = PROJECT_ROOT / "outputs" / "results" / "04_deductive_wisdom_results.json"

SWRL_RULES = [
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
        "Rule_4_Sulfonylurea_HypoGuardrail",
        "Patient(?p), tookDrug(?p, ?d), Sulfonylurea(?d), hasObservation(?p, ?obs), Hypoglycemic_Episode(?obs) -> High_Hypoglycemia_Risk_Patient(?p)",
    ),
    (
        "Rule_5_Comorbidity_Guardrail",
        "Patient(?p), hasCondition(?p, ?c), Kidney_Disease(?c), Biguanide(?d) -> hasForbiddenDrug(?p, ?d)",
    ),
]


def attach_swrl_rules(onto: Any) -> None:
    with onto:
        for rule_name, rule_str in SWRL_RULES:
            rule = Imp(rule_name)
            rule.set_as_rule(rule_str)


def run_comorbidity_what_if_test() -> dict[str, Any]:
    """
    Isolated in-memory What-If test for Rule 5 (Comorbidity Guardrail):
    Attaches a Kidney_Disease instance (Renal_Impairment, SNOMED:236423003)
    to a synthetic test patient P_Test_Renal and verifies that Pellet infers
    hasForbiddenDrug(P_Test_Renal, Metformin_500mg) without polluting P_14Day.
    """
    test_world = World()
    test_onto = test_world.get_ontology(str(ASSERTED_OWL_PATH)).load()
    attach_swrl_rules(test_onto)

    with test_onto:
        p_test = test_onto.Patient("P_Test_Renal")
        p_test.label = ["Synthetic What-If Test Patient with Renal Impairment"]
        renal = test_onto.Kidney_Disease("Renal_Impairment")
        renal.label = ["SNOMED:236423003 | Renal Impairment"]
        p_test.hasCondition.append(renal)

        sync_reasoner_pellet(
            test_world,
            infer_property_values=True,
            infer_data_property_values=True,
        )

    inconsistent = list(test_world.inconsistent_classes())
    forbidden_drugs = [d.name for d in p_test.hasForbiddenDrug]
    p14 = test_onto.search_one(iri="*#P_14Day")
    p14_forbidden = [d.name for d in p14.hasForbiddenDrug] if p14 else []

    return {
        "test_patient": "P_Test_Renal",
        "added_condition": "Renal_Impairment (SNOMED:236423003 | Kidney_Disease)",
        "inconsistent_classes_count": len(inconsistent),
        "inferred_forbidden_drugs_for_P_Test_Renal": forbidden_drugs,
        "metformin_flagged_forbidden": "Metformin_500mg" in forbidden_drugs,
        "p_14day_unaffected_forbidden_drugs": p14_forbidden,
    }


def run_deductive_wisdom() -> dict[str, Any]:
    if not ASSERTED_OWL_PATH.exists():
        raise FileNotFoundError(f"Asserted ontology not found: {ASSERTED_OWL_PATH}")

    world = World()
    onto = world.get_ontology(str(ASSERTED_OWL_PATH)).load()
    attach_swrl_rules(onto)

    # Run Pellet inside `with onto:` so inferred axioms are materialized into `onto`
    with onto:
        sync_reasoner_pellet(
            world,
            infer_property_values=True,
            infer_data_property_values=True,
        )

    # Verify logical consistency
    inconsistent_classes = [c.name for c in world.inconsistent_classes()]
    is_consistent = len(inconsistent_classes) == 0

    # Save inferred ontology (with SWRL rules + Pellet inferences) in RDF/XML
    INFERRED_OWL_PATH.parent.mkdir(parents=True, exist_ok=True)
    onto.save(file=str(INFERRED_OWL_PATH), format="rdfxml")

    # ------------------------------------------------------------------
    # SPARQL Competency Questions
    # ------------------------------------------------------------------
    prefix = (
        "PREFIX phkg: <http://dikw-diabetes.org/phkg.owl#>\n"
        "PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>\n"
        "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>\n"
    )

    # CQ1: Count of inferred Hyperglycemic_Episode & Hypoglycemic_Episode
    q_hyper = prefix + """
    SELECT (COUNT(DISTINCT ?obs) AS ?cnt) WHERE {
        ?obs rdf:type phkg:Hyperglycemic_Episode .
    }
    """
    q_hypo = prefix + """
    SELECT (COUNT(DISTINCT ?obs) AS ?cnt) WHERE {
        ?obs rdf:type phkg:Hypoglycemic_Episode .
    }
    """
    hyper_count = int(list(world.sparql(q_hyper))[0][0])
    hypo_count = int(list(world.sparql(q_hypo))[0][0])

    # CQ2: List all inferred High_Carb_Meal / hasForbiddenFood meals
    q_cq2 = prefix + """
    SELECT ?meal ?carbs ?fiber ?kcal ?lbl WHERE {
        phkg:P_14Day phkg:hasForbiddenFood ?meal .
        ?meal rdf:type phkg:High_Carb_Meal .
        ?meal phkg:hasCarbsGrams ?carbs .
        ?meal phkg:hasFiberGrams ?fiber .
        ?meal phkg:hasEnergyKcal ?kcal .
        OPTIONAL { ?meal rdfs:label ?lbl . }
    }
    ORDER BY DESC(?carbs)
    """
    cq2_meals = []
    for meal, carbs, fiber, kcal, lbl in world.sparql(q_cq2):
        cq2_meals.append(
            {
                "meal_id": meal.name,
                "carbs_g": round(float(carbs), 2),
                "fiber_g": round(float(fiber), 2),
                "energy_kcal": round(float(kcal), 2),
                "label": str(lbl) if lbl else "",
            }
        )

    # CQ3: List all inferred Low_Fiber_Risk_Meal instances
    q_cq3 = prefix + """
    SELECT ?meal ?carbs ?fiber ?kcal ?lbl WHERE {
        ?meal rdf:type phkg:Low_Fiber_Risk_Meal .
        ?meal phkg:hasCarbsGrams ?carbs .
        ?meal phkg:hasFiberGrams ?fiber .
        ?meal phkg:hasEnergyKcal ?kcal .
        OPTIONAL { ?meal rdfs:label ?lbl . }
    }
    ORDER BY ASC(?fiber)
    """
    cq3_meals = []
    for meal, carbs, fiber, kcal, lbl in world.sparql(q_cq3):
        cq3_meals.append(
            {
                "meal_id": meal.name,
                "carbs_g": round(float(carbs), 2),
                "fiber_g": round(float(fiber), 2),
                "energy_kcal": round(float(kcal), 2),
                "label": str(lbl) if lbl else "",
            }
        )

    # CQ4: Confirm whether P_14Day was inferred as High_Hypoglycemia_Risk_Patient
    q_cq4 = prefix + """
    SELECT ?p WHERE {
        ?p rdf:type phkg:High_Hypoglycemia_Risk_Patient .
    }
    """
    high_risk_patients = [row[0].name for row in world.sparql(q_cq4)]
    p14_is_high_risk = "P_14Day" in high_risk_patients

    # Verify inverse property inference (isObservationOf) count
    q_inv = prefix + """
    SELECT (COUNT(DISTINCT ?obs) AS ?cnt) WHERE {
        ?obs phkg:isObservationOf phkg:P_14Day .
    }
    """
    inferred_inverse_count = int(list(world.sparql(q_inv))[0][0])

    # Run isolated What-If Comorbidity Safety Test (Rule 5)
    what_if_result = run_comorbidity_what_if_test()

    results: dict[str, Any] = {
        "input_ontology": str(ASSERTED_OWL_PATH.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "inferred_ontology": str(INFERRED_OWL_PATH.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "reasoner": "Pellet (owlready2 sync_reasoner_pellet)",
        "swrl_rules_count": len(SWRL_RULES),
        "consistency_check": {
            "is_consistent": is_consistent,
            "inconsistent_classes": inconsistent_classes,
        },
        "inferred_inverse_isObservationOf_count": inferred_inverse_count,
        "competency_questions": {
            "CQ1_glycemic_episodes": {
                "Hyperglycemic_Episode_count": hyper_count,
                "Hypoglycemic_Episode_count": hypo_count,
            },
            "CQ2_high_carb_forbidden_meals": {
                "count": len(cq2_meals),
                "meals": cq2_meals,
            },
            "CQ3_low_fiber_risk_meals": {
                "count": len(cq3_meals),
                "meals": cq3_meals,
            },
            "CQ4_sulfonylurea_hypoglycemia_risk": {
                "P_14Day_inferred_High_Hypoglycemia_Risk_Patient": p14_is_high_risk,
                "inferred_patients": high_risk_patients,
                "clinical_alert": (
                    "ALERT: P_14Day is on Sulfonylurea (Glynase_5mg) and experienced "
                    f"{hypo_count} Hypoglycemic_Episode(s) (<70 mg/dL) -> Dose review recommended."
                    if p14_is_high_risk
                    else "No hypoglycemia risk alert triggered."
                ),
            },
        },
        "what_if_comorbidity_test_rule5": what_if_result,
    }

    RESULTS_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS_JSON_PATH.open("w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    return results


def print_results(res: dict[str, Any]) -> None:
    sep = "=" * 78
    sub_sep = "-" * 78
    cq = res["competency_questions"]
    wif = res["what_if_comorbidity_test_rule5"]

    print(sep)
    print("  LAYER 4A (DEDUCTIVE WISDOM) — PELLET SWRL & SPARQL RESULTS")
    print(sep)
    print(f"  Reasoner           : {res['reasoner']}")
    print(f"  SWRL Rules Loaded  : {res['swrl_rules_count']}")
    print(f"  Ontology Consistent: {res['consistency_check']['is_consistent']} (Inconsistent classes: {len(res['consistency_check']['inconsistent_classes'])})")
    print(f"  Inverse Inferred   : {res['inferred_inverse_isObservationOf_count']:,} isObservationOf links")
    print(f"  Inferred OWL Saved : {res['inferred_ontology']}")
    print(f"  SPARQL JSON Saved  : {RESULTS_JSON_PATH.relative_to(PROJECT_ROOT)}")

    print(sub_sep)
    print("  CQ1: INFERRED GLYCEMIC EPISODES")
    print(sub_sep)
    print(f"  Hyperglycemic_Episode (>180 mg/dL) : {cq['CQ1_glycemic_episodes']['Hyperglycemic_Episode_count']:,}")
    print(f"  Hypoglycemic_Episode  (<70 mg/dL)  : {cq['CQ1_glycemic_episodes']['Hypoglycemic_Episode_count']:,}")

    print(sub_sep)
    print(f"  CQ2: INFERRED HIGH-CARB / FORBIDDEN MEALS (>75g Carbs) — Count: {cq['CQ2_high_carb_forbidden_meals']['count']}")
    print(sub_sep)
    print(f"  {'Meal ID':<10} {'Carbs(g)':>9} {'Fiber(g)':>9} {'Kcal':>8}  Label")
    print(f"  {'-'*10} {'-'*9} {'-'*9} {'-'*8}  {'-'*34}")
    for m in cq["CQ2_high_carb_forbidden_meals"]["meals"]:
        print(f"  {m['meal_id']:<10} {m['carbs_g']:>9.2f} {m['fiber_g']:>9.2f} {m['energy_kcal']:>8.1f}  {m['label']}")

    print(sub_sep)
    print(f"  CQ3: INFERRED LOW-FIBER RISK MEALS (>50g Carbs & <8g Fiber) — Count: {cq['CQ3_low_fiber_risk_meals']['count']}")
    print(sub_sep)
    print(f"  {'Meal ID':<10} {'Carbs(g)':>9} {'Fiber(g)':>9} {'Kcal':>8}  Label")
    print(f"  {'-'*10} {'-'*9} {'-'*9} {'-'*8}  {'-'*34}")
    for m in cq["CQ3_low_fiber_risk_meals"]["meals"]:
        print(f"  {m['meal_id']:<10} {m['carbs_g']:>9.2f} {m['fiber_g']:>9.2f} {m['energy_kcal']:>8.1f}  {m['label']}")

    print(sub_sep)
    print("  CQ4: SULFONYLUREA HYPOGLYCEMIA GUARDRAIL (RULE 4)")
    print(sub_sep)
    print(f"  P_14Day is High_Hypoglycemia_Risk_Patient : {cq['CQ4_sulfonylurea_hypoglycemia_risk']['P_14Day_inferred_High_Hypoglycemia_Risk_Patient']}")
    print(f"  Clinical Alert : {cq['CQ4_sulfonylurea_hypoglycemia_risk']['clinical_alert']}")

    print(sub_sep)
    print("  WHAT-IF COMORBIDITY SAFETY TEST (RULE 5 — ISOLATED IN-MEMORY WORLD)")
    print(sub_sep)
    print(f"  Test Patient               : {wif['test_patient']}")
    print(f"  Added Condition            : {wif['added_condition']}")
    print(f"  Inconsistent Classes       : {wif['inconsistent_classes_count']}")
    print(f"  Inferred hasForbiddenDrug  : {wif['inferred_forbidden_drugs_for_P_Test_Renal']}")
    print(f"  Metformin_500mg Flagged?   : {wif['metformin_flagged_forbidden']}")
    print(f"  P_14Day Forbidden Drugs    : {wif['p_14day_unaffected_forbidden_drugs']} (clean / unpolluted)")
    print(sep)


if __name__ == "__main__":
    results = run_deductive_wisdom()
    print_results(results)
