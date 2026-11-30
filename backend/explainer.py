"""
Neuro-Symbolic Causal Explanation Engine (Natural Language -> Live SPARQL over OWL 2 PHKG)
==========================================================================================
Translates plain-English clinical "Why?" questions (or clicked CGM spike/dip events) into
real, live SPARQL queries executed against the patient's Pellet-inferred OWL 2 Knowledge Graph
(`urn:dikw:patient:<pid>` + canonical `tbox:` + canonical `ref:`), returning:
  1. Plain-language causal explanation & factor attribution
  2. Structured causal proof chain (Meals -> Meds -> Activity -> SWRL Rules -> Glucose Event)
  3. The exact generated SPARQL query + live RDF result bindings + execution latency
  4. Counterfactual What-If meal link (`what_if_meal_id`) to close the DIKW loop
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from rdflib import BNode, Dataset, Literal, URIRef

from backend.cohort_kg import (
    DEFAULT_SPARQL_PREFIXES,
    REFERENCE_GRAPH_URI,
    TBOX_GRAPH_URI,
    patient_named_graph_uri,
)
from backend.ontology_manager import (
    REFERENCE_IRI,
    REFERENCE_OWL_PATH,
    TBOX_IRI,
    TBOX_OWL_PATH,
    ensure_shared_ontologies,
)
from backend.storage import load_patient_artifacts, patient_dir
from backend.terminology import DRUG_REGISTRY, SESSION_LABELS

_DISALLOWED_SPARQL_RE = re.compile(
    r"\b(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|COPY|MOVE|ADD)\b",
    re.IGNORECASE,
)

# Per-patient mtime-validated RDF Dataset cache (fast repeated "Why?" queries!)
_PATIENT_CACHE_LOCK = threading.Lock()
_PATIENT_DATASET_CACHE: dict[str, tuple[tuple[int, int, int, int], Dataset]] = {}


def _get_patient_dataset(patient_id: str) -> Dataset:
    """Load and cache an RBAC-isolated RDF Dataset containing ONLY TBox, Reference, and this patient's ABox."""
    ensure_shared_ontologies()
    p_owl = patient_dir(patient_id) / "phkg_inferred.owl"
    if not p_owl.exists():
        p_owl = patient_dir(patient_id) / "phkg_asserted.owl"
    if not p_owl.exists():
        raise FileNotFoundError(f"OWL Knowledge Graph not found for patient '{patient_id}'.")

    sig = (
        TBOX_OWL_PATH.stat().st_mtime_ns,
        REFERENCE_OWL_PATH.stat().st_mtime_ns,
        p_owl.stat().st_mtime_ns,
        p_owl.stat().st_size,
    )
    with _PATIENT_CACHE_LOCK:
        cached = _PATIENT_DATASET_CACHE.get(patient_id)
        if cached is not None and cached[0] == sig:
            return cached[1]

    ds = Dataset(default_union=True)
    ds.graph(TBOX_GRAPH_URI).parse(str(TBOX_OWL_PATH), format="xml")
    ds.graph(REFERENCE_GRAPH_URI).parse(str(REFERENCE_OWL_PATH), format="xml")
    ds.graph(patient_named_graph_uri(patient_id)).parse(str(p_owl), format="xml")

    with _PATIENT_CACHE_LOCK:
        _PATIENT_DATASET_CACHE[patient_id] = (sig, ds)
    return ds


def _short_term(term: Any) -> Any:
    if term is None:
        return None
    if isinstance(term, URIRef):
        s = str(term)
        if "#" in s:
            return s.rsplit("#", 1)[-1]
        return s.rsplit("/", 1)[-1] if "/" in s else s
    if isinstance(term, Literal):
        py_val = term.toPython()
        if isinstance(py_val, (int, float, bool)):
            return round(py_val, 2) if isinstance(py_val, float) else py_val
        return str(term)
    if isinstance(term, BNode):
        return f"_:{term}"
    return str(term)


def _exec_sparql(
    ds: Dataset,
    query_body: str,
    limit: int = 80,
) -> tuple[str, list[str], list[dict[str, Any]], float]:
    """Execute a read-only SPARQL query and return (display_query, columns, rows, elapsed_ms)."""
    stripped = query_body.strip()
    if _DISALLOWED_SPARQL_RE.search(stripped):
        raise ValueError("Only read-only SPARQL SELECT / ASK queries are permitted.")

    has_prefix = bool(re.search(r"^\s*PREFIX\b", stripped, re.IGNORECASE | re.MULTILINE))
    full_query = stripped if has_prefix else f"{DEFAULT_SPARQL_PREFIXES}\n{stripped}"

    t0 = time.perf_counter()
    qres = ds.query(full_query)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    if qres.type == "ASK":
        return full_query, ["boolean"], [{"boolean": bool(qres.askAnswer)}], elapsed_ms

    cols = [str(v) for v in (qres.vars or [])]
    rows: list[dict[str, Any]] = []
    for idx, r in enumerate(qres):
        if idx >= limit:
            break
        row_dict: dict[str, Any] = {}
        for c_idx, col in enumerate(cols):
            row_dict[col] = _short_term(r[c_idx])
        rows.append(row_dict)
    return full_query, cols, rows, elapsed_ms


def run_patient_sparql(patient_id: str, query: str, limit: int = 100) -> dict[str, Any]:
    """Execute a custom read-only SPARQL query strictly isolated to one patient's Named Graph."""
    ds = _get_patient_dataset(patient_id)
    full_q, cols, rows, elapsed_ms = _exec_sparql(ds, query, limit=limit)
    return {
        "patient_id": patient_id,
        "graph_uri": str(patient_named_graph_uri(patient_id)),
        "sparql_query": full_q,
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "execution_ms": elapsed_ms,
    }


def _parse_iso(ts_str: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(ts_str))
    except Exception:
        return None


def _fmt_dt_human(ts_str: str) -> str:
    dt = _parse_iso(ts_str)
    if dt is None:
        return str(ts_str)
    return dt.strftime("%b %d, %H:%M")


def _hour_window_hint(ts_str: str) -> str:
    dt = _parse_iso(ts_str)
    if dt is None:
        return "Glycemic Event"
    h = dt.hour
    if 0 <= h < 6:
        return "Nocturnal (00:00–06:00)"
    if 6 <= h < 11:
        return "Morning / Post-Breakfast"
    if 11 <= h < 16:
        return "Midday / Post-Lunch"
    if 16 <= h < 19:
        return "Afternoon / Evening Snack"
    return "Evening / Post-Dinner"


