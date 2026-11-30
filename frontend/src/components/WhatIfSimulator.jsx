import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  CartesianGrid,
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
  AlertTriangle,
  BookmarkCheck,
  BookmarkPlus,
  CheckCircle2,
  Footprints,
  GitCompare,
  Pill,
  Play,
  ShieldAlert,
  Sparkles,
  Syringe,
  Utensils,
  X,
} from 'lucide-react';
import { api } from '../api';

const FOOD_TAGS = [
  { id: 'dairy', label: 'Contains Dairy / Lactose' },
  { id: 'nuts', label: 'Contains Nuts' },
  { id: 'high_potassium', label: 'High Potassium' },
  { id: 'high_sodium', label: 'High Sodium' },
];

const DEFAULT_DRUG_DOSES = {
  Metformin: { defaultDose: 500, min: 250, max: 1500, step: 250 },
  Glynase: { defaultDose: 5, min: 2.5, max: 15, step: 2.5 },
  Vildagliptin: { defaultDose: 50, min: 25, max: 100, step: 25 },
  Pioglitazone: { defaultDose: 15, min: 15, max: 45, step: 15 },
};

function findInitialMeal(meals, initialMealId, initialPreset) {
  if (initialMealId) {
    const exact = meals.find((m) => m.meal_id === initialMealId);
    if (exact) return exact;
  }
  if (initialPreset?.sessionCode || initialPreset?.sessionLabel) {
    const sessMatches = meals.filter(
      (m) =>
        (initialPreset.sessionCode && m.session === initialPreset.sessionCode) ||
        (initialPreset.sessionLabel &&
          String(m.session_label || '').toLowerCase() === String(initialPreset.sessionLabel).toLowerCase())
    );
    if (sessMatches.length > 0) {
      return sessMatches.reduce((best, cur) => (cur.carbs_g > best.carbs_g ? cur : best), sessMatches[0]);
    }
  }
  return meals[0] || null;
}

