"""
Seed the DIKW Multi-Patient Workspace from data/raw/MultiPatient_Diabetes_DigitalTwin_Dataset.xlsx
(or any user-supplied workbook path via CLI argument).
Runs the full 4-layer DIKW pipeline + real Pellet SWRL reasoning + Digital Twin training for every patient.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.storage import DEFAULT_COHORT_XLSX, ingest_uploaded_file


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_COHORT_XLSX
    if not target.exists():
        raise FileNotFoundError(f"Dataset file not found: {target}")

    print("=" * 78)
    print(f"  SEEDING MULTI-PATIENT DIKW WORKSPACE FROM: {target.name}")
    print("=" * 78)
    t0 = time.perf_counter()
    raw_bytes = target.read_bytes()
    summaries, logins = ingest_uploaded_file(
        file_bytes=raw_bytes,
        filename=target.name,
        run_pellet=True,
    )
    elapsed = time.perf_counter() - t0
    print(f"\nProcessed {len(summaries)} patients in {elapsed:.1f}s:\n")
    print(
        f"  {'ID':<6} {'Demo':<6} {'TIR%':>6} {'Mean':>6} {'HbA1c':>6} {'eGFR':>5} "
        f"{'ALT':>4} {'RMSE60':>7} {'Score':>6} {'Risk':<9} {'Pellet':<6} {'Forbidden Drugs'}"
    )
    print("  " + "-" * 96)
    for s in summaries:
        forb = ", ".join(s["forbidden_drugs"]) or "None"
        print(
            f"  {s['patient_id']:<6} {str(s['age_years']) + s['sex']:<6} {s['tir_pct']:>5.1f}% "
            f"{s['mean_glucose']:>6.1f} {s['hba1c_pct']:>6.1f} {s['egfr']:>5.0f} "
            f"{s['alt']:>4.0f} {s['twin_rmse_60m']:>7.2f} {s['health_score']:>6d} "
            f"{s['risk_level']:<9} {str(s['pellet_verified']):<6} {forb}"
        )
    print("\nPatient logins created (password: patient123):", [l["username"] for l in logins])
    print("Doctor login: doctor / doctor123")


if __name__ == "__main__":
    main()