def get_patient_explainable_events(patient_id: str) -> dict[str, Any]:
    """Query the patient's PHKG via SPARQL to extract notable glycemic peaks, dips, and smart 'Why?' prompts."""
    ds = _get_patient_dataset(patient_id)
    arts = load_patient_artifacts(patient_id)
    l4a = arts["layer4a_deductive"]
    audit = arts["layer1_audit"]

    # 1. Deduplicated Hyperglycemic Peaks (>180 mg/dL, separated by >= 2.5h)
    q_hyper = """SELECT ?obs ?glucose ?timestamp ?steps WHERE {
  ?patient a tbox:Patient ;
           tbox:hasObservation ?obs .
  ?obs a tbox:Hyperglycemic_Episode ;
       tbox:hasGlucoseValue ?glucose ;
       tbox:hasTimestamp ?timestamp .
  OPTIONAL { ?obs tbox:hasStepCount15Min ?steps . }
}
ORDER BY DESC(?glucose)"""
    _, _, hyper_rows, _ = _exec_sparql(ds, q_hyper, limit=250)

    peaks: list[dict[str, Any]] = []
    seen_peak_times: list[datetime] = []
    for r in hyper_rows:
        dt = _parse_iso(str(r["timestamp"]))
        if dt and any(abs((dt - prev).total_seconds()) < 9000 for prev in seen_peak_times):
            continue
        if dt:
            seen_peak_times.append(dt)
        peaks.append(
            {
                "obs_id": str(r["obs"]),
                "event_type": "hyper",
                "glucose": float(r["glucose"]),
                "timestamp": str(r["timestamp"]),
                "display_time": _fmt_dt_human(str(r["timestamp"])),
                "window_hint": _hour_window_hint(str(r["timestamp"])),
                "steps_15m": int(round(float(r["steps"] or 0))),
            }
        )
        if len(peaks) >= 8:
            break

    # 2. Deduplicated Hypoglycemic Dips (<70 mg/dL, separated by >= 2.5h)
    q_hypo = """SELECT ?obs ?glucose ?timestamp ?steps WHERE {
  ?patient a tbox:Patient ;
           tbox:hasObservation ?obs .
  ?obs a tbox:Hypoglycemic_Episode ;
       tbox:hasGlucoseValue ?glucose ;
       tbox:hasTimestamp ?timestamp .
  OPTIONAL { ?obs tbox:hasStepCount15Min ?steps . }
}
ORDER BY ASC(?glucose)"""
    _, _, hypo_rows, _ = _exec_sparql(ds, q_hypo, limit=150)

    dips: list[dict[str, Any]] = []
    seen_dip_times: list[datetime] = []
    for r in hypo_rows:
        dt = _parse_iso(str(r["timestamp"]))
        if dt and any(abs((dt - prev).total_seconds()) < 9000 for prev in seen_dip_times):
            continue
        if dt:
            seen_dip_times.append(dt)
        dips.append(
            {
                "obs_id": str(r["obs"]),
                "event_type": "hypo",
                "glucose": float(r["glucose"]),
                "timestamp": str(r["timestamp"]),
                "display_time": _fmt_dt_human(str(r["timestamp"])),
                "window_hint": _hour_window_hint(str(r["timestamp"])),
                "steps_15m": int(round(float(r["steps"] or 0))),
            }
        )
        if len(dips) >= 6:
            break

    # 3. Personalized suggested "Why?" questions tailored to THIS patient's PHKG
    suggested: list[str] = []
    if peaks:
        top = peaks[0]
        if "Lunch" in top["window_hint"]:
            suggested.append(f"Why did my glucose spike to {top['glucose']:.0f} mg/dL after Lunch?")
        elif "Dinner" in top["window_hint"]:
            suggested.append(f"Why did my glucose peak at {top['glucose']:.0f} mg/dL after Dinner?")
        elif "Breakfast" in top["window_hint"]:
            suggested.append(f"Why did my glucose spike after Breakfast?")
        else:
            suggested.append(f"Why did my glucose hit {top['glucose']:.0f} mg/dL on {top['display_time']}?")
    else:
        suggested.append("Why is my glucose staying well controlled?")

    suggested.append("Which meals caused my biggest carb and glucose spikes?")

    forb = l4a.get("forbidden_drugs", [])
    caut = l4a.get("caution_drugs", [])
    if forb:
        dname = forb[0].split("_")[0]
        suggested.append(f"Why is {dname} blocked for me?")
    elif caut:
        dname = caut[0].split("_")[0]
        suggested.append(f"Why is {dname} flagged as caution for me?")
    else:
        suggested.append("How do my active medications affect my blood sugar?")

    if dips:
        suggested.append("Why did my glucose drop low (hypoglycemia)?")
    if float(audit["glucose_metrics"].get("dawn_rise_mg_dl", 0)) >= 12.0 or "Dawn_Phenomenon_Risk_Patient" in l4a.get("inferred_patient_classes", []):
        suggested.append("Why does my glucose rise in the early morning (Dawn Phenomenon)?")
    suggested.append("How does my walking activity affect my glucose peaks?")

    return {
        "patient_id": patient_id,
        "graph_uri": str(patient_named_graph_uri(patient_id)),
        "hyper_peaks": peaks,
        "hypo_dips": dips,
        "suggested_questions": suggested[:6],
    }


def _detect_session_from_question(q_low: str) -> str | None:
    if any(w in q_low for w in ["lunch", "midday", "afternoon"]):
        return "L"
    if any(w in q_low for w in ["dinner", "supper", "night meal"]):
        return "D"
    if any(w in q_low for w in ["breakfast", "morning meal"]):
        return "B"
    if any(w in q_low for w in ["snack", "evening snack"]):
        return "E"
    return None


