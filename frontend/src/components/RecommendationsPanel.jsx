import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Droplets,
  Dumbbell,
  Flame,
  Footprints,
  HeartPulse,
  Moon,
  Pencil,
  Pill,
  Plus,
  RotateCcw,
  Save,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Stethoscope,
  Sun,
  Sunset,
  Trash2,
  Utensils,
  X,
} from 'lucide-react';
import { api } from '../api';

const PILLAR_TABS = [
  ['all', 'All Pillars', Sparkles],
  ['food', 'Food & Carbs', Utensils],
  ['activity', 'Physical Activity', Footprints],
  ['medication', 'Medications', Pill],
  ['sleep', 'Sleep & Stress', Moon],
  ['monitoring', 'Hydration & Labs', HeartPulse],
  ['routine', 'Daily Plan', CalendarClock],
];

const QUICK_DRUG_SUGGESTIONS = [
  'Empagliflozin 10mg (SGLT2i)',
  'Dapagliflozin 10mg (SGLT2i)',
  'Semaglutide 0.5mg weekly (GLP-1 RA)',
  'Linagliptin 5mg (Renal-Safe DPP-4i)',
  'Metformin 500mg',
  'Vildagliptin 50mg',
  'Pioglitazone 15mg',
  'Glynase (Glipizide 5mg)',
  'Insulin Glargine (Basal)',
  'Insulin Lispro (Meal Bolus)',
  'Vitamin B12 1000mcg',
];

const CUSTOM_CATEGORY_LABELS = {
  food: 'Food & Diet',
  activity: 'Physical Activity',
  medication: 'Medication',
  sleep: 'Sleep & Stress',
  monitoring: 'Monitoring & Labs',
  general: 'General Clinical Order',
};

