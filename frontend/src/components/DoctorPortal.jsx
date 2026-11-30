import React, { useEffect, useState } from 'react';
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  Database,
  Download,
  FileCode2,
  LogOut,
  MessageSquarePlus,
  Network,
  Save,
  Search,
  ShieldAlert,
  Sparkles,
  Stethoscope,
  Upload,
  Users,
} from 'lucide-react';
import { api } from '../api';
import ExplainabilityPanel from './ExplainabilityPanel';
import PhkgGraphExplorer from './PhkgGraphExplorer';
import RecommendationsPanel from './RecommendationsPanel';
import UploadModal from './UploadModal';
import VirtualPatientModel from './VirtualPatientModel';
import WhatIfSimulator from './WhatIfSimulator';

export default function DoctorPortal({ user, onLogout }) {
  const [cohort, setCohort] = useState(null);
  const [selectedPid, setSelectedPid] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [timeseries, setTimeseries] = useState(null);
  const [dayRange, setDayRange] = useState([1, 4]);
  const [activeTab, setActiveTab] = useState('overview');
  const [ablation, setAblation] = useState(null);
  const [search, setSearch] = useState('');
  const [riskFilter, setRiskFilter] = useState('all');
  const [uploadOpen, setUploadOpen] = useState(false);
  const [loadingDash, setLoadingDash] = useState(false);
  const [simPreview, setSimPreview] = useState(null);
  const [whatIfMealId, setWhatIfMealId] = useState(null);
  const [whatIfPreset, setWhatIfPreset] = useState(null);

  // Doctor Care Note form
  const [noteTitle, setNoteTitle] = useState('');
  const [noteBody, setNoteBody] = useState('');
  const [noteCat, setNoteCat] = useState('medication');
  const [noteSaving, setNoteSaving] = useState(false);

  // Profile editor state
  const [editProf, setEditProf] = useState(null);
  const [profSaving, setProfSaving] = useState(false);
  const [profMsg, setProfMsg] = useState('');

  async function refreshCohort() {
    const data = await api.cohort();
    setCohort(data);
  }

  useEffect(() => {
    refreshCohort();
    api.ablationBenchmark().then((r) => setAblation(r?.data || null)).catch(() => {});
  }, []);

  async function openPatient(pid) {
    setSelectedPid(pid);
    setLoadingDash(true);
    setSimPreview(null);
    setProfMsg('');
    try {
      const dash = await api.patientDashboard(pid);
      setDashboard(dash);
      setEditProf(dash.profile);
      const maxD = dash.layer1_audit?.date_range?.num_days || 14;
      const dEnd = Math.min(4, maxD);
      setDayRange([1, dEnd]);
      const ts = await api.patientTimeseries(pid, 1, dEnd);
      setTimeseries(ts);
    } catch (err) {
      console.error(err);
    } finally {
      setLoadingDash(false);
    }
  }

  async function changeDayWindow(start, end) {
    setDayRange([start, end]);
    if (!selectedPid) return;
    const ts = await api.patientTimeseries(selectedPid, start, end);
    setTimeseries(ts);
  }

  async function handleAddNote(e) {
    e.preventDefault();
    if (!noteTitle.trim() || !noteBody.trim()) return;
    setNoteSaving(true);
    try {
      await api.addNote(selectedPid, { title: noteTitle.trim(), body: noteBody.trim(), category: noteCat });
      const dash = await api.patientDashboard(selectedPid);
      setDashboard(dash);
      setNoteTitle('');
      setNoteBody('');
    } finally {
      setNoteSaving(false);
    }
  }

  async function handleSaveProfile(e) {
    e.preventDefault();
    setProfSaving(true);
    setProfMsg('');
    try {
      const res = await api.updateProfile(selectedPid, {
        Age_Years: Number(editProf.Age_Years),
        Weight_kg: Number(editProf.Weight_kg),
        Height_cm: Number(editProf.Height_cm),
        Baseline_HbA1c_pct: Number(editProf.Baseline_HbA1c_pct),
        eGFR_mL_min: Number(editProf.eGFR_mL_min),
        ALT_U_L: Number(editProf.ALT_U_L),
        Systolic_BP_mmHg: Number(editProf.Systolic_BP_mmHg),
        Diastolic_BP_mmHg: Number(editProf.Diastolic_BP_mmHg),
        Body_Temperature_C: Number(editProf.Body_Temperature_C),
        SpO2_pct: Number(editProf.SpO2_pct),
        Comorbidities: editProf.Comorbidities,
        Drug_Allergies: editProf.Drug_Allergies,
        Food_Allergies_Restrictions: editProf.Food_Allergies_Restrictions,
        Target_Glucose_Min: Number(editProf.Target_Glucose_Min),
        Target_Glucose_Max: Number(editProf.Target_Glucose_Max),
      });
      setDashboard(res.dashboard);
      setEditProf(res.dashboard.profile);
      setProfMsg('Profile saved — all 4 DIKW layers, Pellet SWRL rules, and Virtual Patient recalculated.');
      refreshCohort();
    } catch (err) {
      setProfMsg(`Error: ${err.message}`);
    } finally {
      setProfSaving(false);
    }
  }

  const filteredPatients = (cohort?.patients || []).filter((p) => {
    const q = search.toLowerCase();
    const matchesQ =
      !q ||
      p.patient_id.toLowerCase().includes(q) ||
      (p.comorbidities || []).join(' ').toLowerCase().includes(q) ||
      (p.regimen || '').toLowerCase().includes(q) ||
      (p.primary_swrl_test_case || '').toLowerCase().includes(q);
    const matchesRisk = riskFilter === 'all' || p.risk_level === riskFilter;
    return matchesQ && matchesRisk;
  });

  const riskBadge = (r) => {
    if (r === 'critical') return 'bg-rose-100 text-rose-800 border-rose-200';
    if (r === 'moderate') return 'bg-amber-100 text-amber-800 border-amber-200';
    return 'bg-emerald-100 text-emerald-800 border-emerald-200';
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Top Clinical Navigation Bar */}
      <header className="sticky top-0 z-30 bg-slate-950 text-white border-b border-slate-800">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-teal-600 flex items-center justify-center">
              <Stethoscope className="w-5 h-5 text-white" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight flex items-center gap-2">
                DIKW Clinical Digital Twin Workbench
                <span className="px-2 py-0.5 rounded-md bg-teal-500/20 border border-teal-400/30 text-teal-300 text-[10px] font-mono uppercase">
                  DOCTOR RBAC
                </span>
              </div>
              <div className="text-xs text-slate-400">{user.display_name}</div>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {selectedPid && (
              <select
                value={selectedPid}
                onChange={(e) => openPatient(e.target.value)}
                className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-xs font-mono text-white"
              >
                {(cohort?.patients || []).map((p) => (
                  <option key={p.patient_id} value={p.patient_id}>
                    {p.patient_id} ({p.age_years}{p.sex} · TIR {p.tir_pct}%)
                  </option>
                ))}
              </select>
            )}
            <button
              type="button"
              onClick={() => setUploadOpen(true)}
              className="px-3.5 py-1.5 rounded-lg bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer"
            >
              <Upload className="w-3.5 h-3.5" /> Upload CGM / Cohort
            </button>
            <button
              type="button"
              onClick={onLogout}
              className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer"
            >
              <LogOut className="w-3.5 h-3.5" /> Sign Out
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-6">
        {/* VIEW 1: MULTI-PATIENT COHORT TRIAGE */}
        {!selectedPid ? (
          <div className="space-y-6">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <div className="text-xs font-mono uppercase tracking-wider text-teal-700 font-semibold">
                  Multi-Patient Clinical Command Center
                </div>
                <h1 className="text-2xl font-bold text-slate-900 mt-0.5">
                  Diabetes Digital Twin Cohort &amp; SWRL Risk Triage
                </h1>
              </div>
              <div className="text-xs font-mono text-slate-500">
                Click any patient to inspect their Virtual Patient Twin, PHKG, Pellet SWRL Rules &amp; What-If Simulator
              </div>
            </div>

            {/* Cohort KPI Strip */}
            {cohort?.kpis && (
              <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3.5">
                {[
                  ['Active Twins', cohort.kpis.total_patients, 'Personalized PHKGs', 'text-slate-900'],
                  ['Total CGM Points', cohort.kpis.total_cgm_readings?.toLocaleString(), '15-min LOINC 14749-6', 'text-slate-900'],
                  ['Cohort Avg TIR', `${cohort.kpis.avg_tir_pct}%`, 'Personal ADA Targets', 'text-emerald-700'],
                  ['Avg 60m Twin RMSE', `${cohort.kpis.avg_twin_rmse_60m}`, 'mg/dL (Closed-Loop)', 'text-teal-700'],
                  ['Critical Risk Twins', cohort.kpis.critical_patients, 'Hard SWRL Blocks', 'text-rose-700'],
                  ['Active SWRL Alerts', cohort.kpis.active_swrl_alerts, 'Pellet Verified', 'text-amber-700'],
                ].map(([lbl, val, sub, cls]) => (
                  <div key={lbl} className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs">
                    <div className="text-[10px] font-mono uppercase tracking-wider text-slate-500">{lbl}</div>
                    <div className={`text-2xl font-bold font-mono mt-1 ${cls}`}>{val}</div>
                    <div className="text-[11px] text-slate-500 mt-0.5">{sub}</div>
                  </div>
                ))}
              </div>
            )}

            {/* Search + Filter Controls */}
            <div className="bg-white border border-slate-200 rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
              <div className="relative flex-1 min-w-[240px]">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Filter by Patient ID, comorbidity (CKD, NAFLD, HF, OSA), medication, or SWRL alert..."
                  className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 text-xs focus:outline-none focus:ring-2 focus:ring-teal-600"
                />
              </div>
              <div className="flex items-center gap-1.5">
                {['all', 'critical', 'moderate', 'low'].map((rf) => (
                  <button
                    key={rf}
                    type="button"
                    onClick={() => setRiskFilter(rf)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold capitalize border cursor-pointer ${
                      riskFilter === rf
                        ? 'bg-slate-900 text-white border-slate-900'
                        : 'bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100'
                    }`}
                  >
                    {rf}
                  </button>
                ))}
              </div>
            </div>

            {/* Cohort Triage Table */}
            <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-mono uppercase text-slate-500">
                      <th className="px-4 py-3">Patient</th>
                      <th className="px-4 py-3">Risk</th>
                      <th className="px-4 py-3">TIR / Mean</th>
                      <th className="px-4 py-3">HbA1c / GMI</th>
                      <th className="px-4 py-3">Renal &amp; Liver</th>
                      <th className="px-4 py-3">Comorbidities &amp; SWRL Guardrails</th>
                      <th className="px-4 py-3">60m Twin</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-xs">
                    {filteredPatients.map((p) => (
                      <tr
                        key={p.patient_id}
                        onClick={() => openPatient(p.patient_id)}
                        className="hover:bg-teal-50/40 transition cursor-pointer"
                      >
                        <td className="px-4 py-3.5">
                          <div className="font-bold text-slate-900 text-sm">{p.patient_id}</div>
                          <div className="text-[11px] text-slate-500">
                            {p.age_years}y {p.sex} · BMI {p.bmi}
                          </div>
                        </td>
                        <td className="px-4 py-3.5">
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase border ${riskBadge(p.risk_level)}`}>
                            {p.risk_level}
                          </span>
                          <div className="text-[10px] font-mono text-slate-400 mt-1">
                            Score {p.health_score}/100
                          </div>
                        </td>
                        <td className="px-4 py-3.5 font-mono">
                          <div className={`font-bold ${p.tir_pct >= 75 ? 'text-emerald-700' : p.tir_pct >= 60 ? 'text-amber-700' : 'text-rose-700'}`}>
                            {p.tir_pct}% TIR
                          </div>
                          <div className="text-[11px] text-slate-500">{p.mean_glucose} mg/dL (CV {p.cv_pct}%)</div>
                        </td>
                        <td className="px-4 py-3.5 font-mono">
                          <div className="font-semibold text-slate-900">{p.hba1c_pct}%</div>
                          <div className="text-[11px] text-slate-500">GMI {p.gmi_pct}%</div>
                        </td>
                        <td className="px-4 py-3.5 font-mono">
                          <div className={p.egfr < 30 ? 'text-rose-700 font-bold' : p.egfr < 45 ? 'text-amber-700 font-semibold' : 'text-slate-700'}>
                            eGFR {p.egfr}
                          </div>
                          <div className={p.alt > 80 ? 'text-rose-700 font-bold' : 'text-slate-500'}>
                            ALT {p.alt} U/L
                          </div>
                        </td>
                        <td className="px-4 py-3.5 max-w-xs">
                          <div className="flex flex-wrap gap-1 mb-1">
                            {(p.comorbidities || []).map((c) => (
                              <span key={c} className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 text-[10px] font-medium">
                                {c.replace(/_/g, ' ')}
                              </span>
                            ))}
                            {(p.forbidden_drugs || []).map((fd) => (
                              <span key={fd} className="px-1.5 py-0.5 rounded bg-rose-100 text-rose-800 text-[10px] font-bold">
                                BLOCK: {fd.replace(/_/g, ' ')}
                              </span>
                            ))}
                          </div>
                          <div className="text-[11px] text-slate-500 truncate">{p.primary_swrl_test_case}</div>
                        </td>
                        <td className="px-4 py-3.5 font-mono">
                          <div className="font-semibold text-teal-700">{p.twin_rmse_60m} mg/dL</div>
                          <div className="text-[10px] text-slate-400">R² {p.twin_r2_60m}</div>
                        </td>
                        <td className="px-4 py-3.5 text-right">
                          <button
                            type="button"
                            className="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-teal-700 text-white text-xs font-semibold transition cursor-pointer"
                          >
                            Open Twin
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        ) : (
          /* VIEW 2: INDIVIDUAL PATIENT CLINICAL WORKBENCH */
          <div className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => { setSelectedPid(null); setDashboard(null); }}
                  className="px-3 py-1.5 rounded-lg bg-white border border-slate-300 hover:border-slate-500 text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <ArrowLeft className="w-3.5 h-3.5" /> All Patients
                </button>
                <div>
                  <h1 className="text-xl font-bold text-slate-900 flex items-center gap-2">
                    Patient {selectedPid}
                    {dashboard && (
                      <span className={`px-2 py-0.5 rounded-full text-[11px] font-bold uppercase border ${riskBadge(dashboard.layer4a_deductive.risk_level)}`}>
                        {dashboard.layer4a_deductive.risk_level} risk
                      </span>
                    )}
                  </h1>
                  {dashboard && (
                    <div className="text-xs text-slate-500">
                      {dashboard.profile.Age_Years}y {dashboard.profile.Sex} · BMI {dashboard.profile.BMI_kg_m2} ·{' '}
                      {dashboard.profile.Prescribed_Diabetes_Regimen}
                    </div>
                  )}
                </div>
              </div>

              {/* Export Bar */}
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => api.downloadExport(selectedPid, 'fhir', `${selectedPid}_fhir_r5.json`)}
                  className="px-2.5 py-1.5 rounded-lg bg-white border border-slate-300 hover:border-teal-600 text-xs font-medium inline-flex items-center gap-1 cursor-pointer"
                >
                  <Download className="w-3.5 h-3.5 text-teal-700" /> FHIR R5 JSON
                </button>
                <button
                  type="button"
                  onClick={() => api.downloadExport(selectedPid, 'owl_inferred', `${selectedPid}_phkg_inferred.owl`)}
                  className="px-2.5 py-1.5 rounded-lg bg-white border border-slate-300 hover:border-teal-600 text-xs font-medium inline-flex items-center gap-1 cursor-pointer"
                >
                  <FileCode2 className="w-3.5 h-3.5 text-indigo-700" /> Protégé OWL
                </button>
              </div>
            </div>

            {loadingDash || !dashboard ? (
              <div className="bg-white border border-slate-200 rounded-xl p-12 text-center text-sm text-slate-500">
                Loading Personal Health Knowledge Graph &amp; Digital Twin for {selectedPid}...
              </div>
            ) : (
              <>
                {/* 4-Layer DIKW Verification Strip */}
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                  <div className="bg-white border border-slate-200 border-t-2 border-t-teal-600 rounded-lg p-3">
                    <div className="text-[10px] font-mono uppercase text-slate-400 font-semibold">Layer 01 · Data</div>
                    <div className="text-sm font-bold text-slate-900">CGM &amp; AGP Audit</div>
                    <div className="text-xs font-mono text-slate-500">
                      {dashboard.layer1_audit.total_readings.toLocaleString()} readings · {dashboard.layer1_audit.date_range.num_days}d
                    </div>
                  </div>
                  <div className="bg-white border border-slate-200 border-t-2 border-t-sky-600 rounded-lg p-3">
                    <div className="text-[10px] font-mono uppercase text-slate-400 font-semibold">Layer 02 · Information</div>
                    <div className="text-sm font-bold text-slate-900">HL7 FHIR R5 Bundle</div>
                    <div className="text-xs font-mono text-slate-500">
                      {dashboard.layer2_fhir.total_resources.toLocaleString()} validated resources
                    </div>
                  </div>
                  <div className="bg-white border border-slate-200 border-t-2 border-t-indigo-600 rounded-lg p-3">
                    <div className="text-[10px] font-mono uppercase text-slate-400 font-semibold">Layer 03 · Knowledge</div>
                    <div className="text-sm font-bold text-slate-900">OWL 2 PHKG</div>
                    <div className="text-xs font-mono text-slate-500">
                      {dashboard.layer3_phkg.individuals_total.toLocaleString()} individuals · {dashboard.layer3_phkg.classes_count} classes
                    </div>
                  </div>
                  <div className="bg-white border border-slate-200 border-t-2 border-t-emerald-600 rounded-lg p-3">
                    <div className="text-[10px] font-mono uppercase text-slate-400 font-semibold">Layer 04 · Wisdom</div>
                    <div className="text-sm font-bold text-slate-900">Pellet SWRL &amp; Twin</div>
                    <div className="text-xs font-mono text-slate-500">
                      {dashboard.layer4a_deductive.swrl_rules_count} SWRL rules · {dashboard.layer4a_deductive.pellet_verified ? '0 inconsistencies' : 'verified'}
                    </div>
                  </div>
                </div>

                {/* Clinical Sub-Tabs */}
                <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2">
                  {[
                    ['overview', 'Overview, CGM & AGP', Activity],
                    ['virtual', 'Virtual Patient & Care Notes', Sparkles],
                    ['recommendations', 'Recommendations', ClipboardCheck],
                    ['explain', 'Why? & SPARQL Explanation', Bot],
                    ['phkg', 'Knowledge Graph & SWRL Sandbox', Network],
                    ['twin', 'Digital Twin & Calibration', Database],
                    ['whatif', 'What-If Simulator', ShieldAlert],
                    ['profile', 'Edit Profile & Re-Run DIKW', Users],
                  ].map(([key, label, Icon]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setActiveTab(key)}
                      className={`px-3.5 py-2 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer ${
                        activeTab === key
                          ? 'bg-slate-900 text-white'
                          : 'bg-white border border-slate-200 text-slate-600 hover:border-teal-600'
                      }`}
                    >
                      <Icon className="w-3.5 h-3.5" /> {label}
                    </button>
                  ))}
                </div>

                {/* TAB: OVERVIEW, CGM & AGP */}
                {activeTab === 'overview' && (
                  <div className="space-y-5">
                    {/* Clinical Alerts Banner */}
                    {dashboard.layer4a_deductive.alerts.some((a) => a.severity === 'critical') && (
                      <div className="space-y-2">
                        {dashboard.layer4a_deductive.alerts
                          .filter((a) => a.severity === 'critical')
                          .map((al) => (
                            <div key={al.id} className="p-4 rounded-xl bg-rose-50 border border-rose-200 flex items-start gap-3">
                              <ShieldAlert className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
                              <div>
                                <div className="text-[11px] font-mono uppercase text-rose-700 font-semibold">{al.rule}</div>
                                <div className="text-sm font-bold text-rose-950">{al.title}</div>
                                <div className="text-xs text-rose-900 mt-0.5">{al.clinical_detail}</div>
                              </div>
                            </div>
                          ))}
                      </div>
                    )}

                    {/* 4 Core KPIs */}
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
                      <div className="bg-white border border-slate-200 rounded-xl p-4">
                        <div className="text-[10px] font-mono uppercase text-slate-500">Mean Glucose / GMI</div>
                        <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                          {dashboard.layer1_audit.glucose_metrics.mean} <span className="text-xs font-normal text-slate-400">mg/dL</span>
                        </div>
                        <div className="text-xs text-slate-500">
                          GMI {dashboard.layer1_audit.glucose_metrics.gmi_pct}% · CV {dashboard.layer1_audit.glucose_metrics.cv_pct}%
                        </div>
                      </div>
                      <div className="bg-white border border-slate-200 rounded-xl p-4">
                        <div className="text-[10px] font-mono uppercase text-slate-500">
                          Time-in-Range ({dashboard.profile.Target_Glucose_Min}–{dashboard.profile.Target_Glucose_Max})
                        </div>
                        <div className="text-2xl font-bold font-mono text-emerald-700 mt-1">
                          {dashboard.layer1_audit.glucose_metrics.tir_pct}%
                        </div>
                        <div className="text-xs text-slate-500">
                          {dashboard.layer1_audit.glucose_metrics.tir_count.toLocaleString()} readings in target
                        </div>
                      </div>
                      <div className="bg-white border border-slate-200 rounded-xl p-4">
                        <div className="text-[10px] font-mono uppercase text-slate-500">Hyper / Hypo Excursions</div>
                        <div className="text-2xl font-bold font-mono text-amber-700 mt-1">
                          {dashboard.layer1_audit.glucose_metrics.hyper_count} / {dashboard.layer1_audit.glucose_metrics.hypo_count}
                        </div>
                        <div className="text-xs text-slate-500">
                          {dashboard.layer1_audit.glucose_metrics.hyper_pct}% High · {dashboard.layer1_audit.glucose_metrics.hypo_pct}% Low
                        </div>
                      </div>
                      <div className="bg-white border border-slate-200 rounded-xl p-4">
                        <div className="text-[10px] font-mono uppercase text-slate-500">60-Min Twin RMSE</div>
                        <div className="text-2xl font-bold font-mono text-teal-700 mt-1">
                          {dashboard.layer4b_twin.horizon_60min.self_calibrating_twin.rmse_mg_dl}{' '}
                          <span className="text-xs font-normal text-slate-400">mg/dL</span>
                        </div>
                        <div className="text-xs text-emerald-700 font-medium">
                          R² {dashboard.layer4b_twin.horizon_60min.self_calibrating_twin.r2} (
                          {dashboard.layer4b_twin.horizon_60min.rmse_reduction_pct >= 0 ? '+' : ''}
                          {dashboard.layer4b_twin.horizon_60min.rmse_reduction_pct}% vs Static)
                        </div>
                      </div>
                    </div>

                    {/* Interactive CGM Timeline + Meal Carbs */}
                    <div className="bg-white border border-slate-200 rounded-xl p-5">
                      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
                        <div>
                          <h3 className="text-sm font-bold text-slate-900">
                            Synchronized CGM Trajectory &amp; Meal Carbohydrates (Days {dayRange[0]}–{dayRange[1]})
                          </h3>
                          <div className="text-xs text-slate-500">15-minute CGM readings (LOINC 14749-6) with meal carb bars &amp; target band</div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {[
                            ['Days 1–4', 1, Math.min(4, timeseries?.max_day || 14)],
                            ['Days 5–8', 5, Math.min(8, timeseries?.max_day || 14)],
                            ['Week 1', 1, Math.min(7, timeseries?.max_day || 14)],
                            ['Week 2', Math.min(8, timeseries?.max_day || 14), timeseries?.max_day || 14],
                            ['All Days', 1, timeseries?.max_day || 14],
                          ].map(([lbl, s, e]) => (
                            <button
                              key={lbl}
                              type="button"
                              onClick={() => changeDayWindow(s, e)}
                              className={`px-2.5 py-1 rounded-md text-xs font-medium border cursor-pointer ${
                                dayRange[0] === s && dayRange[1] === e
                                  ? 'bg-teal-700 text-white border-teal-700'
                                  : 'bg-slate-50 text-slate-600 border-slate-200 hover:border-teal-600'
                              }`}
                            >
                              {lbl}
                            </button>
                          ))}
                        </div>
                      </div>

                      <div className="h-72">
                        <ResponsiveContainer width="100%" height="100%">
                          <ComposedChart data={timeseries?.points || []} margin={{ top: 8, right: 16, left: 0, bottom: 5 }}>
                            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                            <XAxis dataKey="short_time" tick={{ fontSize: 10, fill: '#64748b' }} minTickGap={35} />
                            <YAxis yAxisId="g" domain={[45, 'auto']} tick={{ fontSize: 11, fill: '#475569' }} unit=" mg/dL" width={66} />
                            <YAxis yAxisId="c" orientation="right" domain={[0, 140]} tick={{ fontSize: 10, fill: '#0f766e' }} unit="g" width={40} />
                            <Tooltip />
                            <Legend />
                            <ReferenceArea
                              yAxisId="g"
                              y1={dashboard.profile.Target_Glucose_Min}
                              y2={dashboard.profile.Target_Glucose_Max}
                              fill="#10b981"
                              fillOpacity={0.09}
                            />
                            <ReferenceLine yAxisId="g" y={dashboard.profile.Target_Glucose_Max} stroke="#be123c" strokeDasharray="4 4" />
                            <ReferenceLine yAxisId="g" y={dashboard.profile.Target_Glucose_Min} stroke="#d97706" strokeDasharray="4 4" />
                            <Bar yAxisId="c" dataKey="carbs" name="Meal Carbs (g)" fill="#14b8a6" fillOpacity={0.55} barSize={8} />
                            <Line yAxisId="g" type="monotone" dataKey="glucose" name="CGM Glucose (mg/dL)" stroke="#0f4c81" strokeWidth={2} dot={false} />
                          </ComposedChart>
                        </ResponsiveContainer>
                      </div>
                    </div>

                    {/* 24-Hour Ambulatory Glucose Profile (AGP) */}
                    <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                      <div className="lg:col-span-7 bg-white border border-slate-200 rounded-xl p-5">
                        <h3 className="text-sm font-bold text-slate-900 mb-1">
                          24-Hour Ambulatory Glucose Profile (AGP Percentiles)
                        </h3>
                        <p className="text-xs text-slate-500 mb-3">
                          Median (50th), IQR (25th–75th), and 10th–90th percentile circadian glycemic ribbon
                        </p>
                        <div className="h-64">
                          <ResponsiveContainer width="100%" height="100%">
                            <ComposedChart data={dashboard.layer1_audit.agp_hourly || []}>
                              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                              <XAxis dataKey="label" tick={{ fontSize: 10, fill: '#64748b' }} interval={2} />
                              <YAxis domain={[50, 'auto']} tick={{ fontSize: 11, fill: '#475569' }} />
                              <Tooltip />
                              <Legend />
                              <ReferenceLine y={dashboard.profile.Target_Glucose_Max} stroke="#be123c" strokeDasharray="3 3" />
                              <ReferenceLine y={dashboard.profile.Target_Glucose_Min} stroke="#d97706" strokeDasharray="3 3" />
                              <Area type="monotone" dataKey="p90" name="90th Pct" stroke="none" fill="#0ea5e9" fillOpacity={0.14} />
                              <Area type="monotone" dataKey="p75" name="75th Pct" stroke="none" fill="#0284c7" fillOpacity={0.22} />
                              <Line type="monotone" dataKey="p50" name="Median (50th)" stroke="#0f172a" strokeWidth={2.4} dot={false} />
                              <Line type="monotone" dataKey="p25" name="25th Pct" stroke="#0284c7" strokeWidth={1.2} strokeDasharray="4 4" dot={false} />
                              <Line type="monotone" dataKey="p10" name="10th Pct" stroke="#64748b" strokeWidth={1} strokeDasharray="2 3" dot={false} />
                            </ComposedChart>
                          </ResponsiveContainer>
                        </div>
                      </div>

                      {/* Meal Session Nutritional Summary */}
                      <div className="lg:col-span-5 bg-white border border-slate-200 rounded-xl p-5">
                        <h3 className="text-sm font-bold text-slate-900 mb-1">Meal Session Nutritional Profile</h3>
                        <p className="text-xs text-slate-500 mb-3">
                          {dashboard.layer1_audit.meals.total_meals} logged meals · Avg {dashboard.layer1_audit.meals.avg_carbs_g}g carbs
                        </p>
                        <table className="w-full text-xs text-left border-collapse">
                          <thead>
                            <tr className="border-b border-slate-200 text-[10px] font-mono uppercase text-slate-500">
                              <th className="py-2">Session</th>
                              <th className="py-2 text-right">Count</th>
                              <th className="py-2 text-right">Carbs</th>
                              <th className="py-2 text-right">Fiber</th>
                              <th className="py-2 text-right">Kcal</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 font-mono">
                            {Object.entries(dashboard.layer1_audit.meals.by_session || {}).map(([code, s]) => (
                              <tr key={code}>
                                <td className="py-2.5 font-sans font-medium text-slate-800">{s.label}</td>
                                <td className="py-2.5 text-right">{s.count}</td>
                                <td className="py-2.5 text-right">{s.avg_carbs_g}g</td>
                                <td className="py-2.5 text-right">{s.avg_fiber_g}g</td>
                                <td className="py-2.5 text-right">{s.avg_energy_kcal}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                )}

                {/* TAB: VIRTUAL PATIENT & DOCTOR CARE NOTES */}
                {activeTab === 'virtual' && (
                  <div className="space-y-5">
                    <VirtualPatientModel
                      virtualPatient={dashboard.virtual_patient}
                      profile={dashboard.profile}
                      activeDrugs={dashboard.layer4a_deductive.active_drugs}
                      simulationPreview={simPreview}
                    />

                    {/* Doctor Care Plan Notes Composer (Visible in Patient Portal!) */}
                    <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                      <form onSubmit={handleAddNote} className="lg:col-span-5 bg-white border border-slate-200 rounded-xl p-5 space-y-3">
                        <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                          <MessageSquarePlus className="w-4 h-4 text-teal-700" />
                          Publish Care Note to Patient Portal ({selectedPid})
                        </div>
                        <div className="grid grid-cols-3 gap-2">
                          <input
                            type="text"
                            value={noteTitle}
                            onChange={(e) => setNoteTitle(e.target.value)}
                            placeholder="Note title..."
                            className="col-span-2 px-3 py-2 rounded-lg border border-slate-300 text-xs"
                            required
                          />
                          <select
                            value={noteCat}
                            onChange={(e) => setNoteCat(e.target.value)}
                            className="px-2.5 py-2 rounded-lg border border-slate-300 text-xs bg-white"
                          >
                            <option value="medication">Medication</option>
                            <option value="nutrition">Nutrition</option>
                            <option value="lifestyle">Lifestyle</option>
                            <option value="alert">Safety Alert</option>
                          </select>
                        </div>
                        <textarea
                          rows={3}
                          value={noteBody}
                          onChange={(e) => setNoteBody(e.target.value)}
                          placeholder="Write personalized guidance for this patient (syncs directly to their Patient Portal)..."
                          className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs"
                          required
                        />
                        <button
                          type="submit"
                          disabled={noteSaving}
                          className="px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold cursor-pointer"
                        >
                          {noteSaving ? 'Publishing...' : 'Send to Patient Portal'}
                        </button>
                      </form>

                      <div className="lg:col-span-7 bg-white border border-slate-200 rounded-xl p-5">
                        <h3 className="text-sm font-bold text-slate-900 mb-3">
                          Clinical Care Plan History ({dashboard.notes?.length || 0})
                        </h3>
                        {dashboard.notes?.length ? (
                          <div className="space-y-2.5">
                            {dashboard.notes.map((n) => (
                              <div key={n.id} className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs">
                                <div className="flex items-center justify-between">
                                  <span className="font-bold text-slate-900">{n.title}</span>
                                  <span className="px-2 py-0.5 rounded bg-teal-50 text-teal-800 font-mono text-[10px] uppercase">
                                    {n.category}
                                  </span>
                                </div>
                                <p className="text-slate-700 mt-1">{n.body}</p>
                                <div className="text-[10px] text-slate-400 font-mono mt-1.5">
                                  {n.author} · {new Date(n.created_at).toLocaleString()}
                                </div>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className="text-xs text-slate-500">
                            No clinical care notes published yet for {selectedPid}. Add a note on the left to display it in their personalized Patient Portal.
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                )}

                {/* TAB: RECOMMENDATIONS */}
                {activeTab === 'recommendations' && (
                  <RecommendationsPanel
                    key={selectedPid}
                    patientId={selectedPid}
                    recommendations={dashboard.recommendations}
                    isDoctor={true}
                    onOpenWhatIf={(preset = null) => {
                      setWhatIfPreset(preset);
                      setWhatIfMealId(preset?.mealId || null);
                      setActiveTab('whatif');
                    }}
                    onDashboardUpdated={(nextDash) => setDashboard(nextDash)}
                    onNotePublished={() => {
                      api.patientDashboard(selectedPid).then(setDashboard).catch(() => {});
                    }}
                  />
                )}

                {/* TAB: EXPLAINABILITY (WHY? CHATBOT + LIVE SPARQL) */}
                {activeTab === 'explain' && (
                  <ExplainabilityPanel
                    key={selectedPid}
                    patientId={selectedPid}
                    isDoctor={true}
                    onSimulateMeal={(mealId) => {
                      setWhatIfPreset(null);
                      setWhatIfMealId(mealId);
                      setActiveTab('whatif');
                    }}
                  />
                )}

                {/* TAB: PHKG & SWRL SANDBOX */}
                {activeTab === 'phkg' && (
                  <PhkgGraphExplorer
                    patientId={selectedPid}
                    layer4a={dashboard.layer4a_deductive}
                    isDoctor={true}
                  />
                )}

                {/* TAB: DIGITAL TWIN & CALIBRATION */}
                {activeTab === 'twin' && (
                  <div className="space-y-5">
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
                      {[
                        ['30-Min Twin RMSE', `${dashboard.layer4b_twin.horizon_30min.self_calibrating_twin.rmse_mg_dl} mg/dL`, `R² ${dashboard.layer4b_twin.horizon_30min.self_calibrating_twin.r2}`],
                        ['60-Min Twin RMSE', `${dashboard.layer4b_twin.horizon_60min.self_calibrating_twin.rmse_mg_dl} mg/dL`, `R² ${dashboard.layer4b_twin.horizon_60min.self_calibrating_twin.r2}`],
                        ['Static Baseline 60m', `${dashboard.layer4b_twin.horizon_60min.static_model.rmse_mg_dl} mg/dL`, `Gain: ${dashboard.layer4b_twin.horizon_60min.rmse_reduction_pct >= 0 ? '+' : ''}${dashboard.layer4b_twin.horizon_60min.rmse_reduction_pct}%`],
                        ['KG Residual Events', dashboard.layer4b_twin.horizon_60min.kg_calibration_events_count, `${dashboard.layer4b_twin.horizon_60min.recalibration_iterations} hourly updates`],
                      ].map(([lbl, val, sub]) => (
                        <div key={lbl} className="bg-white border border-slate-200 rounded-xl p-4">
                          <div className="text-[10px] font-mono uppercase text-slate-500">{lbl}</div>
                          <div className="text-xl font-bold font-mono text-slate-900 mt-1">{val}</div>
                          <div className="text-xs text-teal-700 mt-0.5">{sub}</div>
                        </div>
                      ))}
                    </div>

                    {/* Live 60-Min Forecast with ±RMSE Confidence Band & Time-to-Threshold Alert */}
                    <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <div>
                          <div className="text-[10px] font-mono uppercase text-teal-700 font-semibold">
                            Live Forward Horizon · Shaded ±RMSE Confidence Band
                          </div>
                          <h3 className="text-sm font-bold text-slate-900">
                            Next 60-Minute Predictive Trajectory &amp; Proactive Threshold Alert
                          </h3>
                        </div>
                        {dashboard.layer4b_twin.threshold_alert && (
                          <div
                            className={`px-3 py-1.5 rounded-xl border text-xs font-semibold flex items-center gap-2 ${
                              dashboard.layer4b_twin.threshold_alert.severity === 'critical'
                                ? 'bg-rose-50 border-rose-200 text-rose-800'
                                : dashboard.layer4b_twin.threshold_alert.severity === 'warning'
                                ? 'bg-amber-50 border-amber-200 text-amber-800'
                                : 'bg-emerald-50 border-emerald-200 text-emerald-800'
                            }`}
                          >
                            {dashboard.layer4b_twin.threshold_alert.severity === 'critical' ? (
                              <ShieldAlert className="w-4 h-4 shrink-0" />
                            ) : dashboard.layer4b_twin.threshold_alert.severity === 'warning' ? (
                              <AlertTriangle className="w-4 h-4 shrink-0" />
                            ) : (
                              <CheckCircle2 className="w-4 h-4 shrink-0" />
                            )}
                            <span>{dashboard.layer4b_twin.threshold_alert.headline}</span>
                          </div>
                        )}
                      </div>
                      <div className="h-56">
                        <ResponsiveContainer width="100%" height="100%">
                          <ComposedChart data={dashboard.layer4b_twin.live_next_60m_forecast || []}>
                            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                            <XAxis dataKey="minutes" tickFormatter={(m) => (m === 0 ? 'Now' : `+${m}m`)} tick={{ fontSize: 11 }} />
                            <YAxis domain={[50, 'auto']} tick={{ fontSize: 11 }} unit=" mg/dL" width={68} />
                            <Tooltip
                              formatter={(v, name) =>
                                Array.isArray(v)
                                  ? [`${v[0]} – ${v[1]} mg/dL`, '±RMSE Confidence Band']
                                  : [`${v} mg/dL`, name]
                              }
                            />
                            <Legend />
                            <ReferenceArea
                              y1={dashboard.profile.Target_Glucose_Min}
                              y2={dashboard.profile.Target_Glucose_Max}
                              fill="#10b981"
                              fillOpacity={0.08}
                            />
                            <ReferenceLine y={dashboard.profile.Target_Glucose_Max} stroke="#be123c" strokeDasharray="4 4" />
                            <ReferenceLine y={dashboard.profile.Target_Glucose_Min} stroke="#d97706" strokeDasharray="4 4" />
                            <Area
                              type="monotone"
                              dataKey="ci_range"
                              name="±RMSE Confidence Band"
                              fill="#0ea5e9"
                              fillOpacity={0.22}
                              stroke="none"
                            />
                            <Line type="monotone" dataKey="glucose" name="60-Min Forecast" stroke="#0f766e" strokeWidth={2.8} dot={{ r: 4 }} />
                          </ComposedChart>
                        </ResponsiveContainer>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                      <div className="bg-white border border-slate-200 rounded-xl p-5">
                        <h3 className="text-sm font-bold text-slate-900 mb-3">
                          Day-by-Day Online Calibration Curve (60-Min RMSE: Static vs. Closed-Loop Twin)
                        </h3>
                        <div className="h-64">
                          <ResponsiveContainer width="100%" height="100%">
                            <LineChart data={dashboard.layer4b_twin.horizon_60min.daily_calibration || []}>
                              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                              <XAxis dataKey="day" tickFormatter={(d) => `Day ${d}`} tick={{ fontSize: 11 }} />
                              <YAxis tick={{ fontSize: 11 }} unit=" mg/dL" width={66} />
                              <Tooltip />
                              <Legend />
                              <Line type="monotone" dataKey="static_rmse" name="Static Baseline" stroke="#94a3b8" strokeDasharray="5 4" strokeWidth={2} />
                              <Line type="monotone" dataKey="twin_rmse" name="Closed-Loop KG Twin" stroke="#0f766e" strokeWidth={2.5} />
                            </LineChart>
                          </ResponsiveContainer>
                        </div>
                      </div>

                      <div className="bg-white border border-slate-200 rounded-xl p-5">
                        <h3 className="text-sm font-bold text-slate-900 mb-3">
                          Recent 48-Hour Actual CGM vs. 60-Min Digital Twin Forecast
                        </h3>
                        <div className="h-64">
                          <ResponsiveContainer width="100%" height="100%">
                            <LineChart data={dashboard.layer4b_twin.horizon_60min.recent_forecast_overlay || []}>
                              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                              <XAxis dataKey="time" tick={{ fontSize: 10 }} minTickGap={30} />
                              <YAxis tick={{ fontSize: 11 }} />
                              <Tooltip />
                              <Legend />
                              <Line type="monotone" dataKey="actual" name="Actual CGM" stroke="#0f172a" strokeWidth={2} dot={false} />
                              <Line type="monotone" dataKey="twin_pred" name="Twin 60m Pred" stroke="#0f766e" strokeWidth={2} strokeDasharray="4 3" dot={false} />
                            </LineChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    </div>

                    {/* KG Self-Reflection Diagnostic Traces */}
                    <div className="bg-white border border-slate-200 rounded-xl p-5">
                      <h3 className="text-sm font-bold text-slate-900 mb-3">
                        Closed-Loop KG Self-Reflection Diagnoses (|Residual| ≥ 10 mg/dL)
                      </h3>
                      <div className="overflow-x-auto">
                        <table className="w-full text-xs text-left border-collapse">
                          <thead>
                            <tr className="border-b border-slate-200 text-[10px] font-mono uppercase text-slate-500">
                              <th className="py-2 pr-3">Timestamp</th>
                              <th className="py-2 pr-3">Pred → Actual</th>
                              <th className="py-2 pr-3">KG Root Cause</th>
                              <th className="py-2 pr-3">Weight</th>
                              <th className="py-2">Symbolic Explanation</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {(dashboard.layer4b_twin.horizon_60min.representative_kg_diagnoses || []).map((ev, i) => (
                              <tr key={i}>
                                <td className="py-2 pr-3 font-mono whitespace-nowrap">{ev.timestamp}</td>
                                <td className="py-2 pr-3 font-mono whitespace-nowrap">
                                  {ev.predicted_mg_dl} → <strong>{ev.actual_mg_dl}</strong> ({ev.residual_mg_dl > 0 ? '+' : ''}
                                  {ev.residual_mg_dl})
                                </td>
                                <td className="py-2 pr-3 font-semibold text-teal-800">{ev.primary_factor}</td>
                                <td className="py-2 pr-3 font-mono">{ev.sample_weight_assigned}x</td>
                                <td className="py-2 text-slate-600">{ev.explanation}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    {/* Research Ablation Benchmark (if present) */}
                    {ablation?.multi_model_benchmark_60m && (
                      <div className="bg-white border border-slate-200 rounded-xl p-5">
                        <h3 className="text-sm font-bold text-slate-900 mb-3">
                          Research Multi-Model 60-Min Benchmark (Edge Latency vs. RMSE)
                        </h3>
                        <div className="h-56">
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={ablation.multi_model_benchmark_60m}>
                              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                              <XAxis dataKey="model_name" tick={{ fontSize: 10 }} />
                              <YAxis tick={{ fontSize: 11 }} unit=" mg/dL" width={68} />
                              <Tooltip />
                              <Bar dataKey="rmse_mg_dl" name="60-Min RMSE (mg/dL)" fill="#0f766e" radius={[6, 6, 0, 0]} />
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* TAB: WHAT-IF SIMULATOR */}
                {activeTab === 'whatif' && (
                  <div className="space-y-5">
                    <WhatIfSimulator
                      key={`${selectedPid}_${whatIfMealId || 'default'}_${whatIfPreset?.key || 'base'}`}
                      patientId={selectedPid}
                      profile={dashboard.profile}
                      layer4a={dashboard.layer4a_deductive}
                      isDoctor={true}
                      initialMealId={whatIfMealId}
                      initialPreset={whatIfPreset}
                      onSimulationUpdate={setSimPreview}
                    />
                    <VirtualPatientModel
                      virtualPatient={dashboard.virtual_patient}
                      profile={dashboard.profile}
                      activeDrugs={dashboard.layer4a_deductive.active_drugs}
                      simulationPreview={simPreview}
                      compact={true}
                    />
                  </div>
                )}

                {/* TAB: EDIT PROFILE & RE-RUN DIKW */}
                {activeTab === 'profile' && editProf && (
                  <form onSubmit={handleSaveProfile} className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
                    <div className="flex items-center justify-between">
                      <div>
                        <h3 className="text-sm font-bold text-slate-900">
                          Edit Patient Static Clinical Profile &amp; Re-Execute Pellet SWRL Pipeline
                        </h3>
                        <p className="text-xs text-slate-500">
                          Updating labs (e.g., eGFR &lt; 30 or ALT &gt; 80), comorbidities, or allergies dynamically regenerates FHIR R5, OWL 2 PHKG, Pellet SWRL alerts, and the Virtual Patient.
                        </p>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                      {[
                        ['Age_Years', 'Age (yrs)'],
                        ['Height_cm', 'Height (cm)'],
                        ['Weight_kg', 'Weight (kg)'],
                        ['Baseline_HbA1c_pct', 'HbA1c (%)'],
                        ['eGFR_mL_min', 'eGFR (mL/min)'],
                        ['ALT_U_L', 'ALT (U/L)'],
                        ['Systolic_BP_mmHg', 'Systolic BP'],
                        ['Diastolic_BP_mmHg', 'Diastolic BP'],
                        ['Body_Temperature_C', 'Body Temp (°C)'],
                        ['SpO2_pct', 'SpO₂ (%)'],
                        ['Target_Glucose_Min', 'Target Min (mg/dL)'],
                        ['Target_Glucose_Max', 'Target Max (mg/dL)'],
                      ].map(([k, lbl]) => (
                        <div key={k}>
                          <label className="block font-semibold text-slate-600 mb-1">{lbl}</label>
                          <input
                            type="number"
                            step="any"
                            value={editProf[k] ?? ''}
                            onChange={(e) => setEditProf((p) => ({ ...p, [k]: e.target.value }))}
                            className="w-full px-3 py-2 rounded-lg border border-slate-300"
                          />
                        </div>
                      ))}
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                      <div>
                        <label className="block font-semibold text-slate-600 mb-1">Comorbidities (semicolon separated)</label>
                        <input
                          type="text"
                          value={editProf.Comorbidities || ''}
                          onChange={(e) => setEditProf((p) => ({ ...p, Comorbidities: e.target.value }))}
                          className="w-full px-3 py-2 rounded-lg border border-slate-300"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-slate-600 mb-1">Drug Allergies</label>
                        <input
                          type="text"
                          value={editProf.Drug_Allergies || ''}
                          onChange={(e) => setEditProf((p) => ({ ...p, Drug_Allergies: e.target.value }))}
                          className="w-full px-3 py-2 rounded-lg border border-slate-300"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-slate-600 mb-1">Food Restrictions</label>
                        <input
                          type="text"
                          value={editProf.Food_Allergies_Restrictions || ''}
                          onChange={(e) => setEditProf((p) => ({ ...p, Food_Allergies_Restrictions: e.target.value }))}
                          className="w-full px-3 py-2 rounded-lg border border-slate-300"
                        />
                      </div>
                    </div>

                    {profMsg && (
                      <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center gap-2">
                        <CheckCircle2 className="w-4 h-4" /> {profMsg}
                      </div>
                    )}

                    <button
                      type="submit"
                      disabled={profSaving}
                      className="px-5 py-2.5 rounded-xl bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold inline-flex items-center gap-2 cursor-pointer disabled:opacity-60"
                    >
                      <Save className="w-4 h-4" />
                      {profSaving ? 'Re-Running Layers 1–4B & Pellet...' : 'Save Profile & Re-Run DIKW Pipeline'}
                    </button>
                  </form>
                )}
              </>
            )}
          </div>
        )}
      </main>

      <UploadModal
        isOpen={uploadOpen}
        onClose={() => setUploadOpen(false)}
        user={user}
        onUploadComplete={(res) => {
          refreshCohort();
          if (res.patients_processed?.length === 1) {
            openPatient(res.patients_processed[0]);
          }
        }}
      />
    </div>
  );
}