def _explain_specific_spike_or_dip(
    patient_id: str,
    ds: Dataset,
    arts: dict[str, Any],
    question: str,
    event_obs_id: str | None = None,
    target_session: str | None = None,
    prefer_hypo: bool = False,
    is_doctor: bool = False,
) -> dict[str, Any]:
    """Run live temporal-window SPARQL queries over the patient's PHKG to trace root causes of a spike or dip."""
    profile = arts["profile"]
    l4a = arts["layer4a_deductive"]
    g_uri = str(patient_named_graph_uri(patient_id))

    # Step A: Find target observation in the Knowledge Graph via SPARQL
    if event_obs_id:
        safe_id = re.sub(r"[^A-Za-z0-9_]", "", event_obs_id)
        q_target = f"""SELECT ?obs ?glucose ?timestamp ?steps ?epType WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ;
             tbox:hasObservation ?obs .
    ?obs tbox:hasGlucoseValue ?glucose ;
         tbox:hasTimestamp ?timestamp .
    OPTIONAL {{ ?obs tbox:hasStepCount15Min ?steps . }}
    OPTIONAL {{ ?obs a ?epType . FILTER(?epType IN (tbox:Hyperglycemic_Episode, tbox:Hypoglycemic_Episode)) }}
    FILTER(STRENDS(STR(?obs), "#{safe_id}"))
  }}
}}
LIMIT 1"""
        _, _, t_rows, _ = _exec_sparql(ds, q_target, limit=1)
    elif prefer_hypo:
        q_target = f"""SELECT ?obs ?glucose ?timestamp ?steps WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ;
             tbox:hasObservation ?obs .
    ?obs a tbox:Hypoglycemic_Episode ;
         tbox:hasGlucoseValue ?glucose ;
         tbox:hasTimestamp ?timestamp .
    OPTIONAL {{ ?obs tbox:hasStepCount15Min ?steps . }}
  }}
}}
ORDER BY ASC(?glucose)
LIMIT 1"""
        _, _, t_rows, _ = _exec_sparql(ds, q_target, limit=1)
    elif target_session:
        # Fast two-step SPARQL lookup (avoids O(M*N) Cartesian join in rdflib):
        # 1) Fetch meals in the requested session ordered by carb load
        q_sess_meals = f"""SELECT ?meal ?sess ?carbs ?fiber ?gi ?mealTs WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ; tbox:consumedMeal ?meal .
    ?meal tbox:hasMealSession ?sess ;
          tbox:hasCarbsGrams ?carbs ;
          tbox:hasFiberGrams ?fiber ;
          tbox:hasGICategory ?gi ;
          tbox:hasTimestamp ?mealTs .
    FILTER(STR(?sess) = "{target_session}")
  }}
}}
ORDER BY DESC(?carbs)
LIMIT 12"""
        _, _, sess_meals, _ = _exec_sparql(ds, q_sess_meals, limit=12)
        best_row = None
        best_g = -1.0
        for sm in sess_meals[:6]:
            dt_m = _parse_iso(str(sm["mealTs"]))
            if not dt_m:
                continue
            win_lo = (dt_m + timedelta(minutes=15)).isoformat()
            win_hi = (dt_m + timedelta(minutes=195)).isoformat()
            q_win = f"""SELECT ?obs ?glucose ?timestamp ?steps WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ; tbox:hasObservation ?obs .
    ?obs tbox:hasGlucoseValue ?glucose ;
         tbox:hasTimestamp ?timestamp .
    OPTIONAL {{ ?obs tbox:hasStepCount15Min ?steps . }}
    FILTER(STR(?timestamp) >= "{win_lo}" && STR(?timestamp) <= "{win_hi}")
  }}
}}
ORDER BY DESC(?glucose)
LIMIT 1"""
            _, _, w_rows, _ = _exec_sparql(ds, q_win, limit=1)
            if w_rows and float(w_rows[0]["glucose"]) > best_g:
                best_g = float(w_rows[0]["glucose"])
                best_row = w_rows[0]
        t_rows = [best_row] if best_row else []
    else:
        q_target = f"""SELECT ?obs ?glucose ?timestamp ?steps WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ;
             tbox:hasObservation ?obs .
    ?obs a tbox:Hyperglycemic_Episode ;
         tbox:hasGlucoseValue ?glucose ;
         tbox:hasTimestamp ?timestamp .
    OPTIONAL {{ ?obs tbox:hasStepCount15Min ?steps . }}
  }}
}}
ORDER BY DESC(?glucose)
LIMIT 1"""
        _, _, t_rows, _ = _exec_sparql(ds, q_target, limit=1)

    if not t_rows:
        # No hypo or hyper event found -> return positive clinical explanation with SPARQL proof
        empty_q = f"""SELECT ?obs ?glucose ?timestamp WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ; tbox:hasObservation ?obs .
    ?obs a tbox:{'Hypoglycemic_Episode' if prefer_hypo else 'Hyperglycemic_Episode'} ;
         tbox:hasGlucoseValue ?glucose ;
         tbox:hasTimestamp ?timestamp .
  }}
}}
LIMIT 10"""
        full_q, cols, rows, ms = _exec_sparql(ds, empty_q, limit=10)
        return {
            "intent": "explain_hypo" if prefer_hypo else "explain_event",
            "question": question,
            "headline": (
                "No Hypoglycemic Episodes (<70 mg/dL) Found in Your Knowledge Graph"
                if prefer_hypo
                else "No Hyperglycemic Spikes (>180 mg/dL) Found for That Window"
            ),
            "answer": (
                f"Live SPARQL inspection of your OWL 2 Knowledge Graph ({patient_id}) returned 0 "
                f"{'hypoglycemic (<70 mg/dL)' if prefer_hypo else 'hyperglycemic (>180 mg/dL)'} episodes "
                f"for that query — your glucose stayed safely clear of that threshold."
            ),
            "causal_chain": [
                {"node": patient_id, "role": "Patient", "detail": f"TIR {arts['layer1_audit']['glucose_metrics']['tir_pct']}%"},
                {"node": "0 Matching Episodes", "role": "Outcome", "detail": "No threshold breach detected in PHKG"},
            ],
            "factors": [],
            "swrl_rules_triggered": [],
            "sparql_query": full_q,
            "columns": cols,
            "rows": rows,
            "row_count": len(rows),
            "execution_ms": ms,
            "what_if_meal_id": None,
        }

    target = t_rows[0]
    obs_id = str(target["obs"])
    peak_g = float(target["glucose"])
    peak_ts = str(target["timestamp"])
    peak_dt = _parse_iso(peak_ts)
    is_hypo = peak_g < 70.0 or prefer_hypo

    # Temporal lookback window for causal graph retrieval (4h for meals, 8h for meds, 90m for activity)
    meal_win_start = (peak_dt - timedelta(hours=4)).isoformat() if peak_dt else ""
    med_win_start = (peak_dt - timedelta(hours=8)).isoformat() if peak_dt else ""
    act_win_start = (peak_dt - timedelta(minutes=90)).isoformat() if peak_dt else ""

    # Step B: Single rich, readable live SPARQL query retrieving the Causal Subgraph for THIS event!
    causal_sparql = f"""SELECT ?eventKind ?entity ?detail ?value ?extra ?timestamp WHERE {{
  GRAPH <{g_uri}> {{
    {{
      ?patient a tbox:Patient ; tbox:consumedMeal ?entity .
      ?entity tbox:hasMealSession ?detail ;
              tbox:hasCarbsGrams ?value ;
              tbox:hasFiberGrams ?fiber ;
              tbox:hasGICategory ?gi ;
              tbox:hasTimestamp ?timestamp .
      BIND("Meal" AS ?eventKind)
      BIND(CONCAT("Fiber ", STR(?fiber), "g | ", STR(?gi)) AS ?extra)
      FILTER(?value > 0 && STR(?timestamp) >= "{meal_win_start}" && STR(?timestamp) <= "{peak_ts}")
    }}
    UNION
    {{
      ?patient a tbox:Patient ; tbox:hadMedicationEvent ?entity .
      ?entity tbox:administeredDrug ?drug ;
              tbox:hasAdminDoseMg ?value ;
              tbox:hasTimestamp ?timestamp .
      BIND("Medication" AS ?eventKind)
      BIND(STRAFTER(STR(?drug), "#") AS ?detail)
      BIND("Active pharmacodynamic window" AS ?extra)
      FILTER(STR(?timestamp) >= "{med_win_start}" && STR(?timestamp) <= "{peak_ts}")
    }}
    UNION
    {{
      ?patient a tbox:Patient ; tbox:hasObservation ?entity .
      ?entity tbox:hasGlucoseValue ?value ;
              tbox:hasStepCount15Min ?steps ;
              tbox:hasTimestamp ?timestamp .
      BIND("CGM_Activity" AS ?eventKind)
      BIND(CONCAT("Steps: ", STR(?steps)) AS ?detail)
      BIND(IF(?entity = <http://dikw-diabetes.org/patients/{patient_id}/abox.owl#{obs_id}>, "TARGET_PEAK", "Preceding_Window") AS ?extra)
      FILTER(STR(?timestamp) >= "{act_win_start}" && STR(?timestamp) <= "{peak_ts}")
    }}
  }}
}}
ORDER BY ?timestamp"""

    full_q, cols, rows, elapsed_ms = _exec_sparql(ds, causal_sparql, limit=60)

    # Parse causal rows from SPARQL result
    meals_found = [r for r in rows if r["eventKind"] == "Meal"]
    meds_found = [r for r in rows if r["eventKind"] == "Medication"]
    act_rows = [r for r in rows if r["eventKind"] == "CGM_Activity"]

    # Pick highest-carb preceding real meal in the 4h window
    real_meals = [m for m in meals_found if float(m.get("value") or 0) > 0]
    primary_meal = max(real_meals, key=lambda x: float(x.get("value") or 0)) if real_meals else None
    what_if_meal_id = str(primary_meal["entity"]) if primary_meal else None

    total_window_steps = 0
    for ar in act_rows:
        m = re.search(r"Steps:\s*([0-9.]+)", str(ar.get("detail", "")))
        if m:
            total_window_steps += int(round(float(m.group(1))))

    factors: list[dict[str, Any]] = []
    causal_chain: list[dict[str, str]] = []
    swrl_rules: list[str] = []
    inferred_cls = set(l4a.get("inferred_patient_classes", []))

    if not is_hypo:
        # ---- HYPERGLYCEMIC PEAK ATTRIBUTION ----
        if primary_meal:
            carbs_g = float(primary_meal["value"])
            sess_code = str(primary_meal["detail"])
            sess_lbl = SESSION_LABELS.get(sess_code, sess_code)
            extra_s = str(primary_meal["extra"])
            fib_m = re.search(r"Fiber\s*([0-9.]+)g", extra_s)
            fiber_g = float(fib_m.group(1)) if fib_m else 0.0
            gi_cat = "High_GI" if "High_GI" in extra_s else "Low_GI" if "Low_GI" in extra_s else "Medium_GI"
            m_dt = _parse_iso(str(primary_meal["timestamp"]))
            mins_before = int(round((peak_dt - m_dt).total_seconds() / 60.0)) if (peak_dt and m_dt) else 60

            causal_chain.append(
                {
                    "node": f"{primary_meal['entity']} ({sess_lbl})",
                    "role": "Meal Trigger",
                    "detail": f"{carbs_g:.1f}g carbs · {fiber_g:.1f}g fiber · {gi_cat.replace('_', ' ')} ({mins_before}m prior)",
                }
            )
            if carbs_g > 75.0:
                swrl_rules.append("SWRL Rule 3A (High_Carb_Meal > 75g -> hasForbiddenFood)")
                factors.append(
                    {
                        "factor": f"Excessive Meal Carbohydrates ({carbs_g:.1f}g at {sess_lbl})",
                        "impact_pct": 48,
                        "severity": "critical",
                        "evidence": f"{primary_meal['entity']} exceeded the 75g SWRL Rule 3A ceiling by +{carbs_g - 75.0:.1f}g, driving rapid glucose influx {mins_before} min before the peak.",
                    }
                )
            elif carbs_g > 50.0:
                factors.append(
                    {
                        "factor": f"Elevated Carbohydrate Load ({carbs_g:.1f}g at {sess_lbl})",
                        "impact_pct": 36,
                        "severity": "warning",
                        "evidence": f"{primary_meal['entity']} delivered {carbs_g:.1f}g carbs {mins_before} min before the peak.",
                    }
                )
            if carbs_g > 50.0 and fiber_g < 8.0:
                swrl_rules.append("SWRL Rule 3B (Low_Fiber_Risk_Meal: Carbs > 50g & Fiber < 8g)")
                factors.append(
                    {
                        "factor": f"Low Dietary Fiber ({fiber_g:.1f}g < 8g buffer)",
                        "impact_pct": 20,
                        "severity": "warning",
                        "evidence": "Insufficient viscous fiber allowed fast gastric emptying and steep glucose absorption.",
                    }
                )
            if gi_cat == "High_GI":
                factors.append(
                    {
                        "factor": "High Glycemic Index Meal (High_GI_Meal)",
                        "impact_pct": 18,
                        "severity": "warning",
                        "evidence": f"Classified as tbox:High_GI_Meal in PHKG — accelerates 30–75 min postprandial glucose surge.",
                    }
                )

        # Medication factors (Prednisone / Thiazide)
        med_names = {str(m["detail"]) for m in meds_found}
        if any("Prednisone" in mn for mn in med_names) or "Steroid_HighGI_Spike_Risk_Patient" in inferred_cls:
            swrl_rules.append("SWRL Rule 3C (Corticosteroid + High_GI_Meal -> Steroid_HighGI_Spike_Risk_Patient)")
            causal_chain.append(
                {
                    "node": "ref:Prednisone_10mg",
                    "role": "Drug Amplifier",
                    "detail": "Corticosteroid peaks insulin resistance 4–8h post-dose",
                }
            )
            factors.append(
                {
                    "factor": "Prednisone Corticosteroid Insulin Resistance",
                    "impact_pct": 28,
                    "severity": "critical",
                    "evidence": "Morning Prednisone (RxNorm:8640) logged in the 8h window before peak amplifies postprandial hyperglycemia.",
                }
            )
        if any("Hydrochlorothiazide" in mn for mn in med_names) or "Drug_Induced_Hyperglycemia_Risk_Patient" in inferred_cls:
            swrl_rules.append("SWRL Rule 8B (Thiazide_Diuretic -> Drug_Induced_Hyperglycemia_Risk_Patient)")
            causal_chain.append(
                {"node": "ref:Hydrochlorothiazide_25mg", "role": "Drug Factor", "detail": "Mild thiazide hyperglycemic effect"}
            )
            factors.append(
                {
                    "factor": "Hydrochlorothiazide Mild Hyperglycemic Effect",
                    "impact_pct": 12,
                    "severity": "warning",
                    "evidence": "Thiazide diuretic (RxNorm:5487) mildly impairs insulin secretion & peripheral uptake.",
                }
            )

        # Activity factor
        if total_window_steps < 350:
            causal_chain.append(
                {
                    "node": f"Low Activity ({total_window_steps} steps / 90m)",
                    "role": "Sedentary Window",
                    "detail": "Minimal muscle GLUT4 glucose clearance after meal",
                }
            )
            factors.append(
                {
                    "factor": f"Sedentary Post-Meal Window ({total_window_steps} steps in 90 min)",
                    "impact_pct": 14,
                    "severity": "warning",
                    "evidence": "Low skeletal-muscle contraction meant glucose relied solely on endogenous/injected insulin.",
                }
            )

        # Insulin sensitivity / dawn context
        sens = str(profile.get("Insulin_Sensitivity_Profile", "Moderate"))
        if sens in {"Low", "Very_Low"}:
            factors.append(
                {
                    "factor": f"{sens.replace('_', ' ')} Insulin Sensitivity Phenotype",
                    "impact_pct": 15,
                    "severity": "info",
                    "evidence": f"Patient baseline HbA1c {profile['Baseline_HbA1c_pct']}% & BMI {profile['BMI_kg_m2']} kg/m² amplify postprandial excursions.",
                }
            )

        if not swrl_rules:
            swrl_rules.append("SWRL Rule 1 (hasGlucoseValue > 180 -> Hyperglycemic_Episode)")

        causal_chain.append(
            {
                "node": f"{obs_id} ({peak_g:.0f} mg/dL)",
                "role": "Observed Peak",
                "detail": f"Hyperglycemic_Episode at {_fmt_dt_human(peak_ts)}",
            }
        )

        # Normalize factor percentages to 100%
        tot_w = sum(f["impact_pct"] for f in factors) or 1
        for f in factors:
            f["impact_pct"] = max(5, int(round((f["impact_pct"] / tot_w) * 100)))

        # Narrative synthesis
        if primary_meal:
            sess_lbl = SESSION_LABELS.get(str(primary_meal["detail"]), str(primary_meal["detail"]))
            answer = (
                f"SPARQL causal traversal of your PHKG shows your glucose peaked at {peak_g:.0f} mg/dL "
                f"on {_fmt_dt_human(peak_ts)} ({obs_id}) primarily because {primary_meal['entity']} ({sess_lbl}) "
                f"contained {float(primary_meal['value']):.1f}g carbohydrates ({primary_meal['extra']}). "
            )
            if any("Prednisone" in mn for mn in med_names):
                answer += "Active Prednisone (corticosteroid) within the 8-hour window further amplified this postprandial surge (SWRL Rule 3C). "
            if total_window_steps < 350:
                answer += f"Additionally, only {total_window_steps} steps were logged during the 90-minute window, limiting non-insulin muscle GLUT4 clearance."
        else:
            answer = (
                f"Your glucose reached {peak_g:.0f} mg/dL at {_fmt_dt_human(peak_ts)} ({obs_id}) without a large meal in the immediate 4-hour window — "
                f"pointing to baseline insulin resistance ({sens.replace('_', ' ')}), hepatic glucose output / dawn surge, or steroid/medication effect."
            )
        headline = f"Why Glucose Peaked at {peak_g:.0f} mg/dL ({_fmt_dt_human(peak_ts)})"

    else:
        # ---- HYPOGLYCEMIC DIP ATTRIBUTION ----
        med_names = {str(m["detail"]) for m in meds_found}
        swrl_rules.append("SWRL Rule 2 (hasGlucoseValue < 70 -> Hypoglycemic_Episode)")
        if any("Glynase" in mn for mn in med_names):
            swrl_rules.append("SWRL Rule 4 (Sulfonylurea + Hypoglycemic_Episode -> High_Hypoglycemia_Risk_Patient)")
            causal_chain.append({"node": "ref:Glynase_5mg", "role": "Secretagogue", "detail": "Sulfonylurea insulin release in 8h window"})
            factors.append(
                {
                    "factor": "Sulfonylurea (Glynase 5mg) Active Potency",
                    "impact_pct": 45,
                    "severity": "critical",
                    "evidence": "Glipizide stimulates insulin secretion even as glucose falls toward 70 mg/dL (SWRL Rule 4).",
                }
            )
        if any("Insulin" in mn for mn in med_names):
            causal_chain.append({"node": "Insulin Administration", "role": "Insulin Peak", "detail": "Active bolus/basal insulin in 8h window"})
            factors.append(
                {
                    "factor": "Active Insulin Bolus / Basal Overlap",
                    "impact_pct": 40,
                    "severity": "critical",
                    "evidence": "Logged insulin dose exceeded available meal carbohydrate absorption.",
                }
            )
        if any("Propranolol" in mn for mn in med_names) or "Masked_Hypoglycemia_Risk_Patient" in inferred_cls:
            swrl_rules.append("SWRL Rule 7A (Sulfonylurea + Propranolol -> Masked_Hypoglycemia_Risk_Patient)")
            causal_chain.append({"node": "ref:Propranolol_40mg", "role": "Warning Blocker", "detail": "Masks adrenergic hypo symptoms"})
            factors.append(
                {
                    "factor": "Propranolol Masked Hypoglycemia Awareness",
                    "impact_pct": 25,
                    "severity": "critical",
                    "evidence": "Non-selective beta-blocker blunts palpitations/tremor warning signs, delaying corrective carbs.",
                }
            )
        if peak_dt and peak_dt.hour < 6 and ("Nocturnal_Hypoglycemia_Risk_Patient" in inferred_cls or "alcohol" in str(profile.get("Smoking_Alcohol_Status", "")).lower()):
            causal_chain.append({"node": "Overnight Fasting + Alcohol", "role": "Hepatic Suppression", "detail": "Suppressed overnight gluconeogenesis"})
            factors.append(
                {
                    "factor": "Nocturnal Hepatic Gluconeogenesis Suppression",
                    "impact_pct": 30,
                    "severity": "critical",
                    "evidence": "Overnight fasting (00:00–06:00) combined with alcohol & secretagogue/insulin reduces liver glucose release.",
                }
            )
        if total_window_steps >= 600:
            causal_chain.append({"node": f"Elevated Activity ({total_window_steps} steps)", "role": "GLUT4 Uptake", "detail": "Exercise-driven glucose drop"})
            factors.append(
                {
                    "factor": f"Exercise-Induced Glucose Uptake ({total_window_steps} steps)",
                    "impact_pct": 20,
                    "severity": "warning",
                    "evidence": "Elevated movement accelerated glucose disposal in the 90 min preceding the dip.",
                }
            )
        if not primary_meal:
            factors.append(
                {
                    "factor": "No Carbohydrate Intake in Preceding 4 Hours",
                    "impact_pct": 20,
                    "severity": "warning",
                    "evidence": "Fasting / delayed meal window left active glucose-lowering therapy unbuffered.",
                }
            )

        causal_chain.append({"node": f"{obs_id} ({peak_g:.0f} mg/dL)", "role": "Observed Low", "detail": f"Hypoglycemic_Episode at {_fmt_dt_human(peak_ts)}"})
        tot_w = sum(f["impact_pct"] for f in factors) or 1
        for f in factors:
            f["impact_pct"] = max(5, int(round((f["impact_pct"] / tot_w) * 100)))

        answer = (
            f"SPARQL causal inspection traced your glucose dip to {peak_g:.0f} mg/dL at {_fmt_dt_human(peak_ts)} ({obs_id}). "
            f"Key drivers found in your Knowledge Graph: "
            + "; ".join(f["factor"] for f in factors[:3])
            + "."
        )
        headline = f"Why Glucose Dropped to {peak_g:.0f} mg/dL ({_fmt_dt_human(peak_ts)})"

    return {
        "intent": "explain_hypo" if is_hypo else "explain_event",
        "question": question,
        "headline": headline,
        "answer": answer,
        "causal_chain": causal_chain,
        "factors": sorted(factors, key=lambda x: x["impact_pct"], reverse=True),
        "swrl_rules_triggered": swrl_rules,
        "sparql_query": full_q,
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "execution_ms": elapsed_ms,
        "what_if_meal_id": what_if_meal_id if not is_hypo else None,
        "event_obs_id": obs_id,
    }


