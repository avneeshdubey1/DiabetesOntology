import React, { useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, RotateCcw, ShieldAlert, Sliders } from 'lucide-react';
import { api } from '../api';

const GROUP_COLORS = {
  patient: { bg: '#0f172a', border: '#14b8a6', text: '#ffffff', r: 30 },
  condition: { bg: '#4338ca', border: '#312e81', text: '#ffffff', r: 21 },
  allergy: { bg: '#9333ea', border: '#581c87', text: '#ffffff', r: 20 },
  drug: { bg: '#0f766e', border: '#115e59', text: '#ffffff', r: 20 },
  caution_drug: { bg: '#d97706', border: '#92400e', text: '#ffffff', r: 21 },
  forbidden_drug: { bg: '#be123c', border: '#881337', text: '#ffffff', r: 23 },
  alert: { bg: '#9f1239', border: '#4c0519', text: '#ffffff', r: 22 },
  hyper: { bg: '#fff7ed', border: '#c2410c', text: '#9a3412', r: 19 },
  hypo: { bg: '#fff1f2', border: '#be123c', text: '#9f1239', r: 19 },
  forbidden_meal: { bg: '#ffe4e6', border: '#be123c', text: '#881337', r: 17 },
  low_fiber_meal: { bg: '#fef3c7', border: '#b45309', text: '#78350f', r: 16 },
};

const SANDBOX_CONDITIONS = [
  { key: 'CKD_Stage_4', label: 'Inject CKD Stage 4 (eGFR < 30)' },
  { key: 'NAFLD_Hepatic_Impairment', label: 'Inject NAFLD / Hepatic Alert' },
  { key: 'Heart_Failure_NYHA_III', label: 'Inject Heart Failure NYHA III' },
];

const SANDBOX_DRUGS = [
  { key: 'Metformin', label: 'Prescribe Metformin' },
  { key: 'Glynase', label: 'Prescribe Glynase (SU)' },
  { key: 'Pioglitazone', label: 'Prescribe Pioglitazone (TZD)' },
  { key: 'Propranolol', label: 'Add Propranolol (Beta-Blocker)' },
  { key: 'Prednisone', label: 'Add Prednisone (Steroid)' },
];

const SANDBOX_ALLERGIES = [
  { key: 'Sulfa_Allergy', label: 'Inject Sulfa Allergy' },
];

