import React, { useEffect, useMemo, useState } from 'react';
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
  CheckCircle2,
  Footprints,
  Play,
  ShieldAlert,
  Utensils,
} from 'lucide-react';
import { api } from '../api';

const FOOD_TAGS = [
  { id: 'dairy', label: 'Contains Dairy / Lactose' },
  { id: 'nuts', label: 'Contains Nuts' },
  { id: 'high_potassium', label: 'High Potassium' },
  { id: 'high_sodium', label: 'High Sodium' },
];

export default function WhatIfSimulator({
  patientId,
  profile,
  layer4a,
  isDoctor = false,
  onSimulationUpdate = null,
}) {
  const meals = useMemo(() => {
    const forb = layer4a?.competency_questions?.CQ2_high_carb_forbidden_meals?.meals || [];
    const all = layer4a?.all_meals || [];
    return forb.length > 0 ? [...forb, ...all.filter((m) => !forb.some((f) => f.meal_id === m.meal_id)).slice(0, 10)] : all.slice(0, 15);
  }, [layer4a]);

  const [selectedMealId, setSelectedMealId] = useState(meals[0]?.meal_id || '');
  const selectedMeal = useMemo(
    () => meals.find((m) => m.meal_id === selectedMealId) || meals[0] || null,
    [meals, selectedMealId]
  );

  const [carbs, setCarbs] = useState(() => (meals[0] ? Math.round(meals[0].carbs_g * 10) / 10 : 45));
  const [fiber, setFiber] = useState(() => (meals[0] ? Math.round(meals[0].fiber_g * 10) / 10 : 14));
  const [gi, setGi] = useState(() => meals[0]?.gi_category || 'Low_GI');
  const [walkSteps, setWalkSteps] = useState(0);
  const [foodTags, setFoodTags] = useState([]);
  const [proposedDrug, setProposedDrug] = useState('');
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);

  // When patient changes, select their first flagged/logged meal
  useEffect(() => {
    if (meals.length > 0 && !meals.some((m) => m.meal_id === selectedMealId)) {
      setSelectedMealId(meals[0].meal_id);
    }
  }, [meals, selectedMealId]);

  // Whenever the user picks a different meal from the dropdown, sync all interactive sliders to that meal's baseline!
  useEffect(() => {
    if (!selectedMeal) return;
    setCarbs(Math.round(Number(selectedMeal.carbs_g || 0) * 10) / 10);
    setFiber(Math.round(Number(selectedMeal.fiber_g || 0) * 10) / 10);
    setGi(selectedMeal.gi_category || 'Medium_GI');
    setWalkSteps(0);
    setFoodTags([]);
  }, [selectedMeal?.meal_id]);

  async function executeSim(overrides = {}) {
    setLoading(true);
    const payload = {
      meal_id: overrides.meal_id ?? (selectedMealId || null),
      new_carbs_g: overrides.carbs ?? carbs,
      new_fiber_g: overrides.fiber ?? fiber,
      new_gi_category: overrides.gi ?? gi,
      post_meal_walk_steps: overrides.walkSteps ?? walkSteps,
      proposed_food_tags: overrides.foodTags ?? foodTags,
      proposed_drug: (overrides.proposedDrug ?? proposedDrug) || null,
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
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  }

  // Live debounced auto-simulation whenever meal, sliders, GI, tags, or drug change
  useEffect(() => {
    if (!patientId) return;
    const timer = setTimeout(() => {
      executeSim();
    }, 180);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [patientId, selectedMealId, carbs, fiber, gi, walkSteps, foodTags, proposedDrug]);

  const applyPreset = (c, f, g, steps, tags = []) => {
    setCarbs(c);
    setFiber(f);
    setGi(g);
    setWalkSteps(steps);
    setFoodTags(tags);
  };

  const resetToBaselineMeal = () => {
    if (!selectedMeal) return;
    setCarbs(Math.round(Number(selectedMeal.carbs_g || 0) * 10) / 10);
    setFiber(Math.round(Number(selectedMeal.fiber_g || 0) * 10) / 10);
    setGi(selectedMeal.gi_category || 'Medium_GI');
    setWalkSteps(0);
    setFoodTags([]);
    setProposedDrug('');
  };

  const carbsSliderMax = Math.max(130, Math.ceil((selectedMeal?.carbs_g || 110) + 15));
  const fiberSliderMax = Math.max(28, Math.ceil((selectedMeal?.fiber_g || 20) + 10));

  const tMin = profile?.Target_Glucose_Min ?? 70;
  const tMax = profile?.Target_Glucose_Max ?? 180;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
      {/* Left Control Panel */}
      <div className="lg:col-span-5 bg-white border border-slate-200 rounded-xl p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Utensils className="w-4 h-4 text-teal-700" />
            <h3 className="text-sm font-bold text-slate-900">
              {isDoctor ? 'Clinical Counterfactual Intervention' : 'Try a Meal & Walk Swap'}
            </h3>
          </div>
          <span className="text-[11px] font-mono text-slate-400">Pellet SWRL Vetted</span>
        </div>

        {/* Baseline Meal Selector */}
        {meals.length > 0 && (
          <div className="space-y-2.5">
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
                Baseline Logged Meal
              </label>
              <select
                value={selectedMealId}
                onChange={(e) => setSelectedMealId(e.target.value)}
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
            onClick={() => applyPreset(42, 15, 'Low_GI', 1500, [])}
            className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100 cursor-pointer"
          >
            Safe Swap + Walk
          </button>
          <button
            type="button"
            onClick={() => applyPreset(62, 5, 'High_GI', 0, [])}
            className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-200 hover:bg-amber-100 cursor-pointer"
          >
            Rule 3B/GI Test
          </button>
          <button
            type="button"
            onClick={() => applyPreset(88, 9, 'High_GI', 0, [])}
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

          {isDoctor && (
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">
                Optional Prescribing Guardrail Check (Candidate Drug)
              </label>
              <select
                value={proposedDrug}
                onChange={(e) => setProposedDrug(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs bg-white"
              >
                <option value="">None (Nutrition &amp; Activity Only)</option>
                <option value="Metformin">Test Prescribing Metformin (Biguanide)</option>
                <option value="Glynase">Test Prescribing Glynase (Sulfonylurea)</option>
                <option value="Vildagliptin">Test Prescribing Vildagliptin (DPP-4)</option>
                <option value="Pioglitazone">Test Prescribing Pioglitazone (TZD)</option>
              </select>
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

      {/* Right Guardrail Verdict + Trajectory Chart */}
      <div className="lg:col-span-7 space-y-4">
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
                    {result.proposed_intervention.carbs_g}g carbs, +{result.proposed_intervention.post_meal_walk_steps} steps).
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
                <div>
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
                <div className="text-[10px] font-mono uppercase text-slate-500">Simulated Peak</div>
                <div className="text-xl font-bold font-mono text-emerald-700 mt-0.5">
                  {result.metrics.simulated_peak_mg_dl}
                  <span className="text-xs font-normal text-slate-400"> mg/dL</span>
                </div>
                <div className={`text-[11px] font-semibold ${result.metrics.peak_delta_mg_dl <= 0 ? 'text-emerald-700' : 'text-rose-600'}`}>
                  {result.metrics.peak_delta_mg_dl > 0 ? '+' : ''}
                  {result.metrics.peak_delta_mg_dl} mg/dL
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
                <div className="text-[10px] font-mono uppercase text-slate-500">Simulated 3h TIR</div>
                <div className="text-xl font-bold font-mono text-teal-700 mt-0.5">{result.metrics.simulated_tir_pct}%</div>
                <div className={`text-[11px] font-semibold ${result.metrics.tir_delta_pct >= 0 ? 'text-emerald-700' : 'text-rose-600'}`}>
                  {result.metrics.tir_delta_pct > 0 ? '+' : ''}
                  {result.metrics.tir_delta_pct} pts
                </div>
              </div>
            </div>

            {/* 3-Hour Counterfactual Trajectory Chart */}
            <div className="bg-white border border-slate-200 rounded-xl p-4">
              <div className="text-xs font-semibold text-slate-800 mb-3">
                3-Hour Post-Meal Glucose Trajectory (Actual vs. Digital Twin Counterfactual)
              </div>
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={result.trajectory} margin={{ top: 10, right: 16, left: 0, bottom: 5 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis
                      dataKey="minutes"
                      tickFormatter={(v) => `+${v}m`}
                      tick={{ fontSize: 11, fill: '#475569' }}
                    />
                    <YAxis domain={[55, 'auto']} tick={{ fontSize: 11, fill: '#475569' }} unit=" mg/dL" width={68} />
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
                      strokeWidth={2.5}
                      dot={{ r: 3.5 }}
                    />
                    <Line
                      type="monotone"
                      dataKey="simulated"
                      name={`Simulated (${result.proposed_intervention.carbs_g}g Carbs, ${result.proposed_intervention.post_meal_walk_steps} steps)`}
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