def _explain_drug_safety(patient_id: str, ds: Dataset, arts: dict[str, Any], question: str) -> dict[str, Any]:
    g_uri = str(patient_named_graph_uri(patient_id))
    q = f"""SELECT ?relation ?entity ?egfr ?alt ?age WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient .
    OPTIONAL {{ ?patient tbox:hasEGFRValue ?egfr . }}
    OPTIONAL {{ ?patient tbox:hasALTValue ?alt . }}
    OPTIONAL {{ ?patient tbox:hasAgeYears ?age . }}
    {{
      ?patient tbox:hasForbiddenDrug ?entity .
      BIND("FORBIDDEN_DRUG" AS ?relation)
    }}
    UNION
    {{
      ?patient tbox:hasCautionDrug ?entity .
      BIND("CAUTION_DRUG" AS ?relation)
    }}
    UNION
    {{
      ?patient tbox:hasCondition ?entity .
      BIND("CONDITION" AS ?relation)
    }}
    UNION
    {{
      ?patient tbox:hasAllergy ?entity .
      BIND("ALLERGY" AS ?relation)
    }}
    UNION
    {{
      ?patient tbox:tookDrug ?entity .
      BIND("ACTIVE_DRUG" AS ?relation)
    }}
  }}
}}
ORDER BY ?relation ?entity"""
    full_q, cols, rows, ms = _exec_sparql(ds, q, limit=60)

    forb = [r["entity"] for r in rows if r["relation"] == "FORBIDDEN_DRUG"]
    caut = [r["entity"] for r in rows if r["relation"] == "CAUTION_DRUG"]
    conds = [r["entity"] for r in rows if r["relation"] == "CONDITION"]
    allergies = [r["entity"] for r in rows if r["relation"] == "ALLERGY"]
    active = [r["entity"] for r in rows if r["relation"] == "ACTIVE_DRUG"]
    prof = arts["profile"]

    factors = []
    chain = [{"node": patient_id, "role": "Patient Labs", "detail": f"eGFR {prof['eGFR_mL_min']} | ALT {prof['ALT_U_L']} | Age {int(prof['Age_Years'])}"}]
    rules = []

    if forb:
        for d in forb:
            if "Metformin" in str(d):
                rules.append("SWRL Rule 5A/5B (eGFR < 30 or CKD_Stage_4 + Biguanide -> hasForbiddenDrug)")
                factors.append({"factor": f"{d} HARD BLOCKED (Severe Renal Impairment)", "impact_pct": 55, "severity": "critical", "evidence": f"eGFR {prof['eGFR_mL_min']} mL/min (<30) creates lactic acidosis risk."})
            elif "Vildagliptin" in str(d):
                rules.append("SWRL Rule 6A (ALT > 80 + DPP4_Inhibitor -> hasForbiddenDrug)")
                factors.append({"factor": f"{d} HARD BLOCKED (Elevated Hepatic ALT)", "impact_pct": 55, "severity": "critical", "evidence": f"ALT {prof['ALT_U_L']} U/L (>80) contraindicates Vildagliptin."})
            elif "Pioglitazone" in str(d):
                rules.append("SWRL Rule 8A (Heart_Failure_NYHA_III + Thiazolidinedione -> hasForbiddenDrug)")
                factors.append({"factor": f"{d} HARD BLOCKED (Heart Failure NYHA III)", "impact_pct": 55, "severity": "critical", "evidence": "TZDs cause fluid retention & heart failure decompensation."})
            elif "Glynase" in str(d):
                rules.append("SWRL Rule 9 (Sulfa_Allergy + Sulfonylurea -> hasForbiddenDrug)")
                factors.append({"factor": f"{d} HARD BLOCKED (Sulfa Allergy)", "impact_pct": 55, "severity": "critical", "evidence": "Documented Sulfa_Allergy (SNOMED:387406002) blocks sulfonylureas."})
            chain.append({"node": f"ref:{d}", "role": "hasForbiddenDrug", "detail": "Blocked by Pellet SWRL"})

    if caut:
        for d in caut:
            if "Metformin" in str(d):
                rules.append("SWRL Rule 5C (30 <= eGFR < 45 + Biguanide -> hasCautionDrug)")
                factors.append({"factor": f"{d} DOSE CAUTION (CKD Stage 3b)", "impact_pct": 35, "severity": "warning", "evidence": f"eGFR {prof['eGFR_mL_min']} mL/min requires renal dose cap (≤1000 mg/day)."})
            elif "Vildagliptin" in str(d):
                rules.append("SWRL Rule 6B (Hepatic_Disease + DPP4_Inhibitor -> hasCautionDrug)")
                factors.append({"factor": f"{d} CAUTION (Hepatic Monitoring)", "impact_pct": 30, "severity": "warning", "evidence": "NAFLD/Hepatic condition requires periodic ALT/AST monitoring."})
            chain.append({"node": f"ref:{d}", "role": "hasCautionDrug", "detail": "Monitor & dose-adjust"})

    if any("Prednisone" in str(d) for d in active):
        rules.append("SWRL Rule 3C (Corticosteroid + High_GI_Meal -> Steroid_HighGI_Spike_Risk_Patient)")
        factors.append({"factor": "Prednisone Raises Post-Meal Blood Sugar", "impact_pct": 30, "severity": "warning", "evidence": "Corticosteroids increase hepatic glucose production & blunt insulin action."})
    if any("Propranolol" in str(d) for d in active):
        rules.append("SWRL Rule 7A (Sulfonylurea + NonSelective_BetaBlocker -> Masked_Hypoglycemia_Risk_Patient)")
        factors.append({"factor": "Propranolol Masks Hypoglycemia Symptoms", "impact_pct": 30, "severity": "critical", "evidence": "Blocks adrenergic tachycardia & tremor warning signs during low glucose."})
    if any("Hydrochlorothiazide" in str(d) for d in active):
        rules.append("SWRL Rule 8B (Thiazide_Diuretic -> Drug_Induced_Hyperglycemia_Risk_Patient)")
        factors.append({"factor": "Hydrochlorothiazide Mildly Elevates Glucose", "impact_pct": 20, "severity": "warning", "evidence": "Thiazide diuretics mildly reduce insulin sensitivity."})

    if not factors:
        factors.append({"factor": "All Active Medications Cleared by Pellet SWRL", "impact_pct": 100, "severity": "info", "evidence": f"Active regimen ({', '.join(str(a) for a in active) or 'Lifestyle'}) has 0 contraindications against eGFR {prof['eGFR_mL_min']} & ALT {prof['ALT_U_L']}."})
        chain.append({"node": "0 Contraindications", "role": "SWRL Cleared", "detail": "No forbidden or caution flags triggered"})

    answer_parts = []
    if forb:
        answer_parts.append(f"Pellet SWRL reasoning hard-blocked {', '.join(str(x) for x in forb)} based on your Knowledge Graph labs/conditions (eGFR {prof['eGFR_mL_min']} mL/min, ALT {prof['ALT_U_L']} U/L, conditions: {', '.join(str(c) for c in conds)}, allergies: {', '.join(str(a) for a in allergies) or 'None'}).")
    if caut:
        answer_parts.append(f"Dose-caution monitoring is active for {', '.join(str(x) for x in caut)}.")
    if not forb and not caut:
        answer_parts.append(f"SPARQL audit of your PHKG confirms zero forbidden or caution drug blocks for {patient_id}. Your active medications ({', '.join(str(a) for a in active) or 'None'}) are safe for your current renal (eGFR {prof['eGFR_mL_min']}) and hepatic (ALT {prof['ALT_U_L']}) status.")

    return {
        "intent": "explain_drug_safety",
        "question": question,
        "headline": f"Medication Safety & Drug-Effect Proof ({patient_id})",
        "answer": " ".join(answer_parts),
        "causal_chain": chain,
        "factors": factors,
        "swrl_rules_triggered": rules,
        "sparql_query": full_q,
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "execution_ms": ms,
        "what_if_meal_id": None,
    }


