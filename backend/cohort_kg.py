"""
Cross-Patient Cohort Knowledge Graph & SPARQL Query Helper (Named Graphs)
=========================================================================
Loads the single canonical TBox (diabetes_tbox.owl), the single canonical
Reference ABox (diabetes_reference.owl), and all (or selected) modular
Patient ABoxes (data/workspace/patients/<pid>/phkg_inferred.owl) into an
RDF Dataset partitioned by Named Graph:

  - <urn:dikw:ontology:tbox>          -> Shared TBox + 16 SWRL rules
  - <urn:dikw:ontology:reference>     -> Shared RxNorm Drugs, SNOMED Diseases & Allergies
  - <urn:dikw:patient:<patient_id>>   -> Patient-scoped asserted + Pellet-inferred ABox

Because every patient ABox uses the same canonical tbox: and ref: IRIs,
SPARQL queries natively join across the entire cohort while preserving
per-patient Named Graph provenance.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Any

from rdflib import BNode, Dataset, Literal, URIRef

from backend.ontology_manager import (
    REFERENCE_IRI,
    REFERENCE_OWL_PATH,
    TBOX_IRI,
    TBOX_OWL_PATH,
    ensure_shared_ontologies,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PATIENTS_DIR = PROJECT_ROOT / "data" / "workspace" / "patients"

TBOX_GRAPH_URI = URIRef("urn:dikw:ontology:tbox")
REFERENCE_GRAPH_URI = URIRef("urn:dikw:ontology:reference")

DEFAULT_SPARQL_PREFIXES = f"""PREFIX tbox: <{TBOX_IRI}#>
PREFIX ref:  <{REFERENCE_IRI}#>
PREFIX rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl:  <http://www.w3.org/2002/07/owl#>
PREFIX xsd:  <http://www.w3.org/2001/XMLSchema#>
"""

_DISALLOWED_SPARQL_RE = re.compile(
    r"\b(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|COPY|MOVE|ADD)\b",
    re.IGNORECASE,
)

PRESET_COHORT_QUERIES: dict[str, dict[str, str]] = {
    "forbidden_drugs_cohort": {
        "title": "Cohort Contraindicated (Forbidden) Drugs",
        "description": "Lists every patient with a Pellet-inferred contraindicated drug across all patient Named Graphs.",
        "sparql": """SELECT ?patient ?drug ?drugLabel ?egfr ?alt ?graph WHERE {
  GRAPH ?graph {
    ?patient a tbox:Patient ;
             tbox:hasForbiddenDrug ?drug .
    OPTIONAL { ?patient tbox:hasEGFRValue ?egfr . }
    OPTIONAL { ?patient tbox:hasALTValue ?alt . }
  }
  OPTIONAL { ?drug rdfs:label ?drugLabel . }
}
ORDER BY ?patient ?drug""",
    },
    "high_risk_phenotypes": {
        "title": "Inferred High-Risk Clinical Phenotypes",
        "description": "Lists all patients classified by Pellet SWRL rules into specialized clinical risk subclasses of tbox:Patient.",
        "sparql": """SELECT ?patient ?riskClass ?age ?hba1c ?graph WHERE {
  GRAPH ?graph {
    ?patient a ?riskClass .
    OPTIONAL { ?patient tbox:hasAgeYears ?age . }
    OPTIONAL { ?patient tbox:hasHbA1cValue ?hba1c . }
  }
  ?riskClass rdfs:subClassOf tbox:Patient .
  FILTER(?riskClass != tbox:Patient)
}
ORDER BY ?patient ?riskClass""",
    },
    "sulfonylurea_hypo_audit": {
        "title": "Sulfonylurea + Hypoglycemia Safety Audit",
        "description": "Cross-patient safety query joining shared ref: Sulfonylurea drugs with Pellet-inferred Hypoglycemic_Episode events.",
        "sparql": """SELECT ?patient ?drug (COUNT(DISTINCT ?obs) AS ?hypoEpisodes) WHERE {
  ?patient a tbox:Patient ;
           tbox:tookDrug ?drug ;
           tbox:hasObservation ?obs .
  ?drug a tbox:Sulfonylurea .
  ?obs a tbox:Hypoglycemic_Episode .
}
GROUP BY ?patient ?drug
ORDER BY DESC(?hypoEpisodes)""",
    },
    "shared_drug_utilization": {
        "title": "Shared Canonical Drug Utilization Across Cohort",
        "description": "Proves cross-patient entity identity: aggregates patients per canonical reference.owl Drug IRI.",
        "sparql": """SELECT ?drug ?drugLabel (COUNT(DISTINCT ?patient) AS ?patientCount) WHERE {
  ?patient a tbox:Patient ;
           tbox:tookDrug ?drug .
  OPTIONAL { ?drug rdfs:label ?drugLabel . }
}
GROUP BY ?drug ?drugLabel
ORDER BY DESC(?patientCount) ?drug""",
    },
    "high_carb_forbidden_meals": {
        "title": "High-Carb Forbidden Meals (>75g) by Patient",
        "description": "Counts Pellet-inferred tbox:hasForbiddenFood meals per patient across the cohort.",
        "sparql": """SELECT ?patient (COUNT(DISTINCT ?meal) AS ?forbiddenMealCount) (MAX(?carbs) AS ?maxCarbsG) WHERE {
  ?patient a tbox:Patient ;
           tbox:hasForbiddenFood ?meal .
  ?meal tbox:hasCarbsGrams ?carbs .
}
GROUP BY ?patient
ORDER BY DESC(?forbiddenMealCount)""",
    },
    "named_graph_inventory": {
        "title": "Named Graph Inventory (TBox, Reference, & Patient ABoxes)",
        "description": "Counts RDF triples inside each Named Graph in the unified cohort dataset.",
        "sparql": """SELECT ?graph (COUNT(*) AS ?tripleCount) WHERE {
  GRAPH ?graph { ?s ?p ?o . }
}
GROUP BY ?graph
ORDER BY ?graph""",
    },
}

_CACHE_LOCK = threading.Lock()
_CACHED_SIGNATURE: tuple[Any, ...] | None = None
_CACHED_DATASET: Dataset | None = None
_CACHED_GRAPH_META: dict[str, Any] = {}


def patient_named_graph_uri(patient_id: str) -> URIRef:
    return URIRef(f"urn:dikw:patient:{patient_id}")


def _discover_patient_abox_files(
    patient_ids: list[str] | None = None,
    variant: str = "inferred",
) -> list[tuple[str, Path]]:
    fname = "phkg_inferred.owl" if variant == "inferred" else "phkg_asserted.owl"
    if not PATIENTS_DIR.exists():
        return []
    allowed = set(patient_ids) if patient_ids else None
    found: list[tuple[str, Path]] = []
    for pdir in sorted(PATIENTS_DIR.iterdir()):
        if not pdir.is_dir():
            continue
        pid = pdir.name
        if allowed is not None and pid not in allowed:
            continue
        owl_path = pdir / fname
        if owl_path.exists():
            found.append((pid, owl_path))
    return found


def _compute_signature(
    patient_files: list[tuple[str, Path]],
    variant: str,
) -> tuple[Any, ...]:
    tbox_m = TBOX_OWL_PATH.stat().st_mtime_ns if TBOX_OWL_PATH.exists() else 0
    ref_m = REFERENCE_OWL_PATH.stat().st_mtime_ns if REFERENCE_OWL_PATH.exists() else 0
    p_sig = tuple((pid, p.stat().st_mtime_ns, p.stat().st_size) for pid, p in patient_files)
    return (variant, tbox_m, ref_m, p_sig)


def _load_dataset(
    patient_files: list[tuple[str, Path]],
) -> tuple[Dataset, dict[str, Any]]:
    ensure_shared_ontologies()
    ds = Dataset(default_union=True)

    tbox_g = ds.graph(TBOX_GRAPH_URI)
    tbox_g.parse(str(TBOX_OWL_PATH), format="xml")

    ref_g = ds.graph(REFERENCE_GRAPH_URI)
    ref_g.parse(str(REFERENCE_OWL_PATH), format="xml")

    patient_graphs: list[dict[str, Any]] = []
    for pid, owl_path in patient_files:
        g_uri = patient_named_graph_uri(pid)
        pg = ds.graph(g_uri)
        pg.parse(str(owl_path), format="xml")
        patient_graphs.append(
            {
                "patient_id": pid,
                "graph_uri": str(g_uri),
                "triples": len(pg),
                "file_size_kb": round(owl_path.stat().st_size / 1024.0, 1),
            }
        )

    meta = {
        "tbox_graph": {"graph_uri": str(TBOX_GRAPH_URI), "iri": TBOX_IRI, "triples": len(tbox_g)},
        "reference_graph": {"graph_uri": str(REFERENCE_GRAPH_URI), "iri": REFERENCE_IRI, "triples": len(ref_g)},
        "patient_graphs": patient_graphs,
        "patient_count": len(patient_graphs),
        "total_triples": len(tbox_g) + len(ref_g) + sum(x["triples"] for x in patient_graphs),
    }
    return ds, meta


def invalidate_cohort_kg_cache() -> None:
    global _CACHED_SIGNATURE, _CACHED_DATASET, _CACHED_GRAPH_META
    with _CACHE_LOCK:
        _CACHED_SIGNATURE = None
        _CACHED_DATASET = None
        _CACHED_GRAPH_META = {}


def get_cohort_dataset(
    patient_ids: list[str] | None = None,
    variant: str = "inferred",
) -> tuple[Dataset, dict[str, Any]]:
    """
    Return an RDF Dataset (default_union=True) with shared TBox, shared Reference ABox,
    and per-patient Named Graphs. Uses mtime-validated caching for full-cohort queries.
    """
    ensure_shared_ontologies()
    patient_files = _discover_patient_abox_files(patient_ids=patient_ids, variant=variant)

    # Cache only full-cohort inferred queries (the common fast path)
    if patient_ids is None and variant == "inferred":
        sig = _compute_signature(patient_files, variant)
        with _CACHE_LOCK:
            global _CACHED_SIGNATURE, _CACHED_DATASET, _CACHED_GRAPH_META
            if _CACHED_DATASET is not None and _CACHED_SIGNATURE == sig:
                return _CACHED_DATASET, _CACHED_GRAPH_META
            ds, meta = _load_dataset(patient_files)
            _CACHED_SIGNATURE = sig
            _CACHED_DATASET = ds
            _CACHED_GRAPH_META = meta
            return ds, meta

    return _load_dataset(patient_files)


def _format_rdf_term(term: Any) -> dict[str, Any] | Any:
    if term is None:
        return None
    if isinstance(term, URIRef):
        s = str(term)
        if "#" in s:
            short = s.rsplit("#", 1)[-1]
        elif s.startswith("urn:"):
            short = s
        else:
            short = s.rsplit("/", 1)[-1]
        return {"value": s, "short": short, "type": "uri"}
    if isinstance(term, Literal):
        py_val = term.toPython()
        if isinstance(py_val, (int, float, bool)):
            return {"value": py_val, "short": str(py_val), "type": "literal"}
        return {"value": str(term), "short": str(term), "type": "literal"}
    if isinstance(term, BNode):
        return {"value": str(term), "short": f"_:{term}", "type": "bnode"}
    return {"value": str(term), "short": str(term), "type": "unknown"}


def _prepare_sparql_query(raw_query: str) -> str:
    q = raw_query.strip()
    if not q:
        raise ValueError("SPARQL query cannot be empty.")
    if _DISALLOWED_SPARQL_RE.search(q):
        raise ValueError("Only read-only SPARQL SELECT / ASK queries are permitted.")
    if not re.search(r"\b(SELECT|ASK)\b", q, re.IGNORECASE):
        raise ValueError("SPARQL query must contain a SELECT or ASK clause.")

    # Auto-prepend canonical prefixes if the query doesn't already declare `tbox:`
    if not re.search(r"PREFIX\s+tbox\s*:", q, re.IGNORECASE):
        q = DEFAULT_SPARQL_PREFIXES + "\n" + q
    return q


def run_cohort_sparql(
    query: str,
    patient_ids: list[str] | None = None,
    limit: int = 250,
    variant: str = "inferred",
) -> dict[str, Any]:
    """Execute a read-only SPARQL query across the modular cohort RDF Dataset."""
    prepared = _prepare_sparql_query(query)
    t0 = time.perf_counter()
    ds, meta = get_cohort_dataset(patient_ids=patient_ids, variant=variant)
    res = ds.query(prepared)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    if res.type == "ASK":
        return {
            "query_type": "ASK",
            "boolean": bool(res.askAnswer),
            "variables": [],
            "rows": [],
            "row_count": 1,
            "truncated": False,
            "elapsed_ms": elapsed_ms,
            "patients_queried": meta["patient_count"],
            "total_triples": meta["total_triples"],
        }

    variables = [str(v) for v in (res.vars or [])]
    rows: list[dict[str, Any]] = []
    truncated = False
    for idx, row in enumerate(res):
        if idx >= limit:
            truncated = True
            break
        row_obj: dict[str, Any] = {}
        for var_name, cell in zip(variables, row):
            formatted = _format_rdf_term(cell)
            row_obj[var_name] = formatted["short"] if isinstance(formatted, dict) else formatted
            row_obj[f"{var_name}_uri"] = (
                formatted["value"] if isinstance(formatted, dict) and formatted.get("type") == "uri" else None
            )
        rows.append(row_obj)

    return {
        "query_type": "SELECT",
        "variables": variables,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "elapsed_ms": elapsed_ms,
        "patients_queried": meta["patient_count"],
        "total_triples": meta["total_triples"],
    }


def run_preset_cohort_query(
    preset_id: str,
    patient_ids: list[str] | None = None,
    limit: int = 250,
) -> dict[str, Any]:
    if preset_id not in PRESET_COHORT_QUERIES:
        raise ValueError(
            f"Unknown preset '{preset_id}'. Available presets: {sorted(PRESET_COHORT_QUERIES.keys())}"
        )
    spec = PRESET_COHORT_QUERIES[preset_id]
    out = run_cohort_sparql(spec["sparql"], patient_ids=patient_ids, limit=limit)
    out["preset_id"] = preset_id
    out["title"] = spec["title"]
    out["description"] = spec["description"]
    out["sparql"] = spec["sparql"]
    return out


def get_cohort_kg_summary() -> dict[str, Any]:
    """Return modular ontology metadata, Named Graph triple counts, and preset SPARQL catalog."""
    manifest = ensure_shared_ontologies()
    _, meta = get_cohort_dataset()
    return {
        "architecture": "modular_shared_tbox_reference_named_graphs",
        "shared_ontology": manifest,
        "named_graphs": meta,
        "default_prefixes": DEFAULT_SPARQL_PREFIXES.strip(),
        "presets": [
            {
                "id": pid,
                "title": spec["title"],
                "description": spec["description"],
                "sparql": spec["sparql"],
            }
            for pid, spec in PRESET_COHORT_QUERIES.items()
        ],
    }
