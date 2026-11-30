import React, { useEffect, useState } from 'react';
import {
  Area,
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
  Bot,
  CheckCircle2,
  ClipboardCheck,
  Download,
  HeartPulse,
  LogOut,
  MessageCircle,
  Pill,
  ShieldAlert,
  Sparkles,
  Upload,
  Utensils,
} from 'lucide-react';
import { api } from '../api';
import ExplainabilityPanel from './ExplainabilityPanel';
import RecommendationsPanel from './RecommendationsPanel';
import UploadModal from './UploadModal';
import VirtualPatientModel from './VirtualPatientModel';
import WhatIfSimulator from './WhatIfSimulator';

export default function PatientPortal({ user, onLogout }) {
  const pid = user.patient_id;
  const [dashboard, setDashboard] = useState(null);
  const [timeseries, setTimeseries] = useState(null);
  const [missingData, setMissingData] = useState(false);
  const [loading, setLoading] = useState(true);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [activeTab, setActiveTab] = useState('twin');
  const [simPreview, setSimPreview] = useState(null);
  const [whatIfMealId, setWhatIfMealId] = useState(null);
  const [whatIfPreset, setWhatIfPreset] = useState(null);

  async function loadMyData() {
    setLoading(true);
    setMissingData(false);
    try {
      const dash = await api.patientDashboard(pid);
      setDashboard(dash);
      const maxD = dash.layer1_audit?.date_range?.num_days || 14;
      const startD = Math.max(1, maxD - 2);
      const ts = await api.patientTimeseries(pid, startD, maxD);
      setTimeseries(ts);
    } catch (err) {
      if (String(err.message).includes('404') || String(err.message).includes('No DIKW workspace')) {
        setMissingData(true);
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (pid) loadMyData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid]);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Patient Top Header */}
      <header className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-teal-600 to-sky-600 text-white flex items-center justify-center">
              <HeartPulse className="w-5 h-5" />
            </div>
            <div>
              <div className="text-sm font-bold text-slate-900 flex items-center gap-2">
                My Virtual Patient Digital Twin
                <span className="px-2 py-0.5 rounded-md bg-sky-50 border border-sky-200 text-sky-700 text-[10px] font-mono uppercase">
                  PATIENT · {pid}
                </span>
              </div>
              <div className="text-xs text-slate-500">{user.display_name} · Private Personal Workspace</div>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setUploadOpen(true)}
              className="px-3.5 py-1.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer"
            >
              <Upload className="w-3.5 h-3.5" /> Upload My CGM Data
            </button>
            <button
              type="button"
              onClick={onLogout}
              className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer"
            >
              <LogOut className="w-3.5 h-3.5" /> Sign Out
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-6">
        {loading ? (
          <div className="bg-white border border-slate-200 rounded-2xl p-14 text-center text-sm text-slate-500">
            Loading your personalized Virtual Patient Digital Twin...
          </div>
        ) : missingData || !dashboard ? (
          /* Brand-new patient onboarding empty state -> Upload CGM to trigger full DIKW pipeline! */
          <div className="max-w-2xl mx-auto bg-white border border-slate-200 rounded-2xl p-10 text-center space-y-4 shadow-sm">
            <div className="w-14 h-14 rounded-2xl bg-teal-50 text-teal-700 flex items-center justify-center mx-auto">
              <Upload className="w-7 h-7" />
            </div>
            <h1 className="text-2xl font-bold text-slate-900">Welcome, {user.display_name}!</h1>
            <p className="text-sm text-slate-600 leading-relaxed">
              Your personal account (<strong>{pid}</strong>) is ready. Upload your Continuous Glucose Monitor
              (.csv or .xlsx) file to automatically build your HL7 FHIR R5 record, Personal Health Knowledge Graph,
              Pellet SWRL safety shield, and interactive <strong>Virtual Patient Digital Twin</strong>.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
              <button
                type="button"
                onClick={() => setUploadOpen(true)}
                className="px-6 py-3 rounded-xl bg-teal-700 hover:bg-teal-800 text-white text-sm font-semibold inline-flex items-center gap-2 cursor-pointer"
              >
                <Upload className="w-4 h-4" /> Upload CGM File Now
              </button>
              <a
                href="/api/template/csv"
                download="cgm_upload_template.csv"
                className="px-4 py-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-sm font-semibold inline-flex items-center gap-2"
              >
                <Download className="w-4 h-4" /> Download Sample CSV
              </a>
            </div>
          </div>
        ) : (
          <div className="space-y-6">
            {/* Patient Navigation Tabs */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-2">
                {[
                  ['twin', 'My Virtual Patient & Forecast', Sparkles],
                  ['recommendations', 'My Recommendations', ClipboardCheck],
                  ['explain', 'Ask "Why?" (SPARQL Explain)', Bot],
                  ['whatif', 'Meal & Walk What-If Planner', Utensils],
                  ['trends', 'My Glucose & 24h Pattern', Activity],
                  ['care', 'Medications & Doctor Notes', Pill],
                ].map(([key, lbl, Icon]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setActiveTab(key)}
                    className={`px-4 py-2 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer ${
                      activeTab === key
                        ? 'bg-slate-900 text-white shadow-sm'
                        : 'bg-white border border-slate-200 text-slate-600 hover:border-teal-600'
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" /> {lbl}
                  </button>
                ))}
              </div>

              <div className="text-xs font-mono text-slate-500">
                Target Range: {dashboard.profile.Target_Glucose_Min}–{dashboard.profile.Target_Glucose_Max} mg/dL ·{' '}
                {dashboard.layer1_audit.total_readings.toLocaleString()} readings analyzed
              </div>
            </div>

            {/* TAB 1: VIRTUAL PATIENT MODEL + 60M FORECAST + SAFETY SHIELD */}
            {activeTab === 'twin' && (
              <div className="space-y-5">
                {/* Interactive Virtual Patient Digital Twin */}
                <VirtualPatientModel
                  virtualPatient={dashboard.virtual_patient}
                  profile={dashboard.profile}
                  activeDrugs={dashboard.layer4a_deductive.active_drugs}
                  simulationPreview={simPreview}
                />

                {/* Next 60-Min Forecast + Plain-Language Personal Safety Guidance */}
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                  <div className="lg:col-span-5 bg-white border border-slate-200 rounded-2xl p-5 space-y-3">
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="text-[10px] font-mono uppercase text-teal-700 font-semibold">
                          Digital Twin Live Prediction (±RMSE Band)
                        </div>
                        <h3 className="text-sm font-bold text-slate-900">Your Next 60-Minute Glucose Forecast</h3>
                      </div>
                      <span className="text-xs font-mono px-2 py-1 rounded-lg bg-teal-50 text-teal-800 font-bold">
                        {dashboard.layer4b_twin.live_next_60m_forecast?.[4]?.glucose} mg/dL
                      </span>
                    </div>

                    {/* Time-to-Threshold Proactive Alert */}
                    {dashboard.layer4b_twin.threshold_alert && (
                      <div
                        className={`px-3 py-2 rounded-xl border text-xs flex items-start gap-2 ${
                          dashboard.layer4b_twin.threshold_alert.severity === 'critical'
                            ? 'bg-rose-50 border-rose-200 text-rose-900'
                            : dashboard.layer4b_twin.threshold_alert.severity === 'warning'
                            ? 'bg-amber-50 border-amber-200 text-amber-900'
                            : 'bg-emerald-50 border-emerald-200 text-emerald-900'
                        }`}
                      >
                        {dashboard.layer4b_twin.threshold_alert.severity === 'critical' ? (
                          <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                        ) : dashboard.layer4b_twin.threshold_alert.severity === 'warning' ? (
                          <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                        ) : (
                          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                        )}
                        <div>
                          <div className="font-bold">{dashboard.layer4b_twin.threshold_alert.headline}</div>
                          <div className="text-[11px] opacity-85 mt-0.5">
                            {dashboard.layer4b_twin.threshold_alert.detail}
                          </div>
                        </div>
                      </div>
                    )}

                    <div className="h-52">
                      <ResponsiveContainer width="100%" height="100%">
                        <ComposedChart data={dashboard.layer4b_twin.live_next_60m_forecast || []}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                          <XAxis dataKey="minutes" tickFormatter={(m) => (m === 0 ? 'Now' : `+${m}m`)} tick={{ fontSize: 11 }} />
                          <YAxis domain={[50, 'auto']} tick={{ fontSize: 11 }} />
                          <Tooltip
                            formatter={(v, name) =>
                              Array.isArray(v)
                                ? [`${v[0]} – ${v[1]} mg/dL`, '±RMSE Confidence Band']
                                : [`${v} mg/dL`, name]
                            }
                          />
                          <ReferenceArea
                            y1={dashboard.profile.Target_Glucose_Min}
                            y2={dashboard.profile.Target_Glucose_Max}
                            fill="#10b981"
                            fillOpacity={0.09}
                          />
                          <ReferenceLine y={dashboard.profile.Target_Glucose_Max} stroke="#be123c" strokeDasharray="4 4" />
                          <ReferenceLine y={dashboard.profile.Target_Glucose_Min} stroke="#d97706" strokeDasharray="4 4" />
                          <Area
                            type="monotone"
                            dataKey="ci_range"
                            name="±RMSE Band"
                            fill="#0ea5e9"
                            fillOpacity={0.22}
                            stroke="none"
                          />
                          <Line type="monotone" dataKey="glucose" name="Forecast" stroke="#0f766e" strokeWidth={3} dot={{ r: 4 }} />
                        </ComposedChart>
                      </ResponsiveContainer>
                    </div>
                  </div>

                  <div className="lg:col-span-7 bg-white border border-slate-200 rounded-2xl p-5">
                    <div className="text-[10px] font-mono uppercase text-slate-400 font-semibold">
                      Personal Safety Shield (Powered by Pellet SWRL)
                    </div>
                    <h3 className="text-sm font-bold text-slate-900 mb-3">What Your Digital Twin Wants You to Know</h3>
                    <div className="space-y-2.5 max-h-60 overflow-y-auto pr-1">
                      {dashboard.layer4a_deductive.alerts.map((al) => (
                        <div
                          key={al.id}
                          className={`p-3.5 rounded-xl border text-xs flex items-start gap-2.5 ${
                            al.severity === 'critical'
                              ? 'bg-rose-50 border-rose-200 text-rose-950'
                              : al.severity === 'warning'
                              ? 'bg-amber-50 border-amber-200 text-amber-950'
                              : al.severity === 'safe'
                              ? 'bg-emerald-50 border-emerald-200 text-emerald-950'
                              : 'bg-sky-50 border-sky-200 text-sky-950'
                          }`}
                        >
                          {al.severity === 'critical' ? (
                            <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                          ) : al.severity === 'warning' ? (
                            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                          ) : (
                            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                          )}
                          <div>
                            <div className="font-bold text-slate-900">{al.title}</div>
                            <div className="mt-1 leading-relaxed">{al.patient_message}</div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* TAB 2: PERSONALIZED RECOMMENDATIONS */}
            {activeTab === 'recommendations' && (
              <RecommendationsPanel
                patientId={pid}
                recommendations={dashboard.recommendations}
                isDoctor={false}
                onOpenWhatIf={(preset = null) => {
                  setWhatIfPreset(preset);
                  setWhatIfMealId(preset?.mealId || null);
                  setActiveTab('whatif');
                }}
              />
            )}

            {/* TAB 3: ASK "WHY?" EXPLANATION CHATBOT + LIVE SPARQL */}
            {activeTab === 'explain' && (
              <ExplainabilityPanel
                key={pid}
                patientId={pid}
                isDoctor={false}
                onSimulateMeal={(mealId) => {
                  setWhatIfPreset(null);
                  setWhatIfMealId(mealId);
                  setActiveTab('whatif');
                }}
              />
            )}

            {/* TAB 4: MEAL & WALK WHAT-IF PLANNER (COUPLED TO VIRTUAL PATIENT!) */}
            {activeTab === 'whatif' && (
              <div className="space-y-5">
                <WhatIfSimulator
                  key={`${pid}_${whatIfMealId || 'default'}_${whatIfPreset?.key || 'base'}`}
                  patientId={pid}
                  profile={dashboard.profile}
                  layer4a={dashboard.layer4a_deductive}
                  isDoctor={false}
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

            {/* TAB 3: PERSONAL GLUCOSE & 24H AGP PATTERN */}
            {activeTab === 'trends' && (
              <div className="space-y-5">
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
                  <div className="bg-white border border-slate-200 rounded-xl p-4">
                    <div className="text-[10px] font-mono uppercase text-slate-500">Time In Your Target</div>
                    <div className="text-2xl font-bold font-mono text-emerald-700 mt-1">
                      {dashboard.layer1_audit.glucose_metrics.tir_pct}%
                    </div>
                    <div className="text-xs text-slate-500">Goal: ≥ 70%</div>
                  </div>
                  <div className="bg-white border border-slate-200 rounded-xl p-4">
                    <div className="text-[10px] font-mono uppercase text-slate-500">Average Glucose</div>
                    <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                      {dashboard.layer1_audit.glucose_metrics.mean} <span className="text-xs font-normal text-slate-400">mg/dL</span>
                    </div>
                    <div className="text-xs text-slate-500">Estimated A1c (GMI): {dashboard.layer1_audit.glucose_metrics.gmi_pct}%</div>
                  </div>
                  <div className="bg-white border border-slate-200 rounded-xl p-4">
                    <div className="text-[10px] font-mono uppercase text-slate-500">Avg Daily Steps</div>
                    <div className="text-2xl font-bold font-mono text-sky-700 mt-1">
                      {Number(dashboard.layer1_audit.activity.avg_daily_steps).toLocaleString()}
                    </div>
                    <div className="text-xs text-slate-500">{dashboard.profile.Physical_Activity_Level} Activity</div>
                  </div>
                  <div className="bg-white border border-slate-200 rounded-xl p-4">
                    <div className="text-[10px] font-mono uppercase text-slate-500">High-Carb Meals Flagged</div>
                    <div className="text-2xl font-bold font-mono text-amber-700 mt-1">
                      {dashboard.layer4a_deductive.competency_questions.CQ2_high_carb_forbidden_meals.count}
                    </div>
                    <div className="text-xs text-slate-500">Meals &gt; 75g carbs</div>
                  </div>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                  <div className="bg-white border border-slate-200 rounded-xl p-5">
                    <h3 className="text-sm font-bold text-slate-900 mb-3">Recent CGM Readings</h3>
                    <div className="h-64">
                      <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={timeseries?.points || []}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                          <XAxis dataKey="short_time" tick={{ fontSize: 10 }} minTickGap={30} />
                          <YAxis domain={[50, 'auto']} tick={{ fontSize: 11 }} />
                          <Tooltip />
                          <ReferenceArea
                            y1={dashboard.profile.Target_Glucose_Min}
                            y2={dashboard.profile.Target_Glucose_Max}
                            fill="#10b981"
                            fillOpacity={0.1}
                          />
                          <Line type="monotone" dataKey="glucose" name="Glucose (mg/dL)" stroke="#0f4c81" strokeWidth={2.2} dot={false} />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  </div>

                  <div className="bg-white border border-slate-200 rounded-xl p-5">
                    <h3 className="text-sm font-bold text-slate-900 mb-3">Your Typical 24-Hour Glucose Pattern</h3>
                    <div className="h-64">
                      <ResponsiveContainer width="100%" height="100%">
                        <ComposedChart data={dashboard.layer1_audit.agp_hourly || []}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                          <XAxis dataKey="label" tick={{ fontSize: 10 }} interval={2} />
                          <YAxis domain={[50, 'auto']} tick={{ fontSize: 11 }} />
                          <Tooltip />
                          <Legend />
                          <Area type="monotone" dataKey="p75" name="Upper Typical (75th)" fill="#0ea5e9" fillOpacity={0.18} stroke="none" />
                          <Line type="monotone" dataKey="p50" name="Typical Median" stroke="#0f766e" strokeWidth={2.5} dot={false} />
                          <Line type="monotone" dataKey="p25" name="Lower Typical (25th)" stroke="#64748b" strokeDasharray="3 3" dot={false} />
                        </ComposedChart>
                      </ResponsiveContainer>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* TAB 4: MY MEDICATIONS & DOCTOR CARE NOTES */}
            {activeTab === 'care' && (
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                <div className="lg:col-span-6 bg-white border border-slate-200 rounded-xl p-5 space-y-3">
                  <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <Pill className="w-4 h-4 text-teal-700" /> My Active Medications &amp; Safety Status
                  </div>
                  <div className="space-y-2.5">
                    {dashboard.layer4a_deductive.active_drugs.map((d) => (
                      <div
                        key={d.iri_name}
                        className={`p-3.5 rounded-xl border flex items-center justify-between ${
                          d.status === 'forbidden'
                            ? 'bg-rose-50 border-rose-200'
                            : d.status === 'caution'
                            ? 'bg-amber-50 border-amber-200'
                            : 'bg-slate-50 border-slate-200'
                        }`}
                      >
                        <div>
                          <div className="text-sm font-bold text-slate-900">{d.display}</div>
                          <div className="text-xs text-slate-500">
                            {d.category} · {d.dose_count} logged doses
                          </div>
                        </div>
                        <span
                          className={`px-2.5 py-1 rounded-full text-[11px] font-bold uppercase ${
                            d.status === 'forbidden'
                              ? 'bg-rose-600 text-white'
                              : d.status === 'caution'
                              ? 'bg-amber-500 text-white'
                              : 'bg-emerald-600 text-white'
                          }`}
                        >
                          {d.status === 'forbidden' ? 'Review Urgently' : d.status === 'caution' ? 'Doctor Monitor' : 'Cleared'}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="lg:col-span-6 bg-white border border-slate-200 rounded-xl p-5 space-y-3">
                  <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <MessageCircle className="w-4 h-4 text-sky-600" /> Messages &amp; Care Plan from Your Doctor
                  </div>
                  {dashboard.notes?.length ? (
                    <div className="space-y-2.5">
                      {dashboard.notes.map((n) => (
                        <div key={n.id} className="p-3.5 rounded-xl bg-sky-50/60 border border-sky-200 text-xs">
                          <div className="flex items-center justify-between">
                            <span className="font-bold text-slate-900">{n.title}</span>
                            <span className="text-[10px] font-mono uppercase text-sky-800">{n.category}</span>
                          </div>
                          <p className="text-slate-700 mt-1 leading-relaxed">{n.body}</p>
                          <div className="text-[10px] text-slate-500 mt-1.5">
                            {n.author} · {new Date(n.created_at).toLocaleString()}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="p-6 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-500 text-center">
                      No new care notes from your doctor yet. Your Digital Twin is actively sharing your latest telemetry with your care team.
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </main>

      <UploadModal
        isOpen={uploadOpen}
        onClose={() => setUploadOpen(false)}
        user={user}
        defaultPatientId={pid}
        onUploadComplete={() => {
          loadMyData();
        }}
      />
    </div>
  );
}