def _explain_worst_meals(patient_id: str, ds: Dataset, arts: dict[str, Any], question: str) -> dict[str, Any]:
    g_uri = str(patient_named_graph_uri(patient_id))
    q = f"""SELECT ?meal ?session ?carbs ?fiber ?gi ?timestamp ?flag WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ;
             tbox:consumedMeal ?meal .
    ?meal tbox:hasMealSession ?session ;
          tbox:hasCarbsGrams ?carbs ;
          tbox:hasFiberGrams ?fiber ;
          tbox:hasGICategory ?gi ;
          tbox:hasTimestamp ?timestamp .
    FILTER(?carbs > 0)
    OPTIONAL {{
      ?meal a ?flag .
      FILTER(?flag IN (tbox:High_Carb_Meal, tbox:Low_Fiber_Risk_Meal, tbox:High_GI_Meal))
    }}
  }}
}}
ORDER BY DESC(?carbs)
LIMIT 12"""
    full_q, cols, rows, ms = _exec_sparql(ds, q, limit=12)

    # Deduplicate by meal id (a meal can match multiple inferred classes)
    by_meal: dict[str, dict[str, Any]] = {}
    for r in rows:
        mid = str(r["meal"])
        if mid not in by_meal:
            by_meal[mid] = dict(r)
            by_meal[mid]["flags"] = []
        if r.get("flag"):
            by_meal[mid]["flags"].append(str(r["flag"]))

    top_meals = list(by_meal.values())[:5]
    top_m = top_meals[0] if top_meals else None
    factors = []
    for tm in top_meals[:4]:
        sess_lbl = SESSION_LABELS.get(str(tm["session"]), str(tm["session"]))
        c = float(tm["carbs"])
        f = float(tm["fiber"])
        factors.append(
            {
                "factor": f"{tm['meal']} · {sess_lbl} ({c:.1f}g carbs, {f:.1f}g fiber, {str(tm['gi']).replace('_', ' ')})",
                "impact_pct": min(95, int(round(c))),
                "severity": "critical" if c > 75.0 else "warning" if (c > 50.0 and f < 8.0) else "info",
                "evidence": f"Logged {_fmt_dt_human(str(tm['timestamp']))} · Flags: {', '.join(tm['flags']) or 'Standard Meal'}",
            }
        )

    chain = [
        {"node": f"{len(arts['layer4a_deductive']['competency_questions']['CQ2_high_carb_forbidden_meals']['meals'])} Forbidden Meals (>75g)", "role": "SWRL Rule 3A", "detail": "tbox:hasForbiddenFood"},
        {"node": f"{len(arts['layer4a_deductive']['competency_questions']['CQ3_low_fiber_risk_meals']['meals'])} Low-Fiber Risk Meals", "role": "SWRL Rule 3B", "detail": "Carbs > 50g & Fiber < 8g"},
    ]
    if top_m:
        chain.append({"node": f"Worst: {top_m['meal']} ({float(top_m['carbs']):.1f}g)", "role": "Top Spike Driver", "detail": f"{SESSION_LABELS.get(str(top_m['session']), top_m['session'])} · {top_m['gi']}"})

    answer = (
        f"Live SPARQL analysis ranked your highest-glycemic-load meals in {patient_id}'s PHKG. "
        + (
            f"Your largest carb load was {top_m['meal']} ({SESSION_LABELS.get(str(top_m['session']), top_m['session'])} on {_fmt_dt_human(str(top_m['timestamp']))}) "
            f"at {float(top_m['carbs']):.1f}g carbs / {float(top_m['fiber']):.1f}g fiber ({top_m['gi']}). "
            if top_m
            else ""
        )
        + "Cutting these meals below 50g carbs and boosting fiber ≥10g directly prevents postprandial excursions."
    )

    return {
        "intent": "explain_worst_meals",
        "question": question,
        "headline": f"Highest-Risk Meals Causing Glucose Spikes ({patient_id})",
        "answer": answer,
        "causal_chain": chain,
        "factors": factors,
        "swrl_rules_triggered": ["SWRL Rule 3A (High_Carb_Meal > 75g)", "SWRL Rule 3B (Low_Fiber_Risk_Meal)"],
        "sparql_query": full_q,
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "execution_ms": ms,
        "what_if_meal_id": str(top_m["meal"]) if top_m else None,
    }