function loadChecklistState(patientId) {
  try {
    const raw = localStorage.getItem(`dikw_rec_checks_${patientId}`);
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

function buildDraftFromRecommendations(recs) {
  const dt = recs.nutrition.daily_targets;
  const act = recs.physical_activity;
  const pmw = act.post_meal_walk;
  const rawOv = recs.customization?.raw_overrides || {};

  const sessionMap = {};
  (recs.nutrition.meal_plan_by_session || []).forEach((m) => {
    sessionMap[m.code] = {
      target_carbs_g: m.target_carbs_g,
      target_fiber_g: m.target_fiber_g,
      action_tip: m.action_tip,
      suggested_plate: m.suggested_plate,
    };
  });

  return {
    calories_kcal: dt.calories_kcal,
    carbs_g_min: dt.carbs_g_min,
    carbs_g_max: dt.carbs_g_max,
    carbs_per_meal_max_g: dt.carbs_per_meal_max_g,
    fiber_g_min: dt.fiber_g_min,
    fiber_per_meal_min_g: dt.fiber_per_meal_min_g,
    protein_g_min: dt.protein_g_min,
    protein_g_max: dt.protein_g_max,
    healthy_fat_g_max: dt.healthy_fat_g_max,
    preferred_gi: dt.preferred_gi,
    session_overrides: sessionMap,
    extra_foods_to_prioritize: [...(rawOv.extra_foods_to_prioritize || [])],
    extra_foods_to_avoid: [...(rawOv.extra_foods_to_avoid || [])],
    target_daily_steps: act.target_daily_steps,
    weekly_aerobic_minutes: act.weekly_aerobic_minutes,
    strength_sessions_per_week: act.strength_sessions_per_week,
    intensity_level: act.intensity_level,
    post_meal_walk_session: pmw.trigger_session,
    post_meal_walk_minutes: pmw.duration_minutes,
    post_meal_walk_steps: pmw.target_steps,
    extra_activity_guardrails: [...(rawOv.extra_activity_guardrails || [])],
    custom_medication_orders: [...(rawOv.custom_medication_orders || [])],
    target_sleep_range: recs.sleep_and_stress.target_sleep_range,
    extra_sleep_notes: [...(rawOv.extra_sleep_notes || [])],
    hydration_target: recs.hydration_and_monitoring.hydration.target,
    doctor_custom_items: [...(rawOv.doctor_custom_items || [])],
    extra_checklist_items: [...(rawOv.extra_checklist_items || [])],
    doctor_summary_note: rawOv.doctor_summary_note || '',
    notify_patient: true,
  };
}

export default function RecommendationsPanel({
  patientId,
  recommendations,
  isDoctor = false,
  onOpenWhatIf = null,
  onNotePublished = null,
  onDashboardUpdated = null,
}) {
  const [section, setSection] = useState('all');
  const [checksByPatient, setChecksByPatient] = useState(() => ({
    [patientId]: loadChecklistState(patientId),
  }));
  const [publishing, setPublishing] = useState(false);
  const [statusBanner, setStatusBanner] = useState(null); // { type: 'success'|'error', text }

  // Doctor interactive edit mode state
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [resetting, setResetting] = useState(false);

  // Quick-add input buffers inside edit mode
  const [newPrioFood, setNewPrioFood] = useState('');
  const [newAvoidFood, setNewAvoidFood] = useState('');
  const [newActGuard, setNewActGuard] = useState('');
  const [newSleepNote, setNewSleepNote] = useState('');
  const [newChecklistTxt, setNewChecklistTxt] = useState('');
  const [newMedOrder, setNewMedOrder] = useState({ drug: '', dose: '', timing: '', instruction: '' });
  const [newCustomItem, setNewCustomItem] = useState({
    category: 'general',
    priority: 'high',
    title: '',
    instruction: '',
  });

  if (!recommendations) {
    return (
      <div className="bg-white border border-slate-200 rounded-2xl p-10 text-center text-sm text-slate-500">
        Recommendations are not available yet for this patient.
      </div>
    );
  }

  const {
    summary,
    nutrition,
    physical_activity: activity,
    medication,
    sleep_and_stress: sleep,
    hydration_and_monitoring: monitoring,
    daily_routine: routine,
    daily_checklist: checklist,
    doctor_custom_items: customItems = [],
    customization = {},
  } = recommendations;

  const checkedMap = checksByPatient[patientId] ?? loadChecklistState(patientId);
  const completedCount = (checklist || []).filter((item) => Boolean(checkedMap[item.id])).length;
  const totalChecklist = (checklist || []).length || 1;
  const completionPct = Math.round((completedCount / totalChecklist) * 100);

  function startEditing() {
    setDraft(buildDraftFromRecommendations(recommendations));
    setEditing(true);
    setStatusBanner(null);
  }

  function cancelEditing() {
    setEditing(false);
    setDraft(null);
  }

  function updateDraft(field, value) {
    setDraft((prev) => ({ ...prev, [field]: value }));
  }

  function updateSessionDraft(code, field, value) {
    setDraft((prev) => ({
      ...prev,
      session_overrides: {
        ...prev.session_overrides,
        [code]: {
          ...prev.session_overrides[code],
          [field]: value,
        },
      },
    }));
  }

  function addCustomDoctorItem() {
    if (!newCustomItem.title.trim() || !newCustomItem.instruction.trim()) return;
    const item = {
      id: `doc_${Date.now()}`,
      category: newCustomItem.category,
      priority: newCustomItem.priority,
      title: newCustomItem.title.trim(),
      instruction: newCustomItem.instruction.trim(),
    };
    updateDraft('doctor_custom_items', [item, ...(draft.doctor_custom_items || [])]);
    setNewCustomItem({ category: 'general', priority: 'high', title: '', instruction: '' });
  }

  function addMedicationOrder() {
    if (!newMedOrder.drug.trim()) return;
    const ord = {
      id: `med_${Date.now()}`,
      drug: newMedOrder.drug.trim(),
      dose: newMedOrder.dose.trim(),
      timing: newMedOrder.timing.trim(),
      instruction: newMedOrder.instruction.trim(),
    };
    updateDraft('custom_medication_orders', [...(draft.custom_medication_orders || []), ord]);
    setNewMedOrder({ drug: '', dose: '', timing: '', instruction: '' });
  }

  async function handleSaveOverrides() {
    if (!isDoctor || !draft) return;
    setSaving(true);
    setStatusBanner(null);
    try {
      const payload = {
        ...draft,
        calories_kcal: Number(draft.calories_kcal),
        carbs_g_min: Number(draft.carbs_g_min),
        carbs_g_max: Number(draft.carbs_g_max),
        carbs_per_meal_max_g: Number(draft.carbs_per_meal_max_g),
        fiber_g_min: Number(draft.fiber_g_min),
        fiber_per_meal_min_g: Number(draft.fiber_per_meal_min_g),
        protein_g_min: Number(draft.protein_g_min),
        protein_g_max: Number(draft.protein_g_max),
        healthy_fat_g_max: Number(draft.healthy_fat_g_max),
        target_daily_steps: Number(draft.target_daily_steps),
        weekly_aerobic_minutes: Number(draft.weekly_aerobic_minutes),
        strength_sessions_per_week: Number(draft.strength_sessions_per_week),
        post_meal_walk_minutes: Number(draft.post_meal_walk_minutes),
        post_meal_walk_steps: Number(draft.post_meal_walk_steps),
        session_overrides: Object.fromEntries(
          Object.entries(draft.session_overrides || {}).map(([k, v]) => [
            k,
            {
              target_carbs_g: Number(v.target_carbs_g),
              target_fiber_g: Number(v.target_fiber_g),
              action_tip: v.action_tip,
              suggested_plate: v.suggested_plate,
            },
          ])
        ),
      };

      const res = await api.updateRecommendations(patientId, payload);
      if (onDashboardUpdated && res.dashboard) {
        onDashboardUpdated(res.dashboard);
      } else if (onNotePublished) {
        onNotePublished();
      }
      setEditing(false);
      setDraft(null);
      const warnCount = res.safety_warnings?.length || 0;
      setStatusBanner({
        type: warnCount > 0 ? 'warning' : 'success',
        text:
          warnCount > 0
            ? `Custom plan saved & synced to Patient Portal with ${warnCount} Pellet SWRL safety advisory(ies) flagged below.`
            : 'Custom physician recommendations saved, Pellet SWRL-verified, and synced directly to the Patient Portal.',
      });
    } catch (err) {
      setStatusBanner({ type: 'error', text: `Failed to save overrides: ${err.message}` });
    } finally {
      setSaving(false);
    }
  }

  async function handleResetDefaults() {
    if (!isDoctor) return;
    setResetting(true);
    setStatusBanner(null);
    try {
      const res = await api.resetRecommendations(patientId);
      if (onDashboardUpdated && res.dashboard) {
        onDashboardUpdated(res.dashboard);
      } else if (onNotePublished) {
        onNotePublished();
      }
      setEditing(false);
      setDraft(null);
      setStatusBanner({
        type: 'success',
        text: 'Recommendations reset to baseline auto-generated DIKW / Pellet SWRL defaults.',
      });
    } catch (err) {
      setStatusBanner({ type: 'error', text: `Failed to reset: ${err.message}` });
    } finally {
      setResetting(false);
    }
  }

  function toggleCheck(id) {
    const nextForPatient = { ...checkedMap, [id]: !checkedMap[id] };
    setChecksByPatient((prev) => ({ ...prev, [patientId]: nextForPatient }));
    try {
      localStorage.setItem(`dikw_rec_checks_${patientId}`, JSON.stringify(nextForPatient));
    } catch {
      // ignore storage quota errors
    }
  }

  function resetChecklist() {
    setChecksByPatient((prev) => ({ ...prev, [patientId]: {} }));
    try {
      localStorage.removeItem(`dikw_rec_checks_${patientId}`);
    } catch {
      // ignore
    }
  }

  async function handlePublishCarePlan() {
    if (!isDoctor) return;
    setPublishing(true);
    setStatusBanner(null);
    try {
      const dt = nutrition.daily_targets;
      const pmw = activity.post_meal_walk;
      const urgentMedStr = medication.urgent_actions?.length
        ? `Urgent Medication Review: ${medication.urgent_actions.map((u) => u.drug).join(', ')}. `
        : '';
      const body = [
        customization.doctor_summary_note ? `${customization.doctor_summary_note} ` : '',
        `Nutrition: Aim for ${dt.carbs_g_min}–${dt.carbs_g_max}g carbs/day (≤${dt.carbs_per_meal_max_g}g per meal), ≥${dt.fiber_g_min}g fiber/day, and ${dt.protein_g_min}–${dt.protein_g_max}g protein/day (${dt.preferred_gi}).`,
        `Activity: Target ${activity.target_daily_steps.toLocaleString()} steps/day plus a ${pmw.duration_minutes}-min walk (~${pmw.target_steps.toLocaleString()} steps) 15 min after ${pmw.trigger_session}.`,
        `${urgentMedStr}Hydration: ${monitoring.hydration.target}. Sleep goal: ${sleep.target_sleep_range}.`,
      ].join(' ');

      await api.addNote(patientId, {
        title: `Personalized DIKW Care & Lifestyle Plan (${patientId})`,
        body,
        category: medication.urgent_actions?.length ? 'alert' : 'lifestyle',
      });
      setStatusBanner({ type: 'success', text: 'Care plan summary published to Patient Portal Care Notes.' });
      if (onNotePublished) onNotePublished();
    } catch (err) {
      setStatusBanner({ type: 'error', text: `Failed to publish: ${err.message}` });
    } finally {
      setPublishing(false);
    }
  }

  const show = (key) => section === 'all' || section === key;

  const sessionStatusStyle = (st) => {
    if (st === 'high_risk') return 'bg-rose-100 text-rose-800 border-rose-200';
    if (st === 'adjust') return 'bg-amber-100 text-amber-800 border-amber-200';
    return 'bg-emerald-100 text-emerald-800 border-emerald-200';
  };

  const sessionStatusLabel = (st) => {
    if (st === 'high_risk') return 'High Spike Risk';
    if (st === 'adjust') return 'Trim & Boost Fiber';
    return 'On Target';
  };

  const routineIcon = (idx) => {
    if (idx === 0) return Sun;
    if (idx === 1) return Flame;
    if (idx === 2) return Sunset;
    return Moon;
  };

  const displayedCustomItems = editing ? draft.doctor_custom_items : customItems;
  const displayedMedOrders = editing ? draft.custom_medication_orders : medication.custom_orders || [];

  return (
    <div className="space-y-5">
      {/* HERO EXECUTIVE SUMMARY BANNER */}
      <div className="bg-gradient-to-br from-slate-950 via-slate-900 to-teal-950 text-white rounded-2xl border border-teal-500/30 p-5 shadow-lg">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5 max-w-2xl">
            <div className="text-[10px] font-mono uppercase tracking-[0.15em] text-teal-300 flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5" />
                Neuro-Symbolic DIKW Recommendation Engine · {patientId}
              </span>
              {customization.is_customized && (
                <span className="px-2 py-0.5 rounded-full bg-amber-400/20 border border-amber-300/50 text-amber-200 text-[10px] font-semibold normal-case tracking-normal inline-flex items-center gap-1">
                  <Stethoscope className="w-3 h-3" />
                  Customized by {customization.customized_by || 'Physician'}
                </span>
              )}
            </div>
            <h2 className="text-xl font-bold tracking-tight">
              {isDoctor
                ? 'Personalized Clinical, Nutrition, Activity & Medication Recommendations'
                : 'Your Personalized Daily Food, Activity & Health Plan'}
            </h2>
            <p className="text-xs text-slate-300 leading-relaxed">
              {isDoctor
                ? 'Auto-generated from CGM, FHIR R5 labs/vitals, and Pellet SWRL rules — click Customize Plan to modify targets, swap meal plates, prescribe custom orders, and sync directly to the Patient Portal.'
                : 'Personalized from your CGM readings, labs, vitals, and Pellet SWRL safety shields — updated live whenever your doctor customizes your care plan.'}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="px-3.5 py-2 rounded-xl bg-slate-900/90 border border-teal-400/30 text-right">
              <div className="text-[9px] font-mono uppercase text-slate-400">Projected TIR Upside</div>
              <div className="text-base font-bold font-mono text-emerald-300">
                {summary.current_tir_pct}% → {summary.projected_tir_pct}%
                <span className="text-[11px] text-teal-300 ml-1">(+{summary.projected_tir_gain_pct}%)</span>
              </div>
            </div>

            {isDoctor && !editing && (
              <button
                type="button"
                onClick={startEditing}
                className="px-3.5 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-bold inline-flex items-center gap-1.5 transition cursor-pointer shadow-sm"
              >
                <Pencil className="w-3.5 h-3.5" /> Customize Plan
              </button>
            )}

            {onOpenWhatIf && !editing && (
              <button
                type="button"
                onClick={() =>
                  onOpenWhatIf({
                    key: `rec_full_${Date.now()}`,
                    label: `Recommended Plan (≤${nutrition.daily_targets.carbs_per_meal_max_g}g carbs + ${activity.post_meal_walk.target_steps.toLocaleString()} steps)`,
                    carbs: nutrition.daily_targets.carbs_per_meal_max_g,
                    fiber: nutrition.daily_targets.fiber_per_meal_min_g,
                    gi: 'Low_GI',
                    walkSteps: activity.post_meal_walk.target_steps,
                    sessionLabel: activity.post_meal_walk.trigger_session,
                  })
                }
                className="px-3.5 py-2.5 rounded-xl bg-teal-600 hover:bg-teal-500 text-white text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer"
              >
                Load Plan into What-If <ArrowRight className="w-3.5 h-3.5" />
              </button>
            )}

            {isDoctor && !editing && (
              <button
                type="button"
                disabled={publishing}
                onClick={handlePublishCarePlan}
                className="px-3.5 py-2.5 rounded-xl bg-white/10 hover:bg-white/20 border border-white/20 text-white text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer disabled:opacity-60"
              >
                <Send className="w-3.5 h-3.5" />
                {publishing ? 'Publishing...' : 'Send Care Note'}
              </button>
            )}
          </div>
        </div>

        {/* Status Notification Banner */}
        {statusBanner && (
          <div
            className={`mt-3 px-3.5 py-2.5 rounded-xl border text-xs flex items-center gap-2 ${
              statusBanner.type === 'error'
                ? 'bg-rose-500/20 border-rose-400/50 text-rose-100'
                : statusBanner.type === 'warning'
                ? 'bg-amber-500/20 border-amber-400/50 text-amber-100'
                : 'bg-emerald-500/20 border-emerald-400/40 text-emerald-100'
            }`}
          >
            {statusBanner.type === 'error' || statusBanner.type === 'warning' ? (
              <AlertTriangle className="w-4 h-4 shrink-0" />
            ) : (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            )}
            <span>{statusBanner.text}</span>
          </div>
        )}

        {/* Active PHKG Safety Shields */}
        {summary.active_safety_shields?.length > 0 && (
          <div className="mt-4 pt-3 border-t border-white/10 flex flex-wrap items-center gap-1.5">
            <span className="text-[10px] font-mono uppercase text-slate-400 mr-1 inline-flex items-center gap-1">
              <ShieldCheck className="w-3.5 h-3.5 text-teal-400" /> Active Safety Shields:
            </span>
            {summary.active_safety_shields.map((sh) => (
              <span
                key={sh}
                className="px-2 py-0.5 rounded-md bg-teal-500/15 border border-teal-400/30 text-teal-200 text-[10px] font-mono"
              >
                {sh}
              </span>
            ))}
          </div>
        )}

        {/* Top Priorities Strip */}
        {summary.top_priorities?.length > 0 && (
          <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
            {summary.top_priorities.map((p, idx) => (
              <div
                key={idx}
                className={`p-3 rounded-xl border text-xs ${
                  p.urgency === 'critical'
                    ? 'bg-rose-500/15 border-rose-400/40 text-rose-100'
                    : p.urgency === 'high'
                    ? 'bg-amber-500/15 border-amber-400/35 text-amber-100'
                    : 'bg-white/5 border-white/15 text-slate-100'
                }`}
              >
                <div className="text-[9px] font-mono uppercase tracking-wider opacity-80 flex items-center justify-between">
                  <span>{p.pillar}</span>
                  <span>{p.urgency}</span>
                </div>
                <div className="font-semibold mt-1 leading-snug">{p.headline}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* LIVE PELLET SWRL SAFETY ADVISORIES ON CUSTOM OVERRIDES */}
      {customization.safety_warnings?.length > 0 && (
        <div className="p-4 rounded-2xl bg-rose-50 border border-rose-300 space-y-2">
          <div className="text-xs font-bold text-rose-900 flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-rose-600" />
            Pellet SWRL Safety Guardrail Advisory on Physician Overrides ({customization.safety_warnings.length})
          </div>
          {customization.safety_warnings.map((w, i) => (
            <div key={i} className="text-xs text-rose-900 flex items-start gap-2">
              <span className="px-1.5 py-0.5 rounded bg-rose-600 text-white text-[10px] font-mono uppercase shrink-0">
                {w.rule}
              </span>
              <span>{w.message}</span>
            </div>
          ))}
        </div>
      )}

      {/* DOCTOR EDIT MODE STICKY CONTROL BAR */}
      {isDoctor && editing && draft && (
        <div className="sticky top-16 z-20 p-4 rounded-2xl bg-amber-50 border-2 border-amber-400 shadow-lg space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-lg bg-amber-500 text-slate-950 flex items-center justify-center">
                <Pencil className="w-4 h-4" />
              </div>
              <div>
                <div className="text-xs font-bold text-slate-900">
                  Doctor Customization Mode Active — Edit any target, meal, walk, medication, or custom order below
                </div>
                <div className="text-[11px] text-amber-900">
                  All changes are automatically checked against Pellet SWRL contraindications &amp; allergies when saved and sync immediately to {patientId}&apos;s Patient Portal.
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleSaveOverrides}
                disabled={saving}
                className="px-4 py-2 rounded-xl bg-teal-700 hover:bg-teal-800 text-white text-xs font-bold inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-60"
              >
                <Save className="w-3.5 h-3.5" />
                {saving ? 'Saving & Verifying SWRL...' : 'Save Custom Plan'}
              </button>
              {customization.is_customized && (
                <button
                  type="button"
                  onClick={handleResetDefaults}
                  disabled={resetting}
                  className="px-3 py-2 rounded-xl bg-white border border-rose-300 hover:bg-rose-50 text-rose-700 text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  {resetting ? 'Resetting...' : 'Reset to DIKW Defaults'}
                </button>
              )}
              <button
                type="button"
                onClick={cancelEditing}
                className="px-3 py-2 rounded-xl bg-white border border-slate-300 hover:bg-slate-100 text-slate-700 text-xs font-semibold inline-flex items-center gap-1 cursor-pointer"
              >
                <X className="w-3.5 h-3.5" /> Cancel
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-center pt-2 border-t border-amber-200/80">
            <div className="md:col-span-8">
              <input
                type="text"
                value={draft.doctor_summary_note}
                onChange={(e) => updateDraft('doctor_summary_note', e.target.value)}
                placeholder="Top physician priority headline for patient (e.g., Focus on low-GI dinners and 20-min post-lunch walks this week)..."
                className="w-full px-3 py-2 rounded-lg bg-white border border-amber-300 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-teal-600"
              />
            </div>
            <label className="md:col-span-4 flex items-center gap-2 text-xs font-medium text-slate-800 cursor-pointer">
              <input
                type="checkbox"
                checked={draft.notify_patient}
                onChange={(e) => updateDraft('notify_patient', e.target.checked)}
                className="accent-teal-700 cursor-pointer"
              />
              Also publish update notification to Patient Care Notes
            </label>
          </div>
        </div>
      )}

      {/* PILLAR NAVIGATION FILTER */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-white border border-slate-200 rounded-xl p-2.5">
        <div className="flex flex-wrap gap-1.5">
          {PILLAR_TABS.map(([key, lbl, Icon]) => (
            <button
              key={key}
              type="button"
              onClick={() => setSection(key)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer ${
                section === key
                  ? 'bg-slate-900 text-white shadow-xs'
                  : 'bg-slate-50 text-slate-600 hover:bg-slate-100 border border-slate-200'
              }`}
            >
              <Icon className="w-3.5 h-3.5" /> {lbl}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-3 px-2">
          {isDoctor && customization.is_customized && !editing && (
            <button
              type="button"
              onClick={handleResetDefaults}
              disabled={resetting}
              className="text-[11px] font-mono text-rose-600 hover:underline inline-flex items-center gap-1 cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" /> Reset Defaults
            </button>
          )}
          <div className="text-[11px] font-mono text-slate-500">
            Today&apos;s Checklist: <strong className="text-teal-700">{completedCount}/{totalChecklist}</strong> ({completionPct}%)
          </div>
        </div>
      </div>

      {/* =================================================================== */}
      {/* PHYSICIAN CUSTOM RECOMMENDATIONS & SPECIAL ORDERS                   */}
      {/* =================================================================== */}
      {(editing || displayedCustomItems.length > 0) && (
        <section className="bg-gradient-to-br from-teal-50/70 via-white to-sky-50/50 border border-teal-200 rounded-2xl p-5 space-y-4 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-teal-100 pb-3">
            <div className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-teal-700 text-white flex items-center justify-center">
                <Stethoscope className="w-5 h-5" />
              </div>
              <div>
                <div className="text-[10px] font-mono uppercase text-teal-800 font-semibold">
                  Attending Physician Orders · Custom Recommendations
                </div>
                <h3 className="text-base font-bold text-slate-900">
                  Doctor&apos;s Custom Recommendations ({displayedCustomItems.length})
                </h3>
              </div>
            </div>
            {isDoctor && !editing && (
              <button
                type="button"
                onClick={startEditing}
                className="px-3 py-1.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold inline-flex items-center gap-1 cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" /> Add / Edit Orders
              </button>
            )}
          </div>

          {editing && draft && (
            <div className="p-4 rounded-xl bg-white border border-teal-200 space-y-3">
              <div className="text-xs font-bold text-slate-800">Add a New Custom Recommendation (Food, Activity, Meds, Labs, or General)</div>
              <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5 text-xs">
                <select
                  value={newCustomItem.category}
                  onChange={(e) => setNewCustomItem((p) => ({ ...p, category: e.target.value }))}
                  className="sm:col-span-3 px-2.5 py-2 rounded-lg border border-slate-300 bg-white"
                >
                  {Object.entries(CUSTOM_CATEGORY_LABELS).map(([k, lbl]) => (
                    <option key={k} value={k}>{lbl}</option>
                  ))}
                </select>
                <select
                  value={newCustomItem.priority}
                  onChange={(e) => setNewCustomItem((p) => ({ ...p, priority: e.target.value }))}
                  className="sm:col-span-2 px-2.5 py-2 rounded-lg border border-slate-300 bg-white"
                >
                  <option value="high">High Priority</option>
                  <option value="routine">Routine</option>
                </select>
                <input
                  type="text"
                  value={newCustomItem.title}
                  onChange={(e) => setNewCustomItem((p) => ({ ...p, title: e.target.value }))}
                  placeholder="Recommendation title (e.g., Switch evening snack to roasted makhana)..."
                  className="sm:col-span-7 px-3 py-2 rounded-lg border border-slate-300"
                />
                <input
                  type="text"
                  value={newCustomItem.instruction}
                  onChange={(e) => setNewCustomItem((p) => ({ ...p, instruction: e.target.value }))}
                  placeholder="Detailed clinical instruction for the patient..."
                  className="sm:col-span-10 px-3 py-2 rounded-lg border border-slate-300"
                />
                <button
                  type="button"
                  onClick={addCustomDoctorItem}
                  className="sm:col-span-2 px-3 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white font-semibold inline-flex items-center justify-center gap-1 cursor-pointer"
                >
                  <Plus className="w-3.5 h-3.5" /> Add
                </button>
              </div>
            </div>
          )}

          {displayedCustomItems.length > 0 ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {displayedCustomItems.map((it) => (
                <div
                  key={it.id}
                  className={`p-3.5 rounded-xl border text-xs flex items-start justify-between gap-3 ${
                    it.priority === 'high'
                      ? 'bg-amber-50/80 border-amber-300'
                      : 'bg-white border-slate-200'
                  }`}
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="px-2 py-0.5 rounded bg-teal-100 text-teal-800 text-[10px] font-mono uppercase font-semibold">
                        {CUSTOM_CATEGORY_LABELS[it.category] || it.category}
                      </span>
                      {it.priority === 'high' && (
                        <span className="px-2 py-0.5 rounded bg-amber-500 text-white text-[10px] font-mono uppercase font-bold">
                          High Priority
                        </span>
                      )}
                    </div>
                    <div className="font-bold text-slate-900 text-sm">{it.title}</div>
                    <div className="text-slate-700 leading-relaxed">{it.instruction}</div>
                  </div>
                  {editing && (
                    <button
                      type="button"
                      onClick={() =>
                        updateDraft(
                          'doctor_custom_items',
                          draft.doctor_custom_items.filter((x) => x.id !== it.id)
                        )
                      }
                      className="p-1.5 rounded-lg text-rose-500 hover:bg-rose-50 cursor-pointer shrink-0"
                      title="Remove recommendation"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-slate-500 italic">
              No custom physician orders added yet. Use the form above to add any custom diet, activity, medication, or follow-up recommendation.
            </div>
          )}
        </section>
      )}

      {/* =================================================================== */}
      {/* PILLAR 1: FOOD & NUTRITION BLUEPRINT                                */}
      {/* =================================================================== */}
      {show('food') && (
        <section className="bg-white border border-slate-200 rounded-2xl p-5 space-y-5 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-teal-50 text-teal-700 flex items-center justify-center">
                <Utensils className="w-5 h-5" />
              </div>
              <div>
                <div className="text-[10px] font-mono uppercase text-teal-700 font-semibold">
                  Pillar 01 · Personalized Nutrition &amp; Macronutrients
                </div>
                <h3 className="text-base font-bold text-slate-900">
                  Food Recommendations, Carb Ceilings &amp; Allergy-Safe Meal Plan
                </h3>
              </div>
            </div>
            {editing && draft ? (
              <select
                value={draft.preferred_gi}
                onChange={(e) => updateDraft('preferred_gi', e.target.value)}
                className="px-3 py-1.5 rounded-lg border border-teal-400 bg-teal-50 text-teal-900 text-xs font-mono font-semibold"
              >
                <option value="Strictly Low GI (<55)">Strictly Low GI (&lt;55)</option>
                <option value="Low-to-Moderate GI (<60)">Low-to-Moderate GI (&lt;60)</option>
                <option value="Balanced Whole-Food GI (<65)">Balanced Whole-Food GI (&lt;65)</option>
              </select>
            ) : (
              <span className="px-2.5 py-1 rounded-full bg-teal-50 border border-teal-200 text-teal-800 text-[11px] font-mono font-semibold">
                {nutrition.daily_targets.preferred_gi}
              </span>
            )}
          </div>

          {/* 4 Personalized Daily Macro Target Cards (Editable in Doctor Edit Mode!) */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
            <div className="p-4 rounded-xl bg-teal-50/60 border border-teal-200">
              <div className="text-[10px] font-mono uppercase text-teal-800 font-semibold">Carbohydrate Budget</div>
              {editing && draft ? (
                <div className="mt-2 space-y-2 text-xs">
                  <div className="grid grid-cols-2 gap-1.5">
                    <label>
                      <span className="text-[10px] text-slate-500 block">Min g/day</span>
                      <input
                        type="number"
                        value={draft.carbs_g_min}
                        onChange={(e) => updateDraft('carbs_g_min', e.target.value)}
                        className="w-full px-2 py-1 rounded border border-teal-300 bg-white font-mono"
                      />
                    </label>
                    <label>
                      <span className="text-[10px] text-slate-500 block">Max g/day</span>
                      <input
                        type="number"
                        value={draft.carbs_g_max}
                        onChange={(e) => updateDraft('carbs_g_max', e.target.value)}
                        className="w-full px-2 py-1 rounded border border-teal-300 bg-white font-mono"
                      />
                    </label>
                  </div>
                  <label className="block">
                    <span className="text-[10px] text-slate-500 block">Per-Meal Cap (g) [SWRL ≤75g]</span>
                    <input
                      type="number"
                      value={draft.carbs_per_meal_max_g}
                      onChange={(e) => updateDraft('carbs_per_meal_max_g', e.target.value)}
                      className={`w-full px-2 py-1 rounded border bg-white font-mono font-bold ${
                        Number(draft.carbs_per_meal_max_g) > 75 ? 'border-rose-500 text-rose-700' : 'border-teal-300'
                      }`}
                    />
                  </label>
                  {Number(draft.carbs_per_meal_max_g) > 75 && (
                    <div className="text-[10px] text-rose-700 font-semibold">
                      Exceeds SWRL Rule 3A (75g ceiling)!
                    </div>
                  )}
                </div>
              ) : (
                <>
                  <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                    {nutrition.daily_targets.carbs_g_min}–{nutrition.daily_targets.carbs_g_max}
                    <span className="text-xs font-normal text-slate-500 ml-1">g/day</span>
                  </div>
                  <div className="text-xs font-semibold text-teal-800 mt-1">
                    Cap: ≤ {nutrition.daily_targets.carbs_per_meal_max_g}g per meal
                  </div>
                  <p className="text-[11px] text-slate-600 mt-1 leading-relaxed">
                    {nutrition.daily_targets.carb_cap_reason}
                  </p>
                </>
              )}
            </div>

            <div className="p-4 rounded-xl bg-emerald-50/60 border border-emerald-200">
              <div className="text-[10px] font-mono uppercase text-emerald-800 font-semibold">Dietary Fiber Target</div>
              {editing && draft ? (
                <div className="mt-2 space-y-2 text-xs">
                  <label className="block">
                    <span className="text-[10px] text-slate-500 block">Daily Min (g/day)</span>
                    <input
                      type="number"
                      value={draft.fiber_g_min}
                      onChange={(e) => updateDraft('fiber_g_min', e.target.value)}
                      className="w-full px-2 py-1 rounded border border-emerald-300 bg-white font-mono"
                    />
                  </label>
                  <label className="block">
                    <span className="text-[10px] text-slate-500 block">Per-Meal Min (g) [SWRL ≥8g]</span>
                    <input
                      type="number"
                      value={draft.fiber_per_meal_min_g}
                      onChange={(e) => updateDraft('fiber_per_meal_min_g', e.target.value)}
                      className="w-full px-2 py-1 rounded border border-emerald-300 bg-white font-mono"
                    />
                  </label>
                </div>
              ) : (
                <>
                  <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                    ≥ {nutrition.daily_targets.fiber_g_min}
                    <span className="text-xs font-normal text-slate-500 ml-1">g/day</span>
                  </div>
                  <div className="text-xs font-semibold text-emerald-800 mt-1">
                    Min ≥ {nutrition.daily_targets.fiber_per_meal_min_g}g at main meals
                  </div>
                  <p className="text-[11px] text-slate-600 mt-1 leading-relaxed">
                    Satisfies SWRL Rule 3B (prevents rapid low-fiber glucose absorption spikes).
                  </p>
                </>
              )}
            </div>

            <div className="p-4 rounded-xl bg-sky-50/60 border border-sky-200">
              <div className="text-[10px] font-mono uppercase text-sky-800 font-semibold">Lean Protein Goal</div>
              {editing && draft ? (
                <div className="mt-2 grid grid-cols-2 gap-1.5 text-xs">
                  <label>
                    <span className="text-[10px] text-slate-500 block">Min g/day</span>
                    <input
                      type="number"
                      value={draft.protein_g_min}
                      onChange={(e) => updateDraft('protein_g_min', e.target.value)}
                      className="w-full px-2 py-1 rounded border border-sky-300 bg-white font-mono"
                    />
                  </label>
                  <label>
                    <span className="text-[10px] text-slate-500 block">Max g/day</span>
                    <input
                      type="number"
                      value={draft.protein_g_max}
                      onChange={(e) => updateDraft('protein_g_max', e.target.value)}
                      className="w-full px-2 py-1 rounded border border-sky-300 bg-white font-mono"
                    />
                  </label>
                </div>
              ) : (
                <>
                  <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                    {nutrition.daily_targets.protein_g_min}–{nutrition.daily_targets.protein_g_max}
                    <span className="text-xs font-normal text-slate-500 ml-1">g/day</span>
                  </div>
                  <p className="text-[11px] text-slate-600 mt-2 leading-relaxed">
                    {nutrition.daily_targets.protein_note}
                  </p>
                </>
              )}
            </div>

            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="text-[10px] font-mono uppercase text-slate-600 font-semibold">Calories &amp; Healthy Fats</div>
              {editing && draft ? (
                <div className="mt-2 space-y-2 text-xs">
                  <label className="block">
                    <span className="text-[10px] text-slate-500 block">Calories (kcal/day)</span>
                    <input
                      type="number"
                      step="50"
                      value={draft.calories_kcal}
                      onChange={(e) => updateDraft('calories_kcal', e.target.value)}
                      className="w-full px-2 py-1 rounded border border-slate-300 bg-white font-mono"
                    />
                  </label>
                  <label className="block">
                    <span className="text-[10px] text-slate-500 block">Healthy Fat Max (g/day)</span>
                    <input
                      type="number"
                      value={draft.healthy_fat_g_max}
                      onChange={(e) => updateDraft('healthy_fat_g_max', e.target.value)}
                      className="w-full px-2 py-1 rounded border border-slate-300 bg-white font-mono"
                    />
                  </label>
                </div>
              ) : (
                <>
                  <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                    ~{nutrition.daily_targets.calories_kcal.toLocaleString()}
                    <span className="text-xs font-normal text-slate-500 ml-1">kcal</span>
                  </div>
                  <div className="text-xs font-semibold text-slate-700 mt-1">
                    Healthy Fats: ≤ {nutrition.daily_targets.healthy_fat_g_max}g/day
                  </div>
                  <p className="text-[11px] text-slate-600 mt-1 leading-relaxed">
                    Prioritize olive oil, omega-3 fish &amp; seeds; minimize saturated/trans fats.
                  </p>
                </>
              )}
            </div>
          </div>

          {/* Meal-by-Meal Audit & Recommended Plates (Editable!) */}
          <div>
            <h4 className="text-xs font-mono uppercase tracking-wider text-slate-500 font-semibold mb-2.5">
              Meal-by-Meal Carb &amp; Fiber Audit (Actual Logged Avg vs. Target)
            </h4>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {nutrition.meal_plan_by_session.map((m) => {
                const sDraft = editing ? draft.session_overrides?.[m.code] : null;
                return (
                  <div key={m.code} className="p-4 rounded-xl border border-slate-200 bg-slate-50/60 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="font-bold text-sm text-slate-900 flex items-center gap-2">
                        {m.session}
                        {m.doctor_customized && (
                          <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[9px] font-mono uppercase">
                            Doctor Edited
                          </span>
                        )}
                      </div>
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${sessionStatusStyle(m.status)}`}>
                        {sessionStatusLabel(m.status)}
                      </span>
                    </div>

                    {editing && sDraft ? (
                      <div className="space-y-2 text-xs">
                        <div className="grid grid-cols-2 gap-2">
                          <label>
                            <span className="text-[10px] font-mono text-slate-500 block">
                              Target Carbs (g) · Avg {m.actual_avg_carbs_g}g
                            </span>
                            <input
                              type="number"
                              value={sDraft.target_carbs_g}
                              onChange={(e) => updateSessionDraft(m.code, 'target_carbs_g', e.target.value)}
                              className="w-full px-2.5 py-1.5 rounded-lg border border-teal-300 bg-white font-mono"
                            />
                          </label>
                          <label>
                            <span className="text-[10px] font-mono text-slate-500 block">
                              Target Fiber (g) · Avg {m.actual_avg_fiber_g}g
                            </span>
                            <input
                              type="number"
                              value={sDraft.target_fiber_g}
                              onChange={(e) => updateSessionDraft(m.code, 'target_fiber_g', e.target.value)}
                              className="w-full px-2.5 py-1.5 rounded-lg border border-teal-300 bg-white font-mono"
                            />
                          </label>
                        </div>
                        <label className="block">
                          <span className="text-[10px] font-mono text-slate-500 block">Doctor Action Tip</span>
                          <input
                            type="text"
                            value={sDraft.action_tip}
                            onChange={(e) => updateSessionDraft(m.code, 'action_tip', e.target.value)}
                            className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                          />
                        </label>
                        <label className="block">
                          <span className="text-[10px] font-mono text-teal-700 block">Recommended Plate (Allergy-Checked on Save)</span>
                          <textarea
                            rows={2}
                            value={sDraft.suggested_plate}
                            onChange={(e) => updateSessionDraft(m.code, 'suggested_plate', e.target.value)}
                            className="w-full px-2.5 py-1.5 rounded-lg border border-teal-300 bg-white"
                          />
                        </label>
                      </div>
                    ) : (
                      <>
                        <div className="grid grid-cols-2 gap-2 text-xs font-mono bg-white p-2.5 rounded-lg border border-slate-200">
                          <div>
                            <span className="text-slate-400 block text-[10px]">CARBS (AVG → TARGET)</span>
                            <strong className={m.actual_avg_carbs_g > m.target_carbs_g ? 'text-rose-700' : 'text-emerald-700'}>
                              {m.actual_avg_carbs_g}g
                            </strong>{' '}
                            → ≤{m.target_carbs_g}g
                          </div>
                          <div>
                            <span className="text-slate-400 block text-[10px]">FIBER (AVG → TARGET)</span>
                            <strong className={m.actual_avg_fiber_g < m.target_fiber_g ? 'text-amber-700' : 'text-emerald-700'}>
                              {m.actual_avg_fiber_g}g
                            </strong>{' '}
                            → ≥{m.target_fiber_g}g
                          </div>
                        </div>
                        <div className="text-xs text-slate-700">{m.action_tip}</div>
                        <div className="text-[11px] bg-teal-50/70 border border-teal-200/70 rounded-lg p-2.5 text-teal-950">
                          <strong className="font-mono text-[10px] uppercase text-teal-800 block mb-0.5">
                            Suggested Allergy-Safe Plate:
                          </strong>
                          {m.suggested_plate}
                        </div>
                        {onOpenWhatIf && (
                          <button
                            type="button"
                            onClick={() =>
                              onOpenWhatIf({
                                key: `rec_meal_${m.code}_${Date.now()}`,
                                label: `${m.session} Target (≤${m.target_carbs_g}g carbs, ≥${m.target_fiber_g}g fiber)`,
                                carbs: m.target_carbs_g,
                                fiber: m.target_fiber_g,
                                gi: 'Low_GI',
                                walkSteps: activity.post_meal_walk.target_steps,
                                sessionCode: m.code,
                                sessionLabel: m.session,
                              })
                            }
                            className="w-full py-1.5 px-2.5 rounded-lg bg-white hover:bg-teal-50 border border-teal-300 text-teal-800 text-[11px] font-semibold inline-flex items-center justify-center gap-1 transition cursor-pointer"
                          >
                            Load {m.session} Target into What-If <ArrowRight className="w-3 h-3" />
                          </button>
                        )}
                      </>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Smart Swaps + Prioritize vs Avoid */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-5 p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2.5">
              <div className="text-xs font-bold text-slate-900">High-Impact Smart Food Swaps</div>
              {nutrition.smart_swaps.map((sw, i) => (
                <div key={i} className="p-2.5 rounded-lg bg-white border border-slate-200 text-xs space-y-1">
                  <div className="text-rose-700 line-through decoration-rose-300">{sw.replace}</div>
                  <div className="text-emerald-800 font-semibold flex items-start gap-1.5">
                    <ArrowRight className="w-3.5 h-3.5 shrink-0 mt-0.5 text-emerald-600" />
                    <span>{sw.with_item}</span>
                  </div>
                  <div className="text-[11px] text-slate-500">{sw.benefit}</div>
                </div>
              ))}
            </div>

            <div className="lg:col-span-7 grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div className="p-4 rounded-xl bg-emerald-50/50 border border-emerald-200 space-y-2">
                <div className="text-xs font-bold text-emerald-950 flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600" /> Foods to Prioritize (PHKG Verified)
                </div>
                {editing && draft && (
                  <div className="space-y-1.5">
                    <div className="flex gap-1.5">
                      <input
                        type="text"
                        value={newPrioFood}
                        onChange={(e) => setNewPrioFood(e.target.value)}
                        placeholder="Add food to recommend..."
                        className="flex-1 px-2.5 py-1 rounded-lg border border-emerald-300 bg-white text-xs"
                      />
                      <button
                        type="button"
                        onClick={() => {
                          if (!newPrioFood.trim()) return;
                          updateDraft('extra_foods_to_prioritize', [newPrioFood.trim(), ...draft.extra_foods_to_prioritize]);
                          setNewPrioFood('');
                        }}
                        className="px-2.5 py-1 rounded-lg bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
                      >
                        <Plus className="w-3.5 h-3.5" />
                      </button>
                    </div>
                    {draft.extra_foods_to_prioritize.map((ef, idx) => (
                      <div key={idx} className="px-2 py-1 rounded bg-emerald-100 text-emerald-900 text-[11px] flex items-center justify-between gap-1">
                        <span className="font-semibold">+ {ef}</span>
                        <button
                          type="button"
                          onClick={() =>
                            updateDraft(
                              'extra_foods_to_prioritize',
                              draft.extra_foods_to_prioritize.filter((_, j) => j !== idx)
                            )
                          }
                          className="text-rose-600 cursor-pointer"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                <ul className="space-y-2">
                  {nutrition.foods_to_prioritize.map((f, i) => (
                    <li key={i} className="text-xs text-slate-800">
                      <div className="font-semibold">
                        {f.name}
                        {f.doctor_added && (
                          <span className="ml-1.5 px-1.5 py-0.5 rounded bg-emerald-200 text-emerald-900 text-[9px] font-mono">
                            DOCTOR
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-600">{f.reason}</div>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="p-4 rounded-xl bg-rose-50/50 border border-rose-200 space-y-2">
                <div className="text-xs font-bold text-rose-950 flex items-center gap-1.5">
                  <ShieldAlert className="w-4 h-4 text-rose-600" /> Foods to Limit / Avoid
                </div>
                {editing && draft && (
                  <div className="space-y-1.5">
                    <div className="flex gap-1.5">
                      <input
                        type="text"
                        value={newAvoidFood}
                        onChange={(e) => setNewAvoidFood(e.target.value)}
                        placeholder="Add food to restrict..."
                        className="flex-1 px-2.5 py-1 rounded-lg border border-rose-300 bg-white text-xs"
                      />
                      <button
                        type="button"
                        onClick={() => {
                          if (!newAvoidFood.trim()) return;
                          updateDraft('extra_foods_to_avoid', [newAvoidFood.trim(), ...draft.extra_foods_to_avoid]);
                          setNewAvoidFood('');
                        }}
                        className="px-2.5 py-1 rounded-lg bg-rose-700 text-white text-xs font-semibold cursor-pointer"
                      >
                        <Plus className="w-3.5 h-3.5" />
                      </button>
                    </div>
                    {draft.extra_foods_to_avoid.map((ef, idx) => (
                      <div key={idx} className="px-2 py-1 rounded bg-rose-100 text-rose-900 text-[11px] flex items-center justify-between gap-1">
                        <span className="font-semibold">− {ef}</span>
                        <button
                          type="button"
                          onClick={() =>
                            updateDraft(
                              'extra_foods_to_avoid',
                              draft.extra_foods_to_avoid.filter((_, j) => j !== idx)
                            )
                          }
                          className="text-rose-700 cursor-pointer"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                <ul className="space-y-2">
                  {nutrition.foods_to_avoid.map((f, i) => (
                    <li key={i} className="text-xs text-slate-800">
                      <div className="font-semibold text-rose-950">
                        {f.name}
                        {f.doctor_added && (
                          <span className="ml-1.5 px-1.5 py-0.5 rounded bg-rose-200 text-rose-900 text-[9px] font-mono">
                            DOCTOR
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-rose-800/80">{f.reason}</div>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* =================================================================== */}
      {/* PILLAR 2: PHYSICAL ACTIVITY & EXERCISE PRESCRIPTION                 */}
      {/* =================================================================== */}
      {show('activity') && (
        <section className="bg-white border border-slate-200 rounded-2xl p-5 space-y-4 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-sky-50 text-sky-700 flex items-center justify-center">
                <Footprints className="w-5 h-5" />
              </div>
              <div>
                <div className="text-[10px] font-mono uppercase text-sky-700 font-semibold">
                  Pillar 02 · Exercise Medicine &amp; GLUT4 Activation
                </div>
                <h3 className="text-base font-bold text-slate-900">
                  Physical Activity Targets &amp; Post-Meal Walking Prescription
                </h3>
              </div>
            </div>
            {editing && draft ? (
              <input
                type="text"
                value={draft.intensity_level}
                onChange={(e) => updateDraft('intensity_level', e.target.value)}
                className="px-3 py-1.5 rounded-lg border border-sky-400 bg-sky-50 text-sky-900 text-xs font-mono w-72"
              />
            ) : (
              <span className="px-2.5 py-1 rounded-full bg-sky-50 border border-sky-200 text-sky-800 text-[11px] font-mono font-semibold">
                {activity.intensity_level}
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
            <div className="p-4 rounded-xl bg-sky-50/60 border border-sky-200">
              <div className="text-[10px] font-mono uppercase text-sky-800 font-semibold">Daily Step Goal</div>
              {editing && draft ? (
                <input
                  type="number"
                  step="500"
                  value={draft.target_daily_steps}
                  onChange={(e) => updateDraft('target_daily_steps', e.target.value)}
                  className="mt-2 w-full px-2.5 py-1.5 rounded-lg border border-sky-300 bg-white font-mono text-base font-bold"
                />
              ) : (
                <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                  {activity.target_daily_steps.toLocaleString()}
                  <span className="text-xs font-normal text-slate-500 ml-1">steps/day</span>
                </div>
              )}
              <div className="text-xs text-sky-800 mt-1">
                Current avg: {activity.current_daily_steps.toLocaleString()} ({activity.step_delta > 0 ? `+${activity.step_delta.toLocaleString()} ramp-up` : 'Target met!'})
              </div>
            </div>

            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="text-[10px] font-mono uppercase text-slate-600 font-semibold">Weekly Aerobic Volume</div>
              {editing && draft ? (
                <input
                  type="number"
                  step="10"
                  value={draft.weekly_aerobic_minutes}
                  onChange={(e) => updateDraft('weekly_aerobic_minutes', e.target.value)}
                  className="mt-2 w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-mono text-base font-bold"
                />
              ) : (
                <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                  {activity.weekly_aerobic_minutes}
                  <span className="text-xs font-normal text-slate-500 ml-1">min/week</span>
                </div>
              )}
              <div className="text-xs text-slate-600 mt-1">Spread across ≥5 days (no &gt;2 consecutive rest days)</div>
            </div>

            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <div className="text-[10px] font-mono uppercase text-slate-600 font-semibold flex items-center gap-1">
                <Dumbbell className="w-3.5 h-3.5 text-indigo-600" /> Resistance / Strength
              </div>
              {editing && draft ? (
                <input
                  type="number"
                  min="0"
                  max="7"
                  value={draft.strength_sessions_per_week}
                  onChange={(e) => updateDraft('strength_sessions_per_week', e.target.value)}
                  className="mt-2 w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-mono text-base font-bold"
                />
              ) : (
                <div className="text-2xl font-bold font-mono text-slate-900 mt-1">
                  {activity.strength_sessions_per_week}×
                  <span className="text-xs font-normal text-slate-500 ml-1">per week</span>
                </div>
              )}
              <div className="text-xs text-slate-600 mt-1">Builds lean muscle glucose sink (24–48h insulin sensitivity boost)</div>
            </div>
          </div>

          {/* Highlighted Post-Meal Walking Protocol (Editable!) */}
          <div className="p-4 rounded-xl bg-gradient-to-r from-sky-900 to-teal-900 text-white flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1.5 flex-1 min-w-[260px]">
              <div className="text-[10px] font-mono uppercase tracking-wider text-cyan-300">
                High-Leverage Post-Meal Protocol
              </div>
              {editing && draft ? (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs text-slate-900 pt-1">
                  <label className="text-cyan-200">
                    <span className="block text-[10px] mb-0.5">Trigger Meal</span>
                    <select
                      value={draft.post_meal_walk_session}
                      onChange={(e) => updateDraft('post_meal_walk_session', e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-white text-slate-900"
                    >
                      <option value="Breakfast">Breakfast</option>
                      <option value="Lunch">Lunch</option>
                      <option value="Evening Snack">Evening Snack</option>
                      <option value="Dinner">Dinner</option>
                    </select>
                  </label>
                  <label className="text-cyan-200">
                    <span className="block text-[10px] mb-0.5">Walk Duration (min)</span>
                    <input
                      type="number"
                      value={draft.post_meal_walk_minutes}
                      onChange={(e) => updateDraft('post_meal_walk_minutes', e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-white text-slate-900 font-mono"
                    />
                  </label>
                  <label className="text-cyan-200">
                    <span className="block text-[10px] mb-0.5">Target Steps</span>
                    <input
                      type="number"
                      step="100"
                      value={draft.post_meal_walk_steps}
                      onChange={(e) => updateDraft('post_meal_walk_steps', e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-white text-slate-900 font-mono"
                    />
                  </label>
                </div>
              ) : (
                <>
                  <div className="text-sm font-bold">
                    Walk {activity.post_meal_walk.duration_minutes} minutes (~{activity.post_meal_walk.target_steps.toLocaleString()} steps) starting{' '}
                    {activity.post_meal_walk.start_after_minutes} min after {activity.post_meal_walk.trigger_session}
                  </div>
                  <div className="text-xs text-slate-200">
                    Muscle contraction triggers insulin-independent GLUT4 uptake right as meal glucose peaks.
                  </div>
                </>
              )}
            </div>
            <div className="flex items-center gap-3">
              <div className="px-4 py-2 rounded-xl bg-white/10 border border-cyan-300/30 text-center">
                <div className="text-[9px] font-mono uppercase text-cyan-200">Est. Peak Drop</div>
                <div className="text-xl font-bold font-mono text-emerald-300">
                  -{editing && draft ? Math.round((Number(draft.post_meal_walk_steps || 0) / 1000) * 11.5) : activity.post_meal_walk.estimated_peak_drop_mg_dl} mg/dL
                </div>
              </div>
              {onOpenWhatIf && !editing && (
                <button
                  type="button"
                  onClick={() =>
                    onOpenWhatIf({
                      key: `rec_walk_${Date.now()}`,
                      label: `Recommended Post-${activity.post_meal_walk.trigger_session} Walk (${activity.post_meal_walk.target_steps.toLocaleString()} steps)`,
                      carbs: nutrition.daily_targets.carbs_per_meal_max_g,
                      fiber: nutrition.daily_targets.fiber_per_meal_min_g,
                      gi: 'Low_GI',
                      walkSteps: activity.post_meal_walk.target_steps,
                      sessionLabel: activity.post_meal_walk.trigger_session,
                    })
                  }
                  className="px-3 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 text-xs font-bold inline-flex items-center gap-1 transition cursor-pointer shrink-0"
                >
                  Simulate Walk <ArrowRight className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-7 grid grid-cols-1 sm:grid-cols-2 gap-3">
              {activity.exercise_types.map((ex, i) => (
                <div key={i} className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1">
                  <div className="text-xs font-bold text-slate-900">{ex.name}</div>
                  <div className="text-[11px] font-mono text-sky-700">{ex.frequency}</div>
                  <div className="text-[11px] text-slate-600 leading-relaxed">{ex.benefit}</div>
                </div>
              ))}
            </div>

            <div className="lg:col-span-5 p-4 rounded-xl bg-amber-50/70 border border-amber-200 space-y-2">
              <div className="text-xs font-bold text-amber-950 flex items-center gap-1.5">
                <AlertTriangle className="w-4 h-4 text-amber-600" /> Personalized Exercise Safety Guardrails
              </div>
              {editing && draft && (
                <div className="space-y-1.5">
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      value={newActGuard}
                      onChange={(e) => setNewActGuard(e.target.value)}
                      placeholder="Add custom activity order/guardrail..."
                      className="flex-1 px-2.5 py-1 rounded-lg border border-amber-300 bg-white text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        if (!newActGuard.trim()) return;
                        updateDraft('extra_activity_guardrails', [newActGuard.trim(), ...draft.extra_activity_guardrails]);
                        setNewActGuard('');
                      }}
                      className="px-2.5 py-1 rounded-lg bg-amber-600 text-white text-xs font-semibold cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  {draft.extra_activity_guardrails.map((g, idx) => (
                    <div key={idx} className="px-2 py-1 rounded bg-amber-100 text-amber-950 text-[11px] flex items-center justify-between gap-1">
                      <span>+ {g}</span>
                      <button
                        type="button"
                        onClick={() =>
                          updateDraft(
                            'extra_activity_guardrails',
                            draft.extra_activity_guardrails.filter((_, j) => j !== idx)
                          )
                        }
                        className="text-rose-600 cursor-pointer"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
              <ul className="space-y-2">
                {activity.safety_guardrails.map((g, i) => (
                  <li key={i} className="text-xs text-amber-950 leading-relaxed flex items-start gap-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-amber-600 shrink-0 mt-1.5" />
                    <span>{g}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>
      )}

      {/* =================================================================== */}
      {/* PILLAR 3: MEDICATION SAFETY, OPTIMIZATION & PHYSICIAN ORDERS        */}
      {/* =================================================================== */}
      {show('medication') && (
        <section className="bg-white border border-slate-200 rounded-2xl p-5 space-y-4 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-indigo-50 text-indigo-700 flex items-center justify-center">
                <Pill className="w-5 h-5" />
              </div>
              <div>
                <div className="text-[10px] font-mono uppercase text-indigo-700 font-semibold">
                  Pillar 03 · Pellet SWRL Pharmacotherapy &amp; Safety
                </div>
                <h3 className="text-base font-bold text-slate-900">
                  Medication Recommendations, Contraindications &amp; Dosing Guidance
                </h3>
              </div>
            </div>
            <span className="px-2.5 py-1 rounded-full bg-indigo-50 border border-indigo-200 text-indigo-800 text-[11px] font-mono font-semibold">
              RxNorm + OWL 2 SWRL Verified
            </span>
          </div>

          {/* Physician Custom Medication Orders (Add/Remove in Edit Mode + SWRL Checked!) */}
          {(editing || displayedMedOrders.length > 0) && (
            <div className="p-4 rounded-xl bg-indigo-50/50 border border-indigo-200 space-y-3">
              <div className="text-xs font-bold text-indigo-950 flex items-center gap-1.5">
                <Stethoscope className="w-4 h-4 text-indigo-700" />
                Physician-Recommended Medication Orders (Live SWRL Contraindication Check)
              </div>

              {editing && draft && (
                <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 text-xs bg-white p-3 rounded-xl border border-indigo-200">
                  <div className="sm:col-span-4">
                    <input
                      list="dikw-drug-list"
                      type="text"
                      value={newMedOrder.drug}
                      onChange={(e) => setNewMedOrder((p) => ({ ...p, drug: e.target.value }))}
                      placeholder="Medication name (e.g. Empagliflozin 10mg)..."
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300"
                    />
                    <datalist id="dikw-drug-list">
                      {QUICK_DRUG_SUGGESTIONS.map((d) => (
                        <option key={d} value={d} />
                      ))}
                    </datalist>
                  </div>
                  <input
                    type="text"
                    value={newMedOrder.dose}
                    onChange={(e) => setNewMedOrder((p) => ({ ...p, dose: e.target.value }))}
                    placeholder="Dose (e.g. 10mg OD)"
                    className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-300"
                  />
                  <input
                    type="text"
                    value={newMedOrder.timing}
                    onChange={(e) => setNewMedOrder((p) => ({ ...p, timing: e.target.value }))}
                    placeholder="Timing (e.g. Morning with water)"
                    className="sm:col-span-3 px-2.5 py-1.5 rounded-lg border border-slate-300"
                  />
                  <input
                    type="text"
                    value={newMedOrder.instruction}
                    onChange={(e) => setNewMedOrder((p) => ({ ...p, instruction: e.target.value }))}
                    placeholder="Clinical instruction..."
                    className="sm:col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-300"
                  />
                  <button
                    type="button"
                    onClick={addMedicationOrder}
                    className="sm:col-span-1 px-2.5 py-1.5 rounded-lg bg-indigo-700 hover:bg-indigo-800 text-white font-semibold inline-flex items-center justify-center cursor-pointer"
                    title="Add medication recommendation"
                  >
                    <Plus className="w-4 h-4" />
                  </button>
                </div>
              )}

              {displayedMedOrders.length > 0 && (
                <div className="space-y-2">
                  {displayedMedOrders.map((ord) => (
                    <div
                      key={ord.id}
                      className={`p-3 rounded-xl border text-xs flex items-start justify-between gap-3 ${
                        ord.swrl_status === 'forbidden'
                          ? 'bg-rose-50 border-rose-300'
                          : ord.swrl_status === 'caution'
                          ? 'bg-amber-50 border-amber-300'
                          : 'bg-white border-indigo-200'
                      }`}
                    >
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-bold text-slate-900 text-sm">{ord.drug}</span>
                          {ord.dose && <span className="px-1.5 py-0.5 rounded bg-slate-100 font-mono text-[10px]">{ord.dose}</span>}
                          {ord.timing && <span className="text-[11px] text-slate-600">· {ord.timing}</span>}
                          {ord.swrl_status && (
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-bold uppercase ${
                                ord.swrl_status === 'forbidden'
                                  ? 'bg-rose-600 text-white'
                                  : ord.swrl_status === 'caution'
                                  ? 'bg-amber-500 text-white'
                                  : 'bg-emerald-600 text-white'
                              }`}
                            >
                              {ord.swrl_status === 'forbidden'
                                ? 'SWRL BLOCKED'
                                : ord.swrl_status === 'caution'
                                ? 'SWRL CAUTION'
                                : 'SWRL CLEARED'}
                            </span>
                          )}
                        </div>
                        {ord.instruction && <div className="text-slate-700">{ord.instruction}</div>}
                        {ord.swrl_note && ord.swrl_status !== 'safe' && (
                          <div className="text-[11px] font-semibold text-rose-800">{ord.swrl_note}</div>
                        )}
                      </div>
                      {editing && (
                        <button
                          type="button"
                          onClick={() =>
                            updateDraft(
                              'custom_medication_orders',
                              draft.custom_medication_orders.filter((x) => x.id !== ord.id)
                            )
                          }
                          className="p-1.5 rounded-lg text-rose-500 hover:bg-rose-50 cursor-pointer shrink-0"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Urgent Hard Blocks */}
          {medication.urgent_actions?.length > 0 && (
            <div className="space-y-2.5">
              <div className="text-xs font-mono uppercase font-bold text-rose-700">
                Urgent Contraindications &amp; Alternative Class Recommendations
              </div>
              {medication.urgent_actions.map((u, i) => (
                <div key={i} className="p-4 rounded-xl bg-rose-50 border border-rose-200 flex items-start gap-3">
                  <ShieldAlert className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-bold text-rose-950">{u.drug}</span>
                      <span className="px-2 py-0.5 rounded bg-rose-600 text-white text-[10px] font-mono font-bold">
                        {u.action}
                      </span>
                      <span className="text-[10px] font-mono text-rose-700">RxNorm: {u.rxnorm}</span>
                    </div>
                    <p className="text-xs text-rose-950 leading-relaxed">
                      {isDoctor ? u.clinical_rationale : u.patient_guidance}
                    </p>
                    {!isDoctor && (
                      <p className="text-[11px] text-rose-800/90 leading-relaxed">
                        <strong>Clinical Context for your Doctor:</strong> {u.clinical_rationale}
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Caution Adjustments */}
          {medication.caution_adjustments?.length > 0 && (
            <div className="space-y-2.5">
              <div className="text-xs font-mono uppercase font-bold text-amber-700">
                Dose Caps &amp; Organ Clearance Monitoring
              </div>
              {medication.caution_adjustments.map((c, i) => (
                <div key={i} className="p-4 rounded-xl bg-amber-50 border border-amber-200 flex items-start gap-3">
                  <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-bold text-amber-950">{c.drug}</span>
                      <span className="px-2 py-0.5 rounded bg-amber-500 text-white text-[10px] font-mono font-bold">
                        {c.action}
                      </span>
                    </div>
                    <p className="text-xs text-amber-950 leading-relaxed">
                      {isDoctor ? c.clinical_rationale : c.patient_guidance}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Cross-Disease Interactions */}
          {medication.cross_disease_interactions?.length > 0 && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {medication.cross_disease_interactions.map((x, i) => (
                <div key={i} className="p-3.5 rounded-xl bg-indigo-50/70 border border-indigo-200 text-xs space-y-1">
                  <div className="font-bold text-indigo-950">{x.title}</div>
                  <div className="text-indigo-900 leading-relaxed">{x.detail}</div>
                </div>
              ))}
            </div>
          )}

          {/* Cleared Active Regimen & Timing */}
          {medication.active_regimen_guidance?.length > 0 && (
            <div>
              <div className="text-xs font-mono uppercase font-semibold text-slate-500 mb-2">
                Cleared Active Medications — Timing &amp; Adherence Guidance
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {medication.active_regimen_guidance.map((m, i) => (
                  <div key={i} className="p-3.5 rounded-xl bg-emerald-50/40 border border-emerald-200 flex items-start gap-2.5">
                    <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                    <div className="text-xs space-y-0.5">
                      <div className="font-bold text-slate-900">
                        {m.drug} <span className="text-[10px] font-mono font-normal text-slate-500">· {m.category}</span>
                      </div>
                      <div className="text-slate-700 leading-relaxed">{m.timing_tip}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-[11px] text-slate-600">
            <strong>Clinical Safety Notice:</strong> {medication.clinical_disclaimer}
          </div>
        </section>
      )}

      {/* =================================================================== */}
      {/* PILLAR 4 & 5: SLEEP/STRESS + HYDRATION/VITALS/PREVENTIVE LABS       */}
      {/* =================================================================== */}
      {(show('sleep') || show('monitoring')) && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {show('sleep') && (
            <section className={`${show('monitoring') ? 'lg:col-span-5' : 'lg:col-span-12'} bg-white border border-slate-200 rounded-2xl p-5 space-y-4 shadow-xs`}>
              <div className="flex items-center gap-2.5 border-b border-slate-100 pb-3">
                <div className="w-9 h-9 rounded-xl bg-violet-50 text-violet-700 flex items-center justify-center">
                  <Moon className="w-5 h-5" />
                </div>
                <div>
                  <div className="text-[10px] font-mono uppercase text-violet-700 font-semibold">
                    Pillar 04 · Circadian &amp; Cortisol Hygiene
                  </div>
                  <h3 className="text-base font-bold text-slate-900">Sleep, Dawn Surge &amp; Stress</h3>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                  <div className="text-[9px] font-mono uppercase text-slate-500">Avg Sleep</div>
                  <div className="text-base font-bold font-mono text-slate-900">{sleep.current_sleep_h}h</div>
                  {editing && draft ? (
                    <input
                      type="text"
                      value={draft.target_sleep_range}
                      onChange={(e) => updateDraft('target_sleep_range', e.target.value)}
                      className="mt-1 w-full px-1.5 py-0.5 rounded border border-violet-300 bg-white text-[10px] text-center font-mono"
                    />
                  ) : (
                    <div className="text-[10px] text-slate-500">Goal {sleep.target_sleep_range}</div>
                  )}
                </div>
                <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                  <div className="text-[9px] font-mono uppercase text-slate-500">Dawn Rise</div>
                  <div className={`text-base font-bold font-mono ${sleep.dawn_rise_mg_dl >= 15 ? 'text-amber-700' : 'text-emerald-700'}`}>
                    {sleep.dawn_rise_mg_dl >= 0 ? `+${sleep.dawn_rise_mg_dl}` : sleep.dawn_rise_mg_dl}
                  </div>
                  <div className="text-[10px] text-slate-500">mg/dL</div>
                </div>
                <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                  <div className="text-[9px] font-mono uppercase text-slate-500">Night Lows</div>
                  <div className={`text-base font-bold font-mono ${sleep.nocturnal_hypo_count > 0 ? 'text-rose-700' : 'text-emerald-700'}`}>
                    {sleep.nocturnal_hypo_count}
                  </div>
                  <div className="text-[10px] text-slate-500">00:00–06:00</div>
                </div>
              </div>

              {editing && draft && (
                <div className="space-y-1.5">
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      value={newSleepNote}
                      onChange={(e) => setNewSleepNote(e.target.value)}
                      placeholder="Add custom sleep/stress recommendation..."
                      className="flex-1 px-2.5 py-1.5 rounded-lg border border-violet-300 bg-white text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        if (!newSleepNote.trim()) return;
                        updateDraft('extra_sleep_notes', [newSleepNote.trim(), ...draft.extra_sleep_notes]);
                        setNewSleepNote('');
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-violet-700 text-white text-xs font-semibold cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  {draft.extra_sleep_notes.map((sn, idx) => (
                    <div key={idx} className="px-2.5 py-1 rounded bg-violet-50 border border-violet-200 text-violet-900 text-[11px] flex items-center justify-between gap-1">
                      <span>+ {sn}</span>
                      <button
                        type="button"
                        onClick={() =>
                          updateDraft(
                            'extra_sleep_notes',
                            draft.extra_sleep_notes.filter((_, j) => j !== idx)
                          )
                        }
                        className="text-rose-600 cursor-pointer"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <ul className="space-y-2.5">
                {sleep.recommendations.map((r, i) => (
                  <li key={i} className="text-xs text-slate-700 flex items-start gap-2 leading-relaxed">
                    <CheckCircle2 className="w-4 h-4 text-violet-600 shrink-0 mt-0.5" />
                    <span>{r}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {show('monitoring') && (
            <section className={`${show('sleep') ? 'lg:col-span-7' : 'lg:col-span-12'} bg-white border border-slate-200 rounded-2xl p-5 space-y-4 shadow-xs`}>
              <div className="flex items-center gap-2.5 border-b border-slate-100 pb-3">
                <div className="w-9 h-9 rounded-xl bg-cyan-50 text-cyan-700 flex items-center justify-center">
                  <Droplets className="w-5 h-5" />
                </div>
                <div>
                  <div className="text-[10px] font-mono uppercase text-cyan-700 font-semibold">
                    Pillar 05 · Hydration, Vitals &amp; Preventive Labs
                  </div>
                  <h3 className="text-base font-bold text-slate-900">
                    Hydration, Biomarker Targets &amp; Screening Cadence
                  </h3>
                </div>
              </div>

              {/* Hydration Callout (Editable Target!) */}
              <div
                className={`p-3.5 rounded-xl border text-xs flex items-start justify-between gap-3 ${
                  monitoring.hydration.fluid_restricted
                    ? 'bg-amber-50 border-amber-200 text-amber-950'
                    : 'bg-cyan-50/60 border-cyan-200 text-cyan-950'
                }`}
              >
                <div className="w-full">
                  <div className="font-bold flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center gap-1.5">
                      <Droplets className="w-4 h-4 text-cyan-600" />
                      Daily Hydration Target:
                    </span>
                    {editing && draft ? (
                      <input
                        type="text"
                        value={draft.hydration_target}
                        onChange={(e) => updateDraft('hydration_target', e.target.value)}
                        className="px-2.5 py-1 rounded-lg border border-cyan-400 bg-white text-slate-900 font-mono text-xs w-56"
                      />
                    ) : (
                      <span>{monitoring.hydration.target}</span>
                    )}
                  </div>
                  <p className="mt-1 leading-relaxed">{monitoring.hydration.guidance}</p>
                </div>
              </div>

              {/* Vitals & Biomarker Targets */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {monitoring.vitals_targets.map((vt, i) => (
                  <div key={i} className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-slate-900">{vt.metric}</span>
                      <span
                        className={`px-1.5 py-0.5 rounded text-[10px] font-mono font-semibold ${
                          vt.status === 'critical'
                            ? 'bg-rose-100 text-rose-800'
                            : vt.status === 'warning'
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-emerald-100 text-emerald-800'
                        }`}
                      >
                        {vt.current}
                      </span>
                    </div>
                    <div className="text-[11px] font-mono text-teal-700">Goal: {vt.target}</div>
                    <div className="text-[11px] text-slate-600 leading-relaxed">{vt.tip}</div>
                  </div>
                ))}
              </div>

              {/* Preventive Screening Schedule */}
              <div>
                <div className="text-[11px] font-mono uppercase text-slate-500 font-semibold mb-2">
                  Preventive Clinical Lab &amp; Screening Checklist
                </div>
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden text-xs">
                  {monitoring.preventive_schedule.map((ps, i) => (
                    <div key={i} className="px-3.5 py-2.5 bg-white flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="font-semibold text-slate-900">{ps.item}</span>
                        <span className="text-slate-500 ml-2 text-[11px]">({ps.reason})</span>
                      </div>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold ${
                          ps.priority === 'high'
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-slate-100 text-slate-700'
                        }`}
                      >
                        {ps.cadence}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </section>
          )}
        </div>
      )}

      {/* =================================================================== */}
      {/* PILLAR 6: TIME-OF-DAY SMART ROUTINE & INTERACTIVE CHECKLIST         */}
      {/* =================================================================== */}
      {show('routine') && (
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 bg-white border border-slate-200 rounded-2xl p-5 space-y-4 shadow-xs">
            <div className="flex items-center gap-2.5 border-b border-slate-100 pb-3">
              <div className="w-9 h-9 rounded-xl bg-amber-50 text-amber-700 flex items-center justify-center">
                <Clock className="w-5 h-5" />
              </div>
              <div>
                <div className="text-[10px] font-mono uppercase text-amber-700 font-semibold">
                  Pillar 06 · Personalized Time-of-Day Playbook
                </div>
                <h3 className="text-base font-bold text-slate-900">Smart 24-Hour Glycemic Routine</h3>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {routine.map((slot, idx) => {
                const SlotIcon = routineIcon(idx);
                return (
                  <div key={idx} className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                    <div className="flex items-center gap-2">
                      <SlotIcon className="w-4 h-4 text-teal-700 shrink-0" />
                      <div>
                        <div className="text-xs font-bold text-slate-900">{slot.window}</div>
                        <div className="text-[10px] font-mono text-teal-700">{slot.focus}</div>
                      </div>
                    </div>
                    <ul className="space-y-1.5">
                      {slot.actions.map((act, ai) => (
                        <li key={ai} className="text-[11px] text-slate-700 leading-relaxed flex items-start gap-1.5">
                          <span className="w-1.5 h-1.5 rounded-full bg-teal-500 shrink-0 mt-1.5" />
                          <span>{act}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Interactive Daily Readiness Checklist */}
          <div className="lg:col-span-5 bg-white border border-slate-200 rounded-2xl p-5 space-y-4 shadow-xs flex flex-col justify-between">
            <div className="space-y-4">
              <div className="flex items-center justify-between gap-2 border-b border-slate-100 pb-3">
                <div className="flex items-center gap-2.5">
                  <div className="w-9 h-9 rounded-xl bg-emerald-50 text-emerald-700 flex items-center justify-center">
                    <ClipboardCheck className="w-5 h-5" />
                  </div>
                  <div>
                    <div className="text-[10px] font-mono uppercase text-emerald-700 font-semibold">
                      Interactive Action Tracker
                    </div>
                    <h3 className="text-base font-bold text-slate-900">Daily Readiness Checklist</h3>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={resetChecklist}
                  className="text-[11px] font-mono text-slate-400 hover:text-slate-700 cursor-pointer"
                >
                  Reset
                </button>
              </div>

              {editing && draft && (
                <div className="space-y-1.5">
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      value={newChecklistTxt}
                      onChange={(e) => setNewChecklistTxt(e.target.value)}
                      placeholder="Add custom daily task for patient checklist..."
                      className="flex-1 px-2.5 py-1.5 rounded-lg border border-emerald-300 bg-white text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        if (!newChecklistTxt.trim()) return;
                        updateDraft('extra_checklist_items', [newChecklistTxt.trim(), ...draft.extra_checklist_items]);
                        setNewChecklistTxt('');
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  {draft.extra_checklist_items.map((ck, idx) => (
                    <div key={idx} className="px-2.5 py-1 rounded bg-emerald-50 border border-emerald-200 text-emerald-900 text-[11px] flex items-center justify-between gap-1">
                      <span>+ {ck}</span>
                      <button
                        type="button"
                        onClick={() =>
                          updateDraft(
                            'extra_checklist_items',
                            draft.extra_checklist_items.filter((_, j) => j !== idx)
                          )
                        }
                        className="text-rose-600 cursor-pointer"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {/* Progress Bar */}
              <div className="space-y-1">
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className="text-slate-600">Daily Adherence</span>
                  <span className="font-bold text-emerald-700">{completionPct}%</span>
                </div>
                <div className="w-full h-2 rounded-full bg-slate-100 overflow-hidden">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-teal-500 to-emerald-500 transition-all duration-300"
                    style={{ width: `${completionPct}%` }}
                  />
                </div>
              </div>

              <div className="space-y-2">
                {(checklist || []).map((item) => {
                  const done = Boolean(checkedMap[item.id]);
                  return (
                    <label
                      key={item.id}
                      className={`p-3 rounded-xl border text-xs flex items-start gap-2.5 cursor-pointer transition ${
                        done
                          ? 'bg-emerald-50/70 border-emerald-200 text-emerald-950'
                          : 'bg-slate-50/70 border-slate-200 text-slate-800 hover:border-teal-400'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={done}
                        onChange={() => toggleCheck(item.id)}
                        className="mt-0.5 accent-teal-700 rounded cursor-pointer"
                      />
                      <span className={done ? 'line-through opacity-75' : 'font-medium'}>{item.label}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div className="pt-3 border-t border-slate-100 text-[11px] text-slate-500 flex items-center gap-1.5">
              <Activity className="w-3.5 h-3.5 text-teal-600 shrink-0" />
              Checklist progress saves automatically in your browser for {patientId}.
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