export default function WhatIfSimulator({
  patientId,
  profile,
  layer4a,
  isDoctor = false,
  onSimulationUpdate = null,
  initialMealId = null,
  initialPreset = null,
}) {
  const meals = useMemo(() => {
    const forb = layer4a?.competency_questions?.CQ2_high_carb_forbidden_meals?.meals || [];
    const all = layer4a?.all_meals || [];
    const list =
      forb.length > 0
        ? [...forb, ...all.filter((m) => !forb.some((f) => f.meal_id === m.meal_id)).slice(0, 14)]
        : all.slice(0, 18);
    if (initialMealId && !list.some((m) => m.meal_id === initialMealId)) {
      const target = all.find((m) => m.meal_id === initialMealId);
      if (target) return [target, ...list];
    }
    return list;
  }, [layer4a, initialMealId]);

  const initialMeal = findInitialMeal(meals, initialMealId, initialPreset);

  const [selectedMealId, setSelectedMealId] = useState(() => initialMeal?.meal_id || '');
  const selectedMeal = useMemo(
    () => meals.find((m) => m.meal_id === selectedMealId) || meals[0] || null,
    [meals, selectedMealId]
  );

  const [carbs, setCarbs] = useState(() =>
    initialPreset?.carbs != null
      ? Number(initialPreset.carbs)
      : initialMeal
      ? Math.round(Number(initialMeal.carbs_g || 0) * 10) / 10
      : 45
  );
  const [fiber, setFiber] = useState(() =>
    initialPreset?.fiber != null
      ? Number(initialPreset.fiber)
      : initialMeal
      ? Math.round(Number(initialMeal.fiber_g || 0) * 10) / 10
      : 14
  );
  const [gi, setGi] = useState(() => initialPreset?.gi || initialMeal?.gi_category || 'Low_GI');
  const [walkSteps, setWalkSteps] = useState(() =>
    initialPreset?.walkSteps != null ? Number(initialPreset.walkSteps) : 0
  );
  const [foodTags, setFoodTags] = useState([]);
  const [proposedDrug, setProposedDrug] = useState('');
  const [proposedDrugDoseMg, setProposedDrugDoseMg] = useState(500);
  const [insulinDeltaU, setInsulinDeltaU] = useState(0);

  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);

  // Side-by-Side Scenario A vs. Scenario B comparison
  const [scenarioA, setScenarioA] = useState(null);
  const [comparingQuick, setComparingQuick] = useState(false);
  const skipFirstMealSync = useRef(Boolean(initialPreset));

  function handleSelectMeal(newId) {
    setSelectedMealId(newId);
    setScenarioA(null);
    const m = meals.find((x) => x.meal_id === newId);
    if (m) {
      setCarbs(Math.round(Number(m.carbs_g || 0) * 10) / 10);
      setFiber(Math.round(Number(m.fiber_g || 0) * 10) / 10);
      setGi(m.gi_category || 'Medium_GI');
      setWalkSteps(0);
      setFoodTags([]);
      setInsulinDeltaU(0);
    }
  }

  function handleDrugChange(drugVal) {
    setProposedDrug(drugVal);
    if (drugVal && DEFAULT_DRUG_DOSES[drugVal]) {
      setProposedDrugDoseMg(DEFAULT_DRUG_DOSES[drugVal].defaultDose);
    }
  }

  async function executeSim(overrides = {}) {
    setLoading(true);
    const effDrug = (overrides.proposedDrug ?? proposedDrug) || null;
    const payload = {
      meal_id: overrides.meal_id ?? (selectedMealId || null),
      new_carbs_g: overrides.carbs ?? carbs,
      new_fiber_g: overrides.fiber ?? fiber,
      new_gi_category: overrides.gi ?? gi,
      post_meal_walk_steps: overrides.walkSteps ?? walkSteps,
      proposed_food_tags: overrides.foodTags ?? foodTags,
      proposed_drug: effDrug,
      proposed_drug_dose_mg: effDrug ? Number(overrides.proposedDrugDoseMg ?? proposedDrugDoseMg) : null,
      insulin_dose_delta_u: Number(overrides.insulinDeltaU ?? insulinDeltaU),
      horizon_minutes: 180,
    };
    try {
      const res = await api.runWhatIf(patientId, payload);
      setResult(res);
      if (onSimulationUpdate) {
        onSimulationUpdate({
          simulatedPeak: res.metrics.simulated_peak_mg_dl,
          walkSteps: payload.post_meal_walk_steps,
          approved: res.approved,
          mealId: res.baseline_meal?.meal_id,
        });
      }
      return res;
    } catch (err) {
      console.error(err);
      return null;
    } finally {
      setLoading(false);
    }
  }

  // Live debounced auto-simulation whenever meal, sliders, GI, tags, insulin, or drug change
  useEffect(() => {
    if (!patientId) return;
    if (skipFirstMealSync.current) {
      skipFirstMealSync.current = false;
    }
    const timer = setTimeout(() => {
      executeSim();
    }, 180);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [patientId, selectedMealId, carbs, fiber, gi, walkSteps, foodTags, proposedDrug, proposedDrugDoseMg, insulinDeltaU]);

  const applyPreset = (c, f, g, steps, tags = [], ins = 0) => {
    setCarbs(c);
    setFiber(f);
    setGi(g);
    setWalkSteps(steps);
    setFoodTags(tags);
    setInsulinDeltaU(ins);
  };

  const resetToBaselineMeal = () => {
    if (!selectedMeal) return;
    setCarbs(Math.round(Number(selectedMeal.carbs_g || 0) * 10) / 10);
    setFiber(Math.round(Number(selectedMeal.fiber_g || 0) * 10) / 10);
    setGi(selectedMeal.gi_category || 'Medium_GI');
    setWalkSteps(0);
    setFoodTags([]);
    setProposedDrug('');
    setInsulinDeltaU(0);
  };

  function pinCurrentAsScenarioA() {
    if (!result) return;
    setScenarioA({
      label: `Scenario A (${carbs}g C, ${walkSteps} steps${insulinDeltaU !== 0 ? `, ${insulinDeltaU > 0 ? '+' : ''}${insulinDeltaU}U` : ''}${proposedDrug ? `, ${proposedDrug}` : ''})`,
      params: { carbs, fiber, gi, walkSteps, insulinDeltaU, proposedDrug, proposedDrugDoseMg },
      result,
    });
  }

  async function runQuickCompareCarbsVsWalk() {
    if (!selectedMeal || comparingQuick) return;
    setComparingQuick(true);
    try {
      // Scenario A: Cut Carbs to 42g Low GI, 0 walk
      const resA = await api.runWhatIf(patientId, {
        meal_id: selectedMealId || null,
        new_carbs_g: 42,
        new_fiber_g: 14,
        new_gi_category: 'Low_GI',
        post_meal_walk_steps: 0,
        proposed_food_tags: [],
        proposed_drug: null,
        insulin_dose_delta_u: 0,
        horizon_minutes: 180,
      });
      setScenarioA({
        label: 'Scenario A: Cut Carbs (42g Low-GI, 0 steps)',
        params: { carbs: 42, fiber: 14, gi: 'Low_GI', walkSteps: 0, insulinDeltaU: 0, proposedDrug: '' },
        result: resA,
      });
      // Scenario B (live): Keep higher carbs (65g) + 2,500-step walk
      const bCarbs = Math.min(72, Math.max(55, Math.round(selectedMeal.carbs_g * 0.85)));
      setCarbs(bCarbs);
      setFiber(10);
      setGi('Medium_GI');
      setWalkSteps(2500);
      setFoodTags([]);
      setProposedDrug('');
      setInsulinDeltaU(0);
    } catch (err) {
      console.error(err);
    } finally {
      setComparingQuick(false);
    }
  }

  // Merge Actual + Scenario A (if pinned) + Scenario B (live) into one unified chart series
  const chartData = useMemo(() => {
    if (!result?.trajectory) return [];
    const aMap = new Map((scenarioA?.result?.trajectory || []).map((pt) => [pt.minutes, pt.simulated]));
    return result.trajectory.map((pt) => ({
      ...pt,
      scenarioA: aMap.has(pt.minutes) ? aMap.get(pt.minutes) : undefined,
    }));
  }, [result, scenarioA]);

  const carbsSliderMax = Math.max(130, Math.ceil((selectedMeal?.carbs_g || 110) + 15));
  const fiberSliderMax = Math.max(28, Math.ceil((selectedMeal?.fiber_g || 20) + 10));

  const tMin = profile?.Target_Glucose_Min ?? 70;
  const tMax = profile?.Target_Glucose_Max ?? 180;
  const drugSpec = proposedDrug ? DEFAULT_DRUG_DOSES[proposedDrug] : null;

  // Winner calculation when comparing Scenario A vs Scenario B
  const comparisonWinner = useMemo(() => {
    if (!scenarioA?.result || !result) return null;
    const a = scenarioA.result;
    const b = result;
    if (a.approved && !b.approved) return 'A';
    if (b.approved && !a.approved) return 'B';
    if (b.metrics.simulated_tir_pct !== a.metrics.simulated_tir_pct) {
      return b.metrics.simulated_tir_pct > a.metrics.simulated_tir_pct ? 'B' : 'A';
    }
    return b.metrics.simulated_peak_mg_dl <= a.metrics.simulated_peak_mg_dl ? 'B' : 'A';
  }, [scenarioA, result]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
      {/* Left Control Panel */}
      <div className="lg:col-span-5 bg-white border border-slate-200 rounded-xl p-5 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Utensils className="w-4 h-4 text-teal-700" />
            <h3 className="text-sm font-bold text-slate-900">
              {isDoctor ? 'Clinical Counterfactual Intervention' : 'Try a Meal & Walk Swap'}
            </h3>
          </div>
          <span className="text-[11px] font-mono text-slate-400">Pellet SWRL Vetted</span>
        </div>

        {/* Badge when pre-filled directly from Recommendations tab */}
        {initialPreset?.label && (
          <div className="px-3 py-2 rounded-lg bg-teal-50 border border-teal-200 text-teal-900 text-xs flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-teal-600 shrink-0" />
            <span>
              <strong>Pre-filled from Recommendations:</strong> {initialPreset.label}
            </span>
          </div>
        )}

        {/* Baseline Meal Selector */}
        {meals.length > 0 && (
          <div className="space-y-2.5">
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
                Baseline Logged Meal
              </label>
              <select
                value={selectedMealId}
                onChange={(e) => handleSelectMeal(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-teal-600"
              >
                {meals.map((m) => (
                  <option key={m.meal_id} value={m.meal_id}>
                    {m.meal_id} · {m.session_label} · {m.carbs_g}g C / {m.fiber_g}g F ({m.gi_category})
                    {m.carbs_g > 75 ? ' [SWRL 3A Flag]' : ''}
                  </option>
                ))}
              </select>
            </div>

            {/* Selected Meal Baseline Summary Card */}
            {selectedMeal && (
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                <div className="flex items-center justify-between gap-2 mb-2">
                  <div>
                    <span className="font-bold text-slate-900">
                      {selectedMeal.meal_id} · {selectedMeal.session_label}
                    </span>
                    <span className="text-[11px] font-mono text-slate-500 ml-2">{selectedMeal.timestamp}</span>
                  </div>
                  <button
                    type="button"
                    onClick={resetToBaselineMeal}
                    className="text-[11px] font-semibold text-teal-700 hover:underline cursor-pointer shrink-0"
                  >
                    Reset to Actual
                  </button>
                </div>
                <div className="grid grid-cols-4 gap-1.5 text-center font-mono">
                  <div className="bg-white border border-slate-200 rounded-md py-1 px-1.5">
                    <div className="text-[9px] uppercase text-slate-400">Carbs</div>
                    <div className={`font-bold ${selectedMeal.carbs_g > 75 ? 'text-rose-600' : 'text-slate-800'}`}>
                      {selectedMeal.carbs_g}g
                    </div>
                  </div>
                  <div className="bg-white border border-slate-200 rounded-md py-1 px-1.5">
                    <div className="text-[9px] uppercase text-slate-400">Fiber</div>
                    <div className="font-bold text-slate-800">{selectedMeal.fiber_g}g</div>
                  </div>
                  <div className="bg-white border border-slate-200 rounded-md py-1 px-1.5">
                    <div className="text-[9px] uppercase text-slate-400">GI</div>
                    <div className="font-bold text-slate-800">{String(selectedMeal.gi_category || 'Med').replace('_GI', '')}</div>
                  </div>
                  <div className="bg-white border border-slate-200 rounded-md py-1 px-1.5">
                    <div className="text-[9px] uppercase text-slate-400">Energy</div>
                    <div className="font-bold text-slate-800">{selectedMeal.energy_kcal}</div>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Quick Presets */}
        <div className="grid grid-cols-3 gap-2">
          <button
            type="button"
            onClick={() => applyPreset(42, 15, 'Low_GI', 1500, [], 0)}
            className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100 cursor-pointer"
          >
            Safe Swap + Walk
          </button>
          <button
            type="button"
            onClick={() => applyPreset(62, 5, 'High_GI', 0, [], 0)}
            className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-200 hover:bg-amber-100 cursor-pointer"
          >
            Rule 3B/GI Test
          </button>
          <button
            type="button"
            onClick={() => applyPreset(88, 9, 'High_GI', 0, [], 0)}
            className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100 cursor-pointer"
          >
            Rule 3A Block
          </button>
        </div>

        {/* Sliders */}
        <div className="space-y-3 pt-1">
          <div>
            <div className="flex justify-between text-xs mb-1">
              <span className="font-medium text-slate-700">Carbohydrates (g)</span>
              <span className={`font-mono font-bold ${carbs > 75 ? 'text-rose-600' : 'text-teal-700'}`}>
                {carbs} g
                {selectedMeal && Math.abs(carbs - selectedMeal.carbs_g) >= 0.5 && (
                  <span className="text-[10px] font-normal text-slate-500 ml-1.5">
                    ({carbs - selectedMeal.carbs_g > 0 ? '+' : ''}
                    {(carbs - selectedMeal.carbs_g).toFixed(1)}g vs actual)
                  </span>
                )}
              </span>
            </div>
            <input
              type="range"
              min="10"
              max={carbsSliderMax}
              step="0.5"
              value={carbs}
              onChange={(e) => setCarbs(Number(e.target.value))}
              className="w-full accent-teal-700"
            />
          </div>

          <div>
            <div className="flex justify-between text-xs mb-1">
              <span className="font-medium text-slate-700">Dietary Fiber (g)</span>
              <span className="font-mono font-bold text-teal-700">
                {fiber} g
                {selectedMeal && Math.abs(fiber - selectedMeal.fiber_g) >= 0.5 && (
                  <span className="text-[10px] font-normal text-slate-500 ml-1.5">
                    ({fiber - selectedMeal.fiber_g > 0 ? '+' : ''}
                    {(fiber - selectedMeal.fiber_g).toFixed(1)}g)
                  </span>
                )}
              </span>
            </div>
            <input
              type="range"
              min="1"
              max={fiberSliderMax}
              step="0.5"
              value={fiber}
              onChange={(e) => setFiber(Number(e.target.value))}
              className="w-full accent-teal-700"
            />
          </div>

          <div>
            <div className="flex justify-between text-xs mb-1">
              <span className="font-medium text-slate-700 inline-flex items-center gap-1">
                <Footprints className="w-3.5 h-3.5 text-sky-600" /> Post-Meal Walk (Steps)
              </span>
              <span className="font-mono font-bold text-sky-700">{walkSteps.toLocaleString()} steps</span>
            </div>
            <input
              type="range"
              min="0"
              max="4000"
              step="250"
              value={walkSteps}
              onChange={(e) => setWalkSteps(Number(e.target.value))}
              className="w-full accent-sky-600"
            />
          </div>

          {/* Insulin Bolus Dose Simulation Slider */}
          <div className="p-3 rounded-xl bg-indigo-50/50 border border-indigo-200/80 space-y-1.5">
            <div className="flex justify-between text-xs">
              <span className="font-semibold text-indigo-950 inline-flex items-center gap-1">
                <Syringe className="w-3.5 h-3.5 text-indigo-600" /> Insulin Bolus Dose Delta
              </span>
              <span className={`font-mono font-bold ${insulinDeltaU > 0 ? 'text-indigo-700' : insulinDeltaU < 0 ? 'text-amber-700' : 'text-slate-600'}`}>
                {insulinDeltaU > 0 ? `+${insulinDeltaU}` : insulinDeltaU} U
                {result?.metrics?.isf_mg_dl_per_u && (
                  <span className="text-[10px] font-normal text-slate-500 ml-1">
                    (ISF ~{result.metrics.isf_mg_dl_per_u}/U)
                  </span>
                )}
              </span>
            </div>
            <input
              type="range"
              min="-4"
              max="6"
              step="0.5"
              value={insulinDeltaU}
              onChange={(e) => setInsulinDeltaU(Number(e.target.value))}
              className="w-full accent-indigo-600"
            />
            <div className="flex justify-between text-[10px] font-mono text-slate-500">
              <span>-4U (Reduce)</span>
              <span>0U (Baseline)</span>
              <span>+6U (Bolus)</span>
            </div>
          </div>

          {/* GI Selector */}
          <div>
            <span className="block text-xs font-medium text-slate-700 mb-1.5">Glycemic Index Category</span>
            <div className="grid grid-cols-3 gap-2">
              {['Low_GI', 'Medium_GI', 'High_GI'].map((gOpt) => (
                <button
                  key={gOpt}
                  type="button"
                  onClick={() => setGi(gOpt)}
                  className={`py-1.5 rounded-lg text-xs font-semibold border transition cursor-pointer ${
                    gi === gOpt
                      ? 'bg-slate-900 text-white border-slate-900'
                      : 'bg-slate-50 text-slate-600 border-slate-300 hover:border-slate-500'
                  }`}
                >
                  {gOpt.replace('_', ' ')}
                </button>
              ))}
            </div>
          </div>

          {/* Dietary Allergy / Restriction Ingredient Tags */}
          <div>
            <span className="block text-xs font-medium text-slate-700 mb-1.5">
              Ingredient Tags (Tests Personal Allergy / Organ Filters)
            </span>
            <div className="flex flex-wrap gap-1.5">
              {FOOD_TAGS.map((t) => {
                const active = foodTags.includes(t.id);
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() =>
                      setFoodTags((prev) =>
                        prev.includes(t.id) ? prev.filter((x) => x !== t.id) : [...prev, t.id]
                      )
                    }
                    className={`px-2 py-1 rounded-md text-[11px] font-medium border transition cursor-pointer ${
                      active
                        ? 'bg-purple-700 text-white border-purple-800'
                        : 'bg-slate-50 text-slate-600 border-slate-200 hover:border-purple-400'
                    }`}
                  >
                    {t.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Candidate Drug + Dose Simulation */}
          {isDoctor && (
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
              <label className="block text-xs font-semibold text-slate-700 flex items-center gap-1">
                <Pill className="w-3.5 h-3.5 text-teal-700" />
                Candidate Medication &amp; Dose Simulation (SWRL Checked)
              </label>
              <select
                value={proposedDrug}
                onChange={(e) => handleDrugChange(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs bg-white"
              >
                <option value="">None (Nutrition, Walk &amp; Insulin Only)</option>
                <option value="Metformin">Simulate Metformin (Biguanide)</option>
                <option value="Glynase">Simulate Glynase (Sulfonylurea)</option>
                <option value="Vildagliptin">Simulate Vildagliptin (DPP-4)</option>
                <option value="Pioglitazone">Simulate Pioglitazone (TZD)</option>
              </select>

              {drugSpec && (
                <div>
                  <div className="flex justify-between text-[11px] mb-0.5">
                    <span className="text-slate-600">{proposedDrug} Simulated Dose</span>
                    <span className="font-mono font-bold text-teal-800">{proposedDrugDoseMg} mg</span>
                  </div>
                  <input
                    type="range"
                    min={drugSpec.min}
                    max={drugSpec.max}
                    step={drugSpec.step}
                    value={proposedDrugDoseMg}
                    onChange={(e) => setProposedDrugDoseMg(Number(e.target.value))}
                    className="w-full accent-teal-700"
                  />
                </div>
              )}
            </div>
          )}
        </div>

        <button
          type="button"
          disabled={loading}
          onClick={() => executeSim()}
          className="w-full py-2.5 px-4 rounded-xl bg-teal-700 hover:bg-teal-800 text-white font-semibold text-sm inline-flex items-center justify-center gap-2 transition cursor-pointer disabled:opacity-60"
        >
          <Play className="w-4 h-4" />
          {loading ? 'Running Digital Twin Rollout...' : 'Run Pellet-Vetted What-If Simulation'}
        </button>
      </div>

      {/* Right Guardrail Verdict + Scenario A vs B Comparison + Trajectory Chart */}
      <div className="lg:col-span-7 space-y-4">
        {/* Scenario A vs B Comparison Controls Bar */}
        <div className="bg-slate-900 text-white rounded-xl px-4 py-3 flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2 text-xs">
            <GitCompare className="w-4 h-4 text-cyan-400 shrink-0" />
            <span className="font-semibold">
              {scenarioA
                ? 'Comparing Scenario A (Pinned) vs. Scenario B (Live)'
                : 'Side-by-Side Scenario Comparison'}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={pinCurrentAsScenarioA}
              disabled={!result}
              className="px-2.5 py-1.5 rounded-lg bg-indigo-500 hover:bg-indigo-400 text-white text-[11px] font-semibold inline-flex items-center gap-1 cursor-pointer disabled:opacity-50"
            >
              {scenarioA ? <BookmarkCheck className="w-3.5 h-3.5" /> : <BookmarkPlus className="w-3.5 h-3.5" />}
              {scenarioA ? 'Update Scenario A' : 'Pin as Scenario A'}
            </button>
            <button
              type="button"
              onClick={runQuickCompareCarbsVsWalk}
              disabled={comparingQuick || !selectedMeal}
              className="px-2.5 py-1.5 rounded-lg bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-400/40 text-cyan-200 text-[11px] font-semibold cursor-pointer disabled:opacity-50"
            >
              {comparingQuick ? 'Comparing...' : 'Quick Compare: Cut Carbs vs. Walk'}
            </button>
            {scenarioA && (
              <button
                type="button"
                onClick={() => setScenarioA(null)}
                className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer"
                title="Clear comparison"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>

        {result && (
          <>
            {result.approved ? (
              <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 flex items-start gap-3">
                <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
                <div>
                  <div className="text-xs font-mono uppercase tracking-wider text-emerald-700 font-semibold">
                    Layer 4A Pellet SWRL Guardrail · APPROVED
                  </div>
                  <div className="text-sm font-bold text-slate-900 mt-0.5">
                    Intervention Cleared All Personal Dietary, Allergy &amp; Drug Safety Rules
                  </div>
                  <div className="text-xs text-slate-700 mt-1">
                    Simulated 3-hour counterfactual rollout for{' '}
                    <strong>{result.baseline_meal.meal_id}</strong> ({result.baseline_meal.carbs_g}g →{' '}
                    {result.proposed_intervention.carbs_g}g carbs, +{result.proposed_intervention.post_meal_walk_steps} steps
                    {result.proposed_intervention.insulin_dose_delta_u !== 0
                      ? `, ${result.proposed_intervention.insulin_dose_delta_u > 0 ? '+' : ''}${result.proposed_intervention.insulin_dose_delta_u}U insulin`
                      : ''}
                    ).
                  </div>
                </div>
              </div>
            ) : (
              <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 flex items-start gap-3">
                <ShieldAlert className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
                <div>
                  <div className="text-xs font-mono uppercase tracking-wider text-rose-700 font-semibold">
                    Layer 4A Pellet SWRL Guardrail · BLOCKED
                  </div>
                  <div className="text-sm font-bold text-slate-900 mt-0.5">
                    Digital Twin Halted Unsafe Recommendation
                  </div>
                  <ul className="mt-1.5 space-y-1 text-xs text-rose-900 list-disc pl-4">
                    {result.violations.map((v, i) => (
                      <li key={i}>
                        <strong>{v.rule}:</strong> {v.message}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            {result.warnings?.length > 0 && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 flex items-start gap-2 text-xs text-amber-900">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div className="space-y-1">
                  {result.warnings.map((w, i) => (
                    <div key={i}>
                      <strong>{w.rule}:</strong> {w.message}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* KPI Comparison Cards */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="bg-white border border-slate-200 rounded-xl p-3.5">
                <div className="text-[10px] font-mono uppercase text-slate-500">Actual Peak</div>
                <div className="text-xl font-bold font-mono text-rose-600 mt-0.5">
                  {result.metrics.actual_peak_mg_dl}
                  <span className="text-xs font-normal text-slate-400"> mg/dL</span>
                </div>
                <div className="text-[11px] text-slate-500">{result.baseline_meal.carbs_g}g baseline</div>
              </div>

              <div className="bg-white border border-slate-200 rounded-xl p-3.5">
                <div className="text-[10px] font-mono uppercase text-slate-500">
                  {scenarioA ? 'Scenario B Peak' : 'Simulated Peak'}
                </div>
                <div className="text-xl font-bold font-mono text-emerald-700 mt-0.5">
                  {result.metrics.simulated_peak_mg_dl}
                  <span className="text-xs font-normal text-slate-400"> mg/dL</span>
                </div>
                <div className={`text-[11px] font-semibold ${result.metrics.peak_delta_mg_dl <= 0 ? 'text-emerald-700' : 'text-rose-600'}`}>
                  {result.metrics.peak_delta_mg_dl > 0 ? '+' : ''}
                  {result.metrics.peak_delta_mg_dl} mg/dL · Nadir {result.metrics.simulated_nadir_mg_dl}
                </div>
              </div>

              <div className="bg-white border border-slate-200 rounded-xl p-3.5">
                <div className="text-[10px] font-mono uppercase text-slate-500">Actual 3h TIR</div>
                <div className="text-xl font-bold font-mono text-slate-900 mt-0.5">{result.metrics.actual_tir_pct}%</div>
                <div className="text-[11px] text-slate-500">
                  Target {tMin}–{tMax}
                </div>
              </div>

              <div className="bg-white border border-slate-200 rounded-xl p-3.5">
                <div className="text-[10px] font-mono uppercase text-slate-500">
                  {scenarioA ? 'Scenario B TIR' : 'Simulated 3h TIR'}
                </div>
                <div className="text-xl font-bold font-mono text-teal-700 mt-0.5">{result.metrics.simulated_tir_pct}%</div>
                <div className={`text-[11px] font-semibold ${result.metrics.tir_delta_pct >= 0 ? 'text-emerald-700' : 'text-rose-600'}`}>
                  {result.metrics.tir_delta_pct > 0 ? '+' : ''}
                  {result.metrics.tir_delta_pct} pts
                </div>
              </div>
            </div>

            {/* Side-by-Side Scenario A vs. Scenario B Summary Card */}
            {scenarioA && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {[
                  {
                    id: 'A',
                    title: scenarioA.label,
                    res: scenarioA.result,
                    border: comparisonWinner === 'A' ? 'border-indigo-400 bg-indigo-50/50' : 'border-slate-200 bg-white',
                    dot: 'bg-indigo-600',
                  },
                  {
                    id: 'B',
                    title: `Scenario B Live (${carbs}g C, ${walkSteps} steps${insulinDeltaU !== 0 ? `, ${insulinDeltaU > 0 ? '+' : ''}${insulinDeltaU}U` : ''})`,
                    res: result,
                    border: comparisonWinner === 'B' ? 'border-emerald-400 bg-emerald-50/50' : 'border-slate-200 bg-white',
                    dot: 'bg-emerald-600',
                  },
                ].map((sc) => (
                  <div key={sc.id} className={`p-3.5 rounded-xl border text-xs space-y-1.5 ${sc.border}`}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-slate-900 inline-flex items-center gap-1.5">
                        <span className={`w-2.5 h-2.5 rounded-full ${sc.dot}`} />
                        Scenario {sc.id}
                      </span>
                      <div className="flex items-center gap-1">
                        {comparisonWinner === sc.id && (
                          <span className="px-2 py-0.5 rounded-full bg-emerald-600 text-white text-[9px] font-mono font-bold uppercase">
                            Better Outcome
                          </span>
                        )}
                        <span
                          className={`px-1.5 py-0.5 rounded text-[9px] font-mono font-bold uppercase ${
                            sc.res.approved ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-800'
                          }`}
                        >
                          {sc.res.approved ? 'SWRL OK' : 'BLOCKED'}
                        </span>
                      </div>
                    </div>
                    <div className="text-[11px] text-slate-600 truncate">{sc.title}</div>
                    <div className="grid grid-cols-3 gap-1.5 pt-1 font-mono text-center">
                      <div className="bg-white/90 rounded p-1.5 border border-slate-200">
                        <div className="text-[9px] text-slate-400">PEAK</div>
                        <div className="font-bold text-slate-900">{sc.res.metrics.simulated_peak_mg_dl}</div>
                      </div>
                      <div className="bg-white/90 rounded p-1.5 border border-slate-200">
                        <div className="text-[9px] text-slate-400">NADIR</div>
                        <div className="font-bold text-slate-900">{sc.res.metrics.simulated_nadir_mg_dl}</div>
                      </div>
                      <div className="bg-white/90 rounded p-1.5 border border-slate-200">
                        <div className="text-[9px] text-slate-400">3H TIR</div>
                        <div className="font-bold text-teal-700">{sc.res.metrics.simulated_tir_pct}%</div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* 3-Hour Counterfactual Trajectory Chart */}
            <div className="bg-white border border-slate-200 rounded-xl p-4">
              <div className="text-xs font-semibold text-slate-800 mb-3">
                {scenarioA
                  ? '3-Hour Post-Meal Comparison (Actual vs. Scenario A vs. Scenario B)'
                  : '3-Hour Post-Meal Glucose Trajectory (Actual vs. Digital Twin Counterfactual)'}
              </div>
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chartData} margin={{ top: 10, right: 16, left: 0, bottom: 5 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis
                      dataKey="minutes"
                      tickFormatter={(v) => `+${v}m`}
                      tick={{ fontSize: 11, fill: '#475569' }}
                    />
                    <YAxis domain={[50, 'auto']} tick={{ fontSize: 11, fill: '#475569' }} unit=" mg/dL" width={68} />
                    <Tooltip
                      formatter={(val, name) => [`${val} mg/dL`, name]}
                      labelFormatter={(l) => `${l} minutes post-meal`}
                    />
                    <Legend />
                    <ReferenceArea y1={tMin} y2={tMax} fill="#10b981" fillOpacity={0.08} />
                    <ReferenceLine y={tMax} stroke="#be123c" strokeDasharray="4 4" />
                    <ReferenceLine y={tMin} stroke="#d97706" strokeDasharray="4 4" />
                    <Line
                      type="monotone"
                      dataKey="actual"
                      name={`Actual (${result.baseline_meal.carbs_g}g Carbs)`}
                      stroke="#be123c"
                      strokeWidth={2.3}
                      dot={{ r: 3 }}
                    />
                    {scenarioA && (
                      <Line
                        type="monotone"
                        dataKey="scenarioA"
                        name="Scenario A (Pinned)"
                        stroke="#4f46e5"
                        strokeWidth={2.6}
                        strokeDasharray="6 3"
                        dot={{ r: 3.5 }}
                      />
                    )}
                    <Line
                      type="monotone"
                      dataKey="simulated"
                      name={
                        scenarioA
                          ? `Scenario B (${result.proposed_intervention.carbs_g}g C, ${result.proposed_intervention.post_meal_walk_steps} steps)`
                          : `Simulated (${result.proposed_intervention.carbs_g}g Carbs, ${result.proposed_intervention.post_meal_walk_steps} steps)`
                      }
                      stroke="#059669"
                      strokeWidth={2.8}
                      dot={{ r: 3.5 }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