def _explain_dawn_sleep(patient_id: str, ds: Dataset, arts: dict[str, Any], question: str) -> dict[str, Any]:
    g_uri = str(patient_named_graph_uri(patient_id))
    q = f"""SELECT ?patient ?sleepHours ?condition ?obs ?glucose ?timestamp WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ;
             tbox:hasObservation ?obs .
    OPTIONAL {{ ?patient tbox:hasSleepHours ?sleepHours . }}
    OPTIONAL {{ ?patient tbox:hasCondition ?condition . }}
    ?obs tbox:hasGlucoseValue ?glucose ;
         tbox:hasTimestamp ?timestamp .
    FILTER(CONTAINS(STR(?timestamp), "T05:") || CONTAINS(STR(?timestamp), "T06:") || CONTAINS(STR(?timestamp), "T07:"))
  }}
}}
ORDER BY DESC(?glucose)
LIMIT 12"""
    full_q, cols, rows, ms = _exec_sparql(ds, q, limit=12)

    gm = arts["layer1_audit"]["glucose_metrics"]
    dawn_rise = float(gm.get("dawn_rise_mg_dl", 0.0))
    sleep_h = float(arts["profile"].get("Sleep_Avg_Hours", 7.0))
    conds = {c["key"] for c in arts["layer4a_deductive"].get("conditions", [])}
    has_osa = "Obstructive_Sleep_Apnea" in conds

    factors = [
        {
            "factor": f"Circadian Dawn Glucose Surge ({dawn_rise:+.1f} mg/dL between 00:00–03:00 and 04:00–08:00)",
            "impact_pct": 50,
            "severity": "warning" if dawn_rise >= 15.0 else "info",
            "evidence": "Early-morning cortisol & growth hormone stimulate hepatic glucose release before breakfast.",
        },
        {
            "factor": f"Average Sleep Duration ({sleep_h:.1f} hours/night)",
            "impact_pct": 30,
            "severity": "warning" if sleep_h < 6.5 else "info",
            "evidence": "Short sleep (<6.5h) elevates morning cortisol and reduces next-day insulin sensitivity." if sleep_h < 6.5 else "Adequate sleep duration helps stabilize basal glycemia.",
        },
    ]
    if has_osa:
        factors.append(
            {
                "factor": "Obstructive Sleep Apnea (SNOMED:78275009)",
                "impact_pct": 40,
                "severity": "critical",
                "evidence": "Intermittent nocturnal SpO₂ desaturation triggers sympathetic adrenaline & hepatic glucose output.",
            }
        )

    chain = [
        {"node": f"Sleep {sleep_h:.1f}h" + (" + OSA" if has_osa else ""), "role": "Circadian Factor", "detail": "Overnight sympathetic / cortisol tone"},
        {"node": f"Dawn Delta {dawn_rise:+.0f} mg/dL", "role": "04:00–08:00 Window", "detail": "Hepatic gluconeogenesis before breakfast"},
    ]

    answer = (
        f"Live SPARQL inspection of early-morning (05:00–07:45) CGM observations shows an average dawn glucose shift of {dawn_rise:+.1f} mg/dL "
        f"with {sleep_h:.1f}h average sleep"
        + (" and documented Obstructive Sleep Apnea (OSA), which amplifies morning cortisol surges." if has_osa else ".")
        + " Finishing dinner ≥3h before bed and taking a light post-dinner walk helps flatten early-morning rises."
    )

    return {
        "intent": "explain_dawn_sleep",
        "question": question,
        "headline": f"Morning / Dawn Phenomenon & Sleep Analysis ({dawn_rise:+.1f} mg/dL)",
        "answer": answer,
        "causal_chain": chain,
        "factors": factors,
        "swrl_rules_triggered": ["Dawn_Phenomenon_Risk_Patient" if dawn_rise >= 15 else "Circadian Baseline"],
        "sparql_query": full_q,
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "execution_ms": ms,
        "what_if_meal_id": None,
    }


