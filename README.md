# DIKW-Driven Diabetes Ontology & Self-Calibrating Digital Twin (14-Day CGM)

A reproducible, strictly layered **Data → Information → Knowledge → Wisdom (DIKW)** pipeline combining **HL7 FHIR R5**, an **OWL 2 Personal Health Knowledge Graph (PHKG)** with **Pellet SWRL** deductive clinical safety guardrails, an **online self-calibrating glucose forecasting Digital Twin**, and an interactive **Streamlit + PyVis** clinical explorer.

## Project Structure

```text
diabetes-dikw-digital-twin/
├── data/
│   ├── raw/CGM_14Day_Continued_Dataset-v2.xlsx      # Read-only 14-day CGM dataset (1,385 rows)
│   └── standardized/patient_14day_fhir.json         # Layer 2: Validated HL7 FHIR R5 Bundle (1,529 resources)
├── ontology/
│   ├── diabetes_phkg_asserted.owl                   # Layer 3: OWL 2 PHKG (1,532 clinical individuals)
│   ├── diabetes_phkg_inferred.owl                   # Layer 4A: Pellet SWRL inferred ontology (Protégé 5.0 ready)
│   └── diabetes_phkg_calibrated.owl                 # Layer 4B: Closed-loop calibrated PHKG with SWRL Rules 6A–6H
├── src/
│   ├── 01_data_audit.py                             # Layer 1: Raw CGM, meal, and medication audit
│   ├── 02_fhir_standardize.py                       # Layer 2: HL7 FHIR R5 standardization & validation
│   ├── 03_build_phkg.py                             # Layer 3: OWL 2 PHKG construction (owlready2)
│   ├── 04_deductive_wisdom.py                       # Layer 4A: Pellet SWRL reasoning + SPARQL CQs
│   ├── 05_predictive_twin.py                        # Layer 4B: Self-calibrating Twin & What-If simulator
│   ├── 06_explorer_app.py                           # Interactive Streamlit + PyVis clinical dashboard
│   └── 07_ablation_benchmark.py                     # PHKG feature ablation, multi-model benchmark & paper tables
├── outputs/
│   ├── results/                                     # JSON metrics & PAPER_TABLES.md
│   └── figures/                                     # 300-DPI publication figures (fig1–fig4)
├── PROJECT_BLUEPRINT.md
├── requirements.txt
└── README.md
```

## Prerequisites & Installation
- **Python 3.11+**
- **Java Runtime (JDK 11–24)** on `PATH` for the `owlready2` Pellet reasoner (`owlready2==0.49` pinned for JDK 24 compatibility)

```powershell
git clone https://github.com/avneeshdubey1/DiabetesOntology.git
cd DiabetesOntology
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

## Full 7-Script Reproduction Pipeline

Run all scripts sequentially from the repository root inside `.venv`:

```powershell
# Stage 1 — Layer 1 (Data Audit) & Layer 2 (HL7 FHIR R5 Standardization)
.\.venv\Scripts\python.exe src/01_data_audit.py
.\.venv\Scripts\python.exe src/02_fhir_standardize.py

# Stage 2 — Layer 3 (OWL 2 PHKG) & Layer 4A (Pellet SWRL Reasoning + SPARQL CQs)
.\.venv\Scripts\python.exe src/03_build_phkg.py
.\.venv\Scripts\python.exe src/04_deductive_wisdom.py

# Stage 3 — Layer 4B (Self-Calibrating Digital Twin & Pellet-Vetted What-If Simulator)
.\.venv\Scripts\python.exe src/05_predictive_twin.py

# Stage 5 — PHKG Feature Ablation, Multi-Model Benchmark & Manuscript Tables
.\.venv\Scripts\python.exe src/07_ablation_benchmark.py

# Stage 4 — Launch Interactive Streamlit + PyVis Clinical Explorer
.\.venv\Scripts\streamlit.exe run src/06_explorer_app.py
```

## Clinical Terminology Standards
- **Type 2 Diabetes Mellitus**: SNOMED CT `44054006`
- **Renal Impairment (What-If Comorbidity Guardrail)**: SNOMED CT `236423003`
- **Blood Glucose (mg/dL)**: LOINC `14749-6`
- **Glipizide (GLYNASE 5 mg — Sulfonylurea)**: RxNorm `4821`
- **Metformin (METFORMIN 500 mg — Biguanide)**: RxNorm `6809`
- **Vildagliptin (VILDA 50 mg — DPP-4 Inhibitor)**: RxNorm `596554`
