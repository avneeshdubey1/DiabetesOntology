# Manuscript Tables — DIKW-Driven Diabetes Ontology & Self-Calibrating Digital Twin

Auto-generated from verified pipeline outputs (`01_audit_summary.json`, `04_deductive_wisdom_results.json`, `05_predictive_twin_results.json`, `07_ablation_benchmark_results.json`).

---

## Table 1: 14-Day Continuous Glucose Monitoring (CGM) Dataset Audit (Layer 1)

| Category | Metric | Value | Notes / Clinical Standard |
| :--- | :--- | :---: | :--- |
| **Timeline** | Total CGM Readings | 1,385 | 2024-02-07 13:59 to 2024-02-21 23:59 (14.42 days) |
| **Data Quality** | Missing Glucose / Interval Gaps | 0 / 0 | Strictly uniform 15-min sampling interval |
| **Glycemia** | Mean ± SD Glucose (mg/dL) | 114.76 ± 31.35 | Median: 104.0, Range: [57, 246] |
| **Glycemia** | Time-in-Range (70–180 mg/dL) | 93.07% | 1,289 readings (ADA target ≥ 70%) |
| **Glycemia** | Hyperglycemia (>180 mg/dL) | 6.21% | 86 episodes |
| **Glycemia** | Hypoglycemia (<70 mg/dL) | 0.72% | 10 episodes (Level-2 <54 mg/dL: 0) |
| **Nutrition** | Total Meal Sessions | 57 | B=14, L=14, E=14, D=15 |
| **Nutrition** | Mean Meal Carbs / Fiber / Energy | 53.78 g / 9.70 g / 366.1 kcal | Highest carb session: Lunch (76.73 g avg) |
| **Therapy** | Glipizide — GLYNASE 5 mg (RxNorm:4821) | 29 doses | Sulfonylurea (total 145 mg) |
| **Therapy** | Metformin — METFORMIN 500 mg (RxNorm:6809) | 27 doses | Biguanide (total 13500 mg) |
| **Therapy** | Vildagliptin — VILDA 50 mg (RxNorm:596554) | 29 doses | DPP-4 Inhibitor (total 1450 mg) |

---

## Table 2: OWL 2 / Pellet SWRL Deductive Reasoning & Competency Questions (Layer 4A)

| Competency Question | SWRL Rule(s) | Inferred Result | Clinical Safety Interpretation |
| :--- | :--- | :---: | :--- |
| **Consistency** | All 6 Rules + Disjointness | **Consistent** (0 errors) | 15 classes, 7 object props, 6 functional data props, 1,447 clinical individuals |
| **CQ1** (Glycemic Episodes) | Rules 1 & 2 | **86** Hyper / **10** Hypo | 100% concordance with Layer 1 CGM ground truth |
| **CQ2** (Forbidden Meals) | Rule 3A (`Carbs > 75g`) | **9** meals (`hasForbiddenFood`) | Top offender: `Meal_08` (Lunch, 94.2 g carbs, 237 mg/dL peak) |
| **CQ3** (Low-Fiber Carb Risk) | Rule 3B (`Carbs > 50g ∧ Fiber < 8g`) | **7** meals (`Low_Fiber_Risk_Meal`) | All 7 occurred during Breakfast sessions (6.1–7.9 g fiber) |
| **CQ4** (Sulfonylurea Safety) | Rule 4 (`Sulfonylurea ∧ Hypo`) | **`P_14Day` Flagged** (`True`) | `High_Hypoglycemia_Risk_Patient` → Glynase 5 mg dose review alert |
| **What-If Rule 5** (Renal Safety) | Rule 5 (`Kidney_Disease ∧ Biguanide`) | **`Metformin_500mg` Blocked** | Isolated `P_Test_Renal` (`SNOMED:236423003`) → `hasForbiddenDrug(Metformin_500mg)` |

---

## Table 3: Zero-Leakage Feature Ablation & Multi-Model Benchmark (Days 4–14, Walk-Forward)

### Table 3A: PHKG Feature Ablation Study (`Ridge(alpha=10.0)`, Hourly Online Recalibration)

| Configuration | Feature Set | # Features | 30-Min RMSE (mg/dL) | 30-Min R² | 60-Min RMSE (mg/dL) | 60-Min MAE (mg/dL) | 60-Min R² |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Config A** | CGM-Only Baseline (lags, deltas, time-of-day) | 9 | 11.51 | 0.8553 | 20.35 | 14.13 | 0.5440 |
| **Config B** | CGM + KG Meals (rolling nutrients 1h/2h/3h) | 24 | 8.23 | 0.9261 | 17.11 | 12.10 | 0.6777 |
| **Config C** | KG Physiological (+ OWL Drug Class doses) | 33 | 6.89 | 0.9482 | 15.21 | 10.68 | 0.7452 |
| **Config D** | **Full Neuro-Symbolic PHKG** (+ 5 Pellet SWRL features) | **38** | **6.77** | **0.9499** | **15.03** | **10.62** | **0.7512** |
| **Config D + CL** | **Closed-Loop KG-Calibrated Twin** (Dual-Action Residual Reasoning) | **38** | **6.76** | **0.9500** | **14.98** | **10.58** | **0.7529** |

### Table 3B: Multi-Model 60-Min Horizon Benchmark (Full 38 Neuro-Symbolic PHKG Features, Hourly Recalibration)

| Model Family | 60-Min RMSE (mg/dL) | 60-Min MAE (mg/dL) | 60-Min R² | Avg Recalibration Latency (ms) | vs. Sarani Rad et al. (19.83 mg/dL) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Ridge(alpha=10.0) [Linear Regularized] | 15.03 | 10.62 | 0.7512 | 2.78 ms | -4.80 mg/dL |
| RandomForestRegressor [Tree Ensemble] | 11.57 | 6.83 | 0.8525 | 255.95 ms | -8.26 mg/dL |
| GradientBoostingRegressor [Boosted Trees] | 11.86 | 7.81 | 0.8450 | 179.76 ms | -7.97 mg/dL |
| MLPRegressor [Neural Network] | 14.55 | 9.60 | 0.7668 | 827.61 ms | -5.28 mg/dL |

---

## Table 4: Pellet-Vetted 'What-If' Safe Meal Simulation (`Meal_08`, 3-Hour Post-Meal Window)

| Scenario | Carbs (g) | Fiber (g) | Energy (kcal) | Pellet SWRL Status | 3-Hr Peak Glucose (mg/dL) | 3-Hr Time-in-Range (%) |
| :--- | :---: | :---: | :---: | :--- | :---: | :---: |
| **Actual `Meal_08`** (2024-02-09 13:44, Lunch) | 94.2 | 11.3 | 618.4 | FORBIDDEN (Violates Rule 3A) | 237.00 | 30.77% |
| **Digital Twin Safe Meal Swap** | 45.0 | 15.0 | 421.6 | APPROVED (Rules 3A & 3B) | **180.37** | **92.31%** |
| **Projected Clinical Improvement** | −49.2 | +3.7 | −196.8 | Guardrail-Compliant | **−56.63 mg/dL** | **+61.54%** |