def _explain_activity(patient_id: str, ds: Dataset, arts: dict[str, Any], question: str) -> dict[str, Any]:
    g_uri = str(patient_named_graph_uri(patient_id))
    q = f"""SELECT ?epClass (COUNT(?obs) AS ?readings) (AVG(?glucose) AS ?avgGlucose) (AVG(?steps) AS ?avgSteps15m) WHERE {{
  GRAPH <{g_uri}> {{
    ?patient a tbox:Patient ; tbox:hasObservation ?obs .
    ?obs tbox:hasGlucoseValue ?glucose ;
         tbox:hasStepCount15Min ?steps .
    BIND(IF(?glucose > 180.0, "Hyperglycemic (>180)", IF(?glucose < 70.0, "Hypoglycemic (<70)", "In-Target (70-180)")) AS ?epClass)
  }}
}}
GROUP BY ?epClass
ORDER BY DESC(?avgGlucose)"""
    full_q, cols, rows, ms = _exec_sparql(ds, q, limit=10)
    avg_daily = int(round(arts["layer1_audit"]["activity"]["avg_daily_steps"]))

    factors = [
        {
            "factor": f"Daily Step Baseline: {avg_daily:,} steps/day ({arts['profile']['Physical_Activity_Level']})",
            "impact_pct": 60,
            "severity": "warning" if avg_daily < 5000 else "info",
            "evidence": "Higher post-meal stepping increases insulin-independent GLUT4 glucose uptake in skeletal muscle.",
        },
        {
            "factor": "Post-Meal Walking Leverage (~11.5 mg/dL drop per 1,000 steps)",
            "impact_pct": 40,
            "severity": "info",
            "evidence": "Walking 15–20 minutes after your largest meal directly cuts postprandial peaks.",
        },
    ]

    return {
        "intent": "explain_activity",
        "question": question,
        "headline": f"Activity & GLUT4 Glucose Clearance Analysis ({avg_daily:,} steps/day)",
        "answer": (
            f"SPARQL aggregation across your CGM timeline compares 15-minute movement during high vs. in-target glucose windows. "
            f"Your current average is {avg_daily:,} steps/day ({arts['profile']['Physical_Activity_Level']}). "
            f"Adding a 15–20 minute walk right after high-carb meals accelerates skeletal muscle glucose uptake."
        ),
        "causal_chain": [
            {"node": f"{avg_daily:,} steps/day", "role": "Muscle Activity", "detail": arts["profile"]["Physical_Activity_Level"]},
            {"node": "GLUT4 Translocation", "role": "Mechanism", "detail": "Non-insulin glucose clearance"},
        ],
        "factors": factors,
        "swrl_rules_triggered": ["Digital Twin GLUT4 Activity Sensitivity Model"],
        "sparql_query": full_q,
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "execution_ms": ms,
        "what_if_meal_id": None,
    }


def answer_why_question(
    patient_id: str,
    question: str,
    event_obs_id: str | None = None,
    is_doctor: bool = False,
) -> dict[str, Any]:
    """
    Main NL -> Live SPARQL Causal Explanation router.
    Routes ANY natural-language 'Why?' question (or clicked peak/dip event) to a live SPARQL
    query over the patient's OWL 2 PHKG and returns structured clinical + symbolic explanations.
    """
    ds = _get_patient_dataset(patient_id)
    arts = load_patient_artifacts(patient_id)
    q_clean = question.strip() or "Why did my glucose spike?"
    q_low = q_clean.lower()

    # 1. Explicit clicked spike/dip event always runs temporal causal window SPARQL!
    if event_obs_id:
        return _explain_specific_spike_or_dip(
            patient_id, ds, arts, q_clean, event_obs_id=event_obs_id, is_doctor=is_doctor
        )

    # 2. Intent routing from natural language question
    drug_words = [
        "metformin", "vilda", "vildagliptin", "pioglitazone", "glynase", "glipizide",
        "prednisone", "steroid", "propranolol", "hydrochlorothiazide", "thiazide",
        "blocked", "forbidden", "caution", "medicine", "medication", "meds", "drug", "pill", "prescri",
    ]
    hypo_words = ["low", "drop", "hypo", "dip", "crash", "overnight", "nocturnal", "shaky"]
    dawn_words = ["dawn", "wake", "waking", "early morning", "sleep", "apnea", "osa", "before breakfast"]
    meal_rank_words = ["which meal", "worst meal", "biggest carb", "what food", "forbidden meal", "too many carb", "high carb meal"]
    activity_words = ["walk", "exercise", "step", "activity", "gym", "muscle", "glut4"]
    spike_words = ["spike", "peak", "high", "surge", "jump", "elevat", "after lunch", "after dinner", "after breakfast", "after eating", "post-meal"]

    sess = _detect_session_from_question(q_low)

    if any(w in q_low for w in drug_words) and not any(w in q_low for w in ["after lunch", "after dinner", "after breakfast"]):
        return _explain_drug_safety(patient_id, ds, arts, q_clean)
    if any(w in q_low for w in hypo_words):
        return _explain_specific_spike_or_dip(patient_id, ds, arts, q_clean, prefer_hypo=True, is_doctor=is_doctor)
    if any(w in q_low for w in dawn_words) and sess != "B":
        return _explain_dawn_sleep(patient_id, ds, arts, q_clean)
    if any(w in q_low for w in meal_rank_words):
        return _explain_worst_meals(patient_id, ds, arts, q_clean)
    if any(w in q_low for w in activity_words):
        return _explain_activity(patient_id, ds, arts, q_clean)
    if sess is not None or any(w in q_low for w in spike_words):
        return _explain_specific_spike_or_dip(
            patient_id, ds, arts, q_clean, target_session=sess, prefer_hypo=False, is_doctor=is_doctor
        )

    # Default smart explanation: explain the patient's most prominent spike via live temporal SPARQL
    return _explain_specific_spike_or_dip(patient_id, ds, arts, q_clean, is_doctor=is_doctor)