export default function PhkgGraphExplorer({ patientId, layer4a, isDoctor = false }) {
  const [sandboxGraph, setSandboxGraph] = useState(null);
  const [sandboxAlerts, setSandboxAlerts] = useState(null);
  const [selectedNode, setSelectedNode] = useState(null);
  const [injectConditions, setInjectConditions] = useState([]);
  const [injectDrugs, setInjectDrugs] = useState([]);
  const [injectAllergies, setInjectAllergies] = useState([]);
  const [overrideAlt, setOverrideAlt] = useState(false);
  const [showLowFiber, setShowLowFiber] = useState(true);
  const [busy, setBusy] = useState(false);

  const activeGraph = sandboxGraph || layer4a?.graph || { nodes: [], edges: [] };
  const activeAlerts = sandboxAlerts || layer4a?.alerts || [];

  async function applySandbox(nextConds, nextDrugs, nextAllergies, nextAlt, nextShowLF) {
    if (!isDoctor) return;
    setBusy(true);
    try {
      const res = await api.runSandbox(patientId, {
        inject_conditions: nextConds,
        inject_drugs: nextDrugs,
        inject_allergies: nextAllergies,
        override_egfr: nextConds.includes('CKD_Stage_4') ? 22.0 : null,
        override_alt: nextAlt ? 96.0 : null,
        show_low_fiber: nextShowLF,
      });
      setSandboxGraph(res.graph);
      setSandboxAlerts(res.alerts);
    } catch (err) {
      console.error(err);
    } finally {
      setBusy(false);
    }
  }

  function toggleItem(list, setList, key, kind) {
    const updated = list.includes(key) ? list.filter((k) => k !== key) : [...list, key];
    setList(updated);
    const nc = kind === 'cond' ? updated : injectConditions;
    const nd = kind === 'drug' ? updated : injectDrugs;
    const na = kind === 'allergy' ? updated : injectAllergies;
    applySandbox(nc, nd, na, overrideAlt, showLowFiber);
  }

  function resetSandbox() {
    setInjectConditions([]);
    setInjectDrugs([]);
    setInjectAllergies([]);
    setOverrideAlt(false);
    setSandboxGraph(null);
    setSandboxAlerts(null);
  }

  // Deterministic radial + ring layout centered on the Patient node
  const layout = useMemo(() => {
    const cx = 420;
    const cy = 260;
    const nodes = activeGraph.nodes || [];
    const pos = {};
    const centerNode = nodes.find((n) => n.group === 'patient') || nodes[0];
    if (centerNode) pos[centerNode.id] = { x: cx, y: cy };

    const innerGroups = new Set(['condition', 'allergy', 'drug', 'caution_drug', 'forbidden_drug']);
    const inner = nodes.filter((n) => n.id !== centerNode?.id && innerGroups.has(n.group));
    const outer = nodes.filter((n) => n.id !== centerNode?.id && !innerGroups.has(n.group));

    inner.forEach((n, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(1, inner.length) - Math.PI / 2;
      pos[n.id] = { x: cx + 150 * Math.cos(angle), y: cy + 125 * Math.sin(angle) };
    });

    outer.forEach((n, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(1, outer.length) - Math.PI / 3;
      pos[n.id] = { x: cx + 315 * Math.cos(angle), y: cy + 205 * Math.sin(angle) };
    });

    return pos;
  }, [activeGraph]);

  const sandboxDirty =
    injectConditions.length > 0 || injectDrugs.length > 0 || injectAllergies.length > 0 || overrideAlt;

  return (
    <div className="space-y-4">
      {/* Doctor Comorbidity & Prescribing Sandbox Controls */}
      {isDoctor && (
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="flex items-center gap-2">
              <Sliders className="w-4 h-4 text-teal-700" />
              <span className="text-sm font-semibold text-slate-900">
                Live What-If Comorbidity &amp; Drug Prescribing Sandbox (Isolated In-Memory SWRL)
              </span>
            </div>
            {sandboxDirty && (
              <button
                type="button"
                onClick={resetSandbox}
                className="text-xs font-semibold text-rose-700 hover:text-rose-800 inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-rose-50 border border-rose-200 cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" /> Reset to Baseline
              </button>
            )}
          </div>

          <div className="flex flex-wrap gap-2">
            {SANDBOX_CONDITIONS.map((c) => {
              const on = injectConditions.includes(c.key);
              return (
                <button
                  key={c.key}
                  type="button"
                  disabled={busy}
                  onClick={() => toggleItem(injectConditions, setInjectConditions, c.key, 'cond')}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-medium border transition cursor-pointer ${
                    on
                      ? 'bg-rose-700 text-white border-rose-800'
                      : 'bg-slate-50 text-slate-700 border-slate-300 hover:border-teal-600'
                  }`}
                >
                  {c.label}
                </button>
              );
            })}
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                const next = !overrideAlt;
                setOverrideAlt(next);
                applySandbox(injectConditions, injectDrugs, injectAllergies, next, showLowFiber);
              }}
              className={`px-2.5 py-1.5 rounded-lg text-xs font-medium border transition cursor-pointer ${
                overrideAlt
                  ? 'bg-rose-700 text-white border-rose-800'
                  : 'bg-slate-50 text-slate-700 border-slate-300 hover:border-teal-600'
              }`}
            >
              Simulate ALT = 96 U/L (&gt;80)
            </button>
            {SANDBOX_ALLERGIES.map((a) => {
              const on = injectAllergies.includes(a.key);
              return (
                <button
                  key={a.key}
                  type="button"
                  disabled={busy}
                  onClick={() => toggleItem(injectAllergies, setInjectAllergies, a.key, 'allergy')}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-medium border transition cursor-pointer ${
                    on
                      ? 'bg-purple-700 text-white border-purple-800'
                      : 'bg-slate-50 text-slate-700 border-slate-300 hover:border-teal-600'
                  }`}
                >
                  {a.label}
                </button>
              );
            })}
            {SANDBOX_DRUGS.map((d) => {
              const on = injectDrugs.includes(d.key);
              return (
                <button
                  key={d.key}
                  type="button"
                  disabled={busy}
                  onClick={() => toggleItem(injectDrugs, setInjectDrugs, d.key, 'drug')}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-medium border transition cursor-pointer ${
                    on
                      ? 'bg-teal-700 text-white border-teal-800'
                      : 'bg-slate-50 text-slate-700 border-slate-300 hover:border-teal-600'
                  }`}
                >
                  {d.label}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Interactive SVG Knowledge Graph + Node Inspector */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        {/* Legend Bar */}
        <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
          <div className="flex flex-wrap items-center gap-3">
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-slate-900" /> Patient Hub
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-indigo-700" /> Condition
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-teal-700" /> Safe Drug
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-rose-700" /> Forbidden / Alert
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-amber-600" /> Caution / Low-Fiber
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-5 border-t-2 border-slate-500" /> Asserted (Layer 3)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-5 border-t-2 border-dashed border-rose-600" /> Pellet SWRL Inferred (Layer 4A)
            </span>
          </div>
          {isDoctor && (
            <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={showLowFiber}
                onChange={(e) => {
                  const next = e.target.checked;
                  setShowLowFiber(next);
                  applySandbox(injectConditions, injectDrugs, injectAllergies, overrideAlt, next);
                }}
              />
              Show Low-Fiber Meals
            </label>
          )}
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12">
          <div className="lg:col-span-8 p-2 bg-white overflow-x-auto">
            <svg viewBox="0 0 840 520" className="w-full h-auto min-w-[620px]">
              <defs>
                <marker id="arrowNormal" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b" />
                </marker>
                <marker id="arrowCritical" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#be123c" />
                </marker>
                <marker id="arrowWarning" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="#d97706" />
                </marker>
              </defs>

              {/* Edges */}
              {(activeGraph.edges || []).map((e, idx) => {
                const p1 = layout[e.source];
                const p2 = layout[e.target];
                if (!p1 || !p2) return null;
                const stroke =
                  e.severity === 'critical' ? '#be123c' : e.severity === 'warning' ? '#d97706' : '#64748b';
                const marker =
                  e.severity === 'critical'
                    ? 'url(#arrowCritical)'
                    : e.severity === 'warning'
                    ? 'url(#arrowWarning)'
                    : 'url(#arrowNormal)';
                const mx = (p1.x + p2.x) / 2;
                const my = (p1.y + p2.y) / 2;
                return (
                  <g key={`${e.source}-${e.target}-${idx}`}>
                    <line
                      x1={p1.x}
                      y1={p1.y}
                      x2={p2.x}
                      y2={p2.y}
                      stroke={stroke}
                      strokeWidth={e.severity === 'critical' ? 2.2 : 1.4}
                      strokeDasharray={e.inferred ? '6 4' : undefined}
                      strokeOpacity={0.85}
                      markerEnd={marker}
                    />
                    <rect x={mx - 42} y={my - 8} width="84" height="15" rx="4" fill="#ffffff" fillOpacity="0.9" />
                    <text
                      x={mx}
                      y={my + 3}
                      textAnchor="middle"
                      fontSize="8.5"
                      fontFamily="IBM Plex Mono, monospace"
                      fill={stroke}
                      fontWeight={e.inferred ? '600' : '400'}
                    >
                      {e.label.length > 18 ? `${e.label.slice(0, 17)}…` : e.label}
                    </text>
                  </g>
                );
              })}

              {/* Nodes */}
              {(activeGraph.nodes || []).map((n) => {
                const p = layout[n.id];
                if (!p) return null;
                const st = GROUP_COLORS[n.group] || GROUP_COLORS.condition;
                const isSel = selectedNode?.id === n.id;
                const shortLbl = n.label.length > 22 ? `${n.label.slice(0, 20)}…` : n.label;
                return (
                  <g
                    key={n.id}
                    transform={`translate(${p.x}, ${p.y})`}
                    onClick={() => setSelectedNode(n)}
                    className="cursor-pointer"
                  >
                    <circle
                      r={st.r + (isSel ? 4 : 0)}
                      fill={st.bg}
                      stroke={isSel ? '#0284c7' : st.border}
                      strokeWidth={isSel ? 3.5 : 2}
                    />
                    <text
                      y={st.r + 13}
                      textAnchor="middle"
                      fontSize="10"
                      fontWeight="600"
                      fill="#0f172a"
                    >
                      {shortLbl}
                    </text>
                    {n.subtitle && (
                      <text y={st.r + 24} textAnchor="middle" fontSize="8.5" fontFamily="IBM Plex Mono, monospace" fill="#64748b">
                        {n.subtitle.length > 26 ? `${n.subtitle.slice(0, 25)}…` : n.subtitle}
                      </text>
                    )}
                    <text
                      y="3"
                      textAnchor="middle"
                      fontSize={n.group === 'patient' ? '10' : '8.5'}
                      fontWeight="700"
                      fill={st.text}
                    >
                      {n.group === 'patient'
                        ? patientId
                        : n.group === 'forbidden_drug'
                        ? 'BLOCK'
                        : n.group === 'caution_drug'
                        ? 'WARN'
                        : n.group === 'alert'
                        ? 'SWRL'
                        : n.group === 'drug'
                        ? 'Rx'
                        : n.group === 'condition'
                        ? 'Dx'
                        : n.group === 'allergy'
                        ? 'ALG'
                        : 'CGM'}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>

          {/* Right: Node Inspector & Active SWRL Alerts */}
          <div className="lg:col-span-4 border-t lg:border-t-0 lg:border-l border-slate-200 p-4 bg-slate-50/70 space-y-4">
            <div className="bg-white border border-slate-200 rounded-lg p-3.5">
              <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400 mb-1">
                PHKG Node Inspector
              </div>
              {selectedNode ? (
                <div>
                  <div className="text-sm font-bold text-slate-900">{selectedNode.label}</div>
                  <div className="text-xs font-mono text-teal-700 mt-0.5">{selectedNode.subtitle}</div>
                  <div className="text-xs text-slate-600 mt-2 leading-relaxed">{selectedNode.details}</div>
                </div>
              ) : (
                <div className="text-xs text-slate-500">
                  Click any node in the Personal Health Knowledge Graph to inspect its OWL class, SNOMED/RxNorm binding, and SWRL provenance.
                </div>
              )}
            </div>

            <div>
              <div className="text-[11px] font-mono uppercase tracking-wider text-slate-500 font-semibold mb-2">
                {sandboxDirty ? 'Live Sandbox Deductions' : 'Pellet SWRL Clinical Alerts'} ({activeAlerts.length})
              </div>
              <div className="space-y-2 max-h-[340px] overflow-y-auto pr-1">
                {activeAlerts.map((al) => (
                  <div
                    key={al.id}
                    className={`p-3 rounded-lg border text-xs ${
                      al.severity === 'critical'
                        ? 'bg-rose-50 border-rose-200 text-rose-950'
                        : al.severity === 'warning'
                        ? 'bg-amber-50 border-amber-200 text-amber-950'
                        : al.severity === 'safe'
                        ? 'bg-emerald-50 border-emerald-200 text-emerald-950'
                        : 'bg-sky-50 border-sky-200 text-sky-950'
                    }`}
                  >
                    <div className="flex items-start gap-2">
                      {al.severity === 'critical' ? (
                        <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                      ) : al.severity === 'warning' ? (
                        <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                      ) : (
                        <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                      )}
                      <div>
                        <div className="font-mono text-[10px] uppercase opacity-75">{al.rule}</div>
                        <div className="font-bold mt-0.5">{al.title}</div>
                        <div className="mt-1 opacity-90 leading-relaxed">{al.clinical_detail}</div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
