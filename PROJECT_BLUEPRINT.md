# Project Blueprint: DIKW-Driven Diabetes Ontology & Digital Twin (14-Day CGM)

## Dataset Specification
- File: `data/raw/CGM_14Day_Continued_Dataset-v2.xlsx`
- Primary Sheet: `CGM_Data` (1,385 rows, 15-min intervals); Secondary Sheet: `Daily_Summary`
- Exact Columns:
  - `Time` (YYYY/MM/DD HH:MM)
  - `Historic Glucose (mg/dL)`
  - `session` (`B` = Breakfast, `L` = Lunch, `E` = Evening Snack, `D` = Dinner; NaN when no meal)
  - `Total Energy (Kcal)`, `Protein_g`, `Carbohydrates by difference_g`, `Total Fat_g`, `Total Dietary Fibre_g`
  - `Drug-1 - GLYNASE` (0 or 5 mg)
  - `Drug-2 - METFORMIN` (0 or 500 mg)
  - `Drug-3 - VILDA` (0 or 50 mg)

## Core Architecture (Strict DIKW Layer Separation)
1. Layer 1 (Data): Audit `CGM_Data` in `data/raw/`. Compute baseline Time-in-Range (70–180 mg/dL), Hyperglycemia (>180 mg/dL), Hypoglycemia (<70 mg/dL), meal counts, and drug dose counts. Never modify raw files.
2. Layer 2 (Information): Standardize into HL7 FHIR JSON bundles (`Patient`, `Observation`, `NutritionIntake`, `MedicationAdministration`) in `data/standardized/` using:
   - Type 2 Diabetes Mellitus: SNOMED CT `44054006`
   - Blood Glucose (mg/dL): LOINC `14749-6`
   - Glipizide (GLYNASE 5mg — Sulfonylurea): RxNorm `4821`
   - Metformin (METFORMIN 500mg — Biguanide): RxNorm `6809`
   - Vildagliptin (VILDA 50mg — DPP-4 Inhibitor): RxNorm `596554`
3. Layer 3 (Knowledge): Build the Personal Health Knowledge Graph (PHKG) in `ontology/diabetes_phkg_asserted.owl` using `owlready2` (RDF/XML format):
   - Classes: `Patient`, `Observation` (`Hyperglycemic_Episode`, `Hypoglycemic_Episode`), `Meal` (`High_Carb_Meal`, `Low_Fiber_Meal`), `Drug` (`Sulfonylurea`, `Biguanide`, `DPP4_Inhibitor`), `Disease`.
   - Enforce Disjointness across drug subclasses, Functional data properties (`hasGlucoseValue`, `hasCarbsGrams`, `hasFiberGrams`, `hasDoseMg`), and Inverse object properties (`hasObservation` <-> `isObservationOf`).
4. Layer 4A (Deductive Wisdom — Safety Guardrail): Run SWRL rules via Pellet Reasoner (`sync_reasoner_pellet(infer_property_values=True, infer_data_property_values=True)`):
   - Rule 1 (Hyperglycemia): `hasGlucoseValue > 180.0` -> `Hyperglycemic_Episode`
   - Rule 2 (Hypoglycemia): `hasGlucoseValue < 70.0` -> `Hypoglycemic_Episode`
   - Rule 3 (High-Carb / Low-Fiber Meal Risk): `Meal` with `hasCarbsGrams > 50.0` and `hasFiberGrams < 5.0` -> `hasForbiddenFood`
   - Rule 4 (Sulfonylurea Hypoglycemia Guardrail): If patient takes `Sulfonylurea` (`GLYNASE`) and has a `Hypoglycemic_Episode` -> flag `High_Hypoglycemia_Risk_Patient` & trigger dose review alert.
   - Rule 5 (Triple-Therapy / Comorbidity Extension): Support optional comorbidity flags (e.g., Renal Impairment SNOMED `236423003` -> `hasForbiddenDrug(Metformin_500mg)`).
5. Layer 4B (Predictive Wisdom — Self-Calibrating Digital Twin):
   - Train a time-series glucose forecasting model (Lag features: past 1–2 hrs CGM, Carbs, Protein, Fat, Fiber, active Glynase/Metformin/Vilda doses) to predict glucose 30–60 mins ahead.
   - Implement **Online / Iterative Error Calibration** (walk-forward validation): predict next window, compare against actual CGM reading, log residual error (`actual - predicted`), and update/recalibrate the patient model iteratively.
   - Export RMSE, MAE, Time-in-Range, and 300-DPI plots to `outputs/figures/`.

## Engineering Rules
- Always run inside `.venv`.
- Keep every stage in a standalone runnable script under `src/` (`01_` through `06_`).
- All `.owl` files must remain 100% loadable in Protégé 5.0.