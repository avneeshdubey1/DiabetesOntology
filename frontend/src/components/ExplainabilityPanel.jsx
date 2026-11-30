import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Bot,
  Check,
  ChevronDown,
  ChevronUp,
  Code2,
  Copy,
  Database,
  Flame,
  HelpCircle,
  Loader2,
  Play,
  Send,
  ShieldAlert,
  Sparkles,
  Terminal,
  TrendingDown,
  TrendingUp,
} from 'lucide-react';
import { api } from '../api';

export default function ExplainabilityPanel({
  patientId,
  isDoctor = false,
  onSimulateMeal = null,
}) {
  const [eventsData, setEventsData] = useState(null);
  const [eventsLoading, setEventsLoading] = useState(true);
  const [eventFilter, setEventFilter] = useState('hyper'); // 'hyper' | 'hypo'
  const [mode, setMode] = useState('chat'); // 'chat' | 'sparql'

  // Chatbot state
  const [questionInput, setQuestionInput] = useState('');
  const [asking, setAsking] = useState(false);
  const [messages, setMessages] = useState([]);
  const [chatError, setChatError] = useState('');
  const [copiedId, setCopiedId] = useState(null);
  const [openTables, setOpenTables] = useState({});

  // Live SPARQL Playground state
  const [sparqlText, setSparqlText] = useState(
    `SELECT ?obs ?glucose ?timestamp ?steps WHERE {\n  ?patient a tbox:Patient ;\n           tbox:hasObservation ?obs .\n  ?obs a tbox:Hyperglycemic_Episode ;\n       tbox:hasGlucoseValue ?glucose ;\n       tbox:hasTimestamp ?timestamp .\n  OPTIONAL { ?obs tbox:hasStepCount15Min ?steps . }\n}\nORDER BY DESC(?glucose)\nLIMIT 15`
  );
  const [sparqlRunning, setSparqlRunning] = useState(false);
  const [sparqlResult, setSparqlResult] = useState(null);
  const [sparqlError, setSparqlError] = useState('');

  // Load patient's SPARQL-extracted spikes/dips and auto-run the top explanation on first open
  useEffect(() => {
    let cancelled = false;
    async function init() {
      try {
        const ev = await api.explainEvents(patientId);
        if (cancelled) return;
        setEventsData(ev);
        setEventsLoading(false);

        const initialQ = ev.suggested_questions?.[0] || 'Why did my glucose spike?';
        const initialObs = ev.hyper_peaks?.[0]?.obs_id || null;
        const firstAns = await api.explainAsk(patientId, {
          question: initialQ,
          eventObsId: initialObs,
        });
        if (cancelled) return;
        const msgId = `msg_${Date.now()}`;
        setMessages([{ id: msgId, ...firstAns }]);
        if (firstAns.sparql_query) {
          setSparqlText(firstAns.sparql_query);
        }
      } catch (err) {
        if (!cancelled) {
          setEventsLoading(false);
          setChatError(err.message || 'Failed to load Knowledge Graph events.');
        }
      }
    }
    init();
    return () => {
      cancelled = true;
    };
  }, [patientId]);

  async function submitWhyQuestion(qText, eventObsId = null) {
    const cleanQ = (qText || '').trim();
    if (!cleanQ || asking) return;
    setMode('chat');
    setAsking(true);
    setChatError('');
    try {
      const res = await api.explainAsk(patientId, {
        question: cleanQ,
        eventObsId,
      });
      const msgId = `msg_${Date.now()}`;
      setMessages((prev) => [{ id: msgId, ...res }, ...prev]);
      setQuestionInput('');
      if (res.sparql_query) {
        setSparqlText(res.sparql_query);
      }
    } catch (err) {
      setChatError(err.message || 'Explanation query failed.');
    } finally {
      setAsking(false);
    }
  }

  function handleFormSubmit(e) {
    e.preventDefault();
    submitWhyQuestion(questionInput, null);
  }

  function handleCopySparql(id, text) {
    navigator.clipboard?.writeText(text).catch(() => {});
    setCopiedId(id);
    setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1600);
  }

  function openInPlayground(queryStr) {
    setSparqlText(queryStr);
    setMode('sparql');
    executePlaygroundSparql(queryStr);
  }

  async function executePlaygroundSparql(overrideQuery = null) {
    const q = (overrideQuery ?? sparqlText).trim();
    if (!q) return;
    setSparqlRunning(true);
    setSparqlError('');
    try {
      const res = await api.explainSparql(patientId, { query: q, limit: 80 });
      setSparqlResult(res);
    } catch (err) {
      setSparqlError(err.message || 'SPARQL query failed.');
    } finally {
      setSparqlRunning(false);
    }
  }

  const activeEvents =
    eventFilter === 'hyper' ? eventsData?.hyper_peaks || [] : eventsData?.hypo_dips || [];

  return (
    <div className="space-y-5">
      {/* HERO BANNER */}
      <div className="bg-gradient-to-br from-slate-950 via-[#071326] to-indigo-950 text-white rounded-2xl border border-cyan-500/30 p-5 shadow-lg">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5 max-w-2xl">
            <div className="text-[10px] font-mono uppercase tracking-[0.15em] text-cyan-300 flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5" />
                Neuro-Symbolic Causal Explainability Engine · {patientId}
              </span>
              <span className="px-2 py-0.5 rounded-full bg-cyan-500/15 border border-cyan-400/35 text-cyan-200 text-[10px] normal-case tracking-normal">
                GRAPH &lt;urn:dikw:patient:{patientId}&gt;
              </span>
            </div>
            <h2 className="text-xl font-bold tracking-tight">
              {isDoctor
                ? 'Causal "Why?" Chatbot & Live OWL 2 SPARQL Proof Explorer'
                : 'Ask "Why?" — Understand Every Glucose Spike, Dip & Medicine Rule'}
            </h2>
            <p className="text-xs text-slate-300 leading-relaxed">
              Type any &ldquo;Why?&rdquo; question or click a detected glucose peak/dip. Your question is translated
              live into a <strong>SPARQL query</strong> executed against your Pellet-inferred OWL 2 Personal Health
              Knowledge Graph to trace exact meals, drugs, activity, and SWRL rules.
            </p>
          </div>

          <div className="flex items-center gap-1.5 bg-slate-900/90 p-1 rounded-xl border border-slate-700">
            <button
              type="button"
              onClick={() => setMode('chat')}
              className={`px-3.5 py-2 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer ${
                mode === 'chat' ? 'bg-cyan-500 text-slate-950 font-bold' : 'text-slate-300 hover:text-white'
              }`}
            >
              <Bot className="w-3.5 h-3.5" /> &ldquo;Why?&rdquo; Chatbot
            </button>
            <button
              type="button"
              onClick={() => setMode('sparql')}
              className={`px-3.5 py-2 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer ${
                mode === 'sparql' ? 'bg-cyan-500 text-slate-950 font-bold' : 'text-slate-300 hover:text-white'
              }`}
            >
              <Terminal className="w-3.5 h-3.5" /> Live SPARQL Playground
            </button>
          </div>
        </div>
      </div>

      {/* MODE 1: INTERACTIVE "WHY?" CHATBOT + CLICKABLE SPIKE/DIP EXPLORER */}
      {mode === 'chat' ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* LEFT SIDEBAR: DETECTED SPIKES/DIPS + QUICK PROMPTS */}
          <div className="lg:col-span-4 space-y-4">
            {/* Detected Glycemic Events */}
            <div className="bg-white border border-slate-200 rounded-2xl p-4 space-y-3 shadow-xs">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-[10px] font-mono uppercase text-teal-700 font-semibold">
                    PHKG Detected Events
                  </div>
                  <h3 className="text-sm font-bold text-slate-900">Click Any Peak or Dip to Explain</h3>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-1.5">
                <button
                  type="button"
                  onClick={() => setEventFilter('hyper')}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1 border cursor-pointer ${
                    eventFilter === 'hyper'
                      ? 'bg-rose-600 text-white border-rose-600'
                      : 'bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100'
                  }`}
                >
                  <TrendingUp className="w-3.5 h-3.5" />
                  Peaks ({eventsData?.hyper_peaks?.length || 0})
                </button>
                <button
                  type="button"
                  onClick={() => setEventFilter('hypo')}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold inline-flex items-center justify-center gap-1 border cursor-pointer ${
                    eventFilter === 'hypo'
                      ? 'bg-amber-500 text-white border-amber-500'
                      : 'bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100'
                  }`}
                >
                  <TrendingDown className="w-3.5 h-3.5" />
                  Lows ({eventsData?.hypo_dips?.length || 0})
                </button>
              </div>

              {eventsLoading ? (
                <div className="py-8 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
                  <Loader2 className="w-4 h-4 animate-spin text-teal-600" />
                  Querying OWL 2 PHKG via SPARQL...
                </div>
              ) : activeEvents.length > 0 ? (
                <div className="space-y-1.5 max-h-72 overflow-y-auto pr-1">
                  {activeEvents.map((ev) => (
                    <button
                      key={ev.obs_id}
                      type="button"
                      disabled={asking}
                      onClick={() =>
                        submitWhyQuestion(
                          ev.event_type === 'hyper'
                            ? `Why did my glucose spike to ${Math.round(ev.glucose)} mg/dL on ${ev.display_time} (${ev.window_hint})?`
                            : `Why did my glucose drop to ${Math.round(ev.glucose)} mg/dL on ${ev.display_time} (${ev.window_hint})?`,
                          ev.obs_id
                        )
                      }
                      className="w-full text-left p-2.5 rounded-xl border border-slate-200 hover:border-teal-500 hover:bg-teal-50/40 transition flex items-center justify-between gap-2 cursor-pointer disabled:opacity-60"
                    >
                      <div className="min-w-0">
                        <div className="text-xs font-bold text-slate-900 truncate">{ev.window_hint}</div>
                        <div className="text-[11px] text-slate-500 font-mono">
                          {ev.display_time} · {ev.obs_id}
                        </div>
                      </div>
                      <span
                        className={`px-2 py-1 rounded-lg font-mono text-xs font-bold shrink-0 ${
                          ev.event_type === 'hyper'
                            ? 'bg-rose-100 text-rose-800'
                            : 'bg-amber-100 text-amber-800'
                        }`}
                      >
                        {Math.round(ev.glucose)} mg/dL
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <div className="py-6 text-center text-xs text-slate-500 bg-slate-50 rounded-xl border border-slate-200">
                  No {eventFilter === 'hyper' ? 'hyperglycemic peaks (>180)' : 'hypoglycemic lows (<70)'} detected in PHKG!
                </div>
              )}
            </div>

            {/* Tailored Quick "Why?" Prompts */}
            <div className="bg-white border border-slate-200 rounded-2xl p-4 space-y-2.5 shadow-xs">
              <div className="text-[10px] font-mono uppercase text-indigo-700 font-semibold flex items-center gap-1">
                <HelpCircle className="w-3.5 h-3.5" /> Quick &ldquo;Why?&rdquo; Questions for {patientId}
              </div>
              <div className="space-y-1.5">
                {(eventsData?.suggested_questions || []).map((q, idx) => (
                  <button
                    key={idx}
                    type="button"
                    disabled={asking}
                    onClick={() => submitWhyQuestion(q, null)}
                    className="w-full text-left px-3 py-2 rounded-xl bg-slate-50 hover:bg-indigo-50 border border-slate-200 hover:border-indigo-300 text-xs text-slate-800 font-medium transition flex items-center justify-between gap-2 cursor-pointer disabled:opacity-60"
                  >
                    <span>{q}</span>
                    <ArrowRight className="w-3.5 h-3.5 text-indigo-500 shrink-0" />
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* RIGHT MAIN COLUMN: CHAT INPUT + LIVE SPARQL CAUSAL EXPLANATION CARDS */}
          <div className="lg:col-span-8 space-y-4">
            {/* Chatbot Prompt Bar */}
            <form
              onSubmit={handleFormSubmit}
              className="bg-white border-2 border-teal-500/40 rounded-2xl p-3 shadow-sm flex flex-wrap sm:flex-nowrap items-center gap-2"
            >
              <div className="w-9 h-9 rounded-xl bg-teal-50 text-teal-700 flex items-center justify-center shrink-0">
                <Bot className="w-5 h-5" />
              </div>
              <input
                type="text"
                value={questionInput}
                onChange={(e) => setQuestionInput(e.target.value)}
                placeholder='Ask anything... e.g., "Why did my glucose spike after lunch?" or "Why is Metformin blocked?"'
                className="flex-1 min-w-[200px] px-2 py-2 text-xs sm:text-sm text-slate-900 focus:outline-none"
              />
              <button
                type="submit"
                disabled={asking || !questionInput.trim()}
                className="px-4 py-2.5 rounded-xl bg-slate-900 hover:bg-teal-700 text-white text-xs font-bold inline-flex items-center gap-1.5 transition cursor-pointer disabled:opacity-50 shrink-0"
              >
                {asking ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" /> Running SPARQL...
                  </>
                ) : (
                  <>
                    <Send className="w-3.5 h-3.5" /> Ask &amp; Run SPARQL
                  </>
                )}
              </button>
            </form>

            {chatError && (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0" /> {chatError}
              </div>
            )}

            {/* Explanation Feed (Newest First) */}
            {messages.length === 0 && !asking ? (
              <div className="bg-white border border-slate-200 rounded-2xl p-10 text-center text-xs text-slate-500">
                {eventsLoading
                  ? 'Running initial SPARQL causal trace over your OWL 2 Knowledge Graph...'
                  : 'Ask a "Why?" question above or click any glucose peak/dip on the left to generate a live SPARQL proof.'}
              </div>
            ) : (
              <div className="space-y-4">
                {messages.map((msg) => {
                  const tableOpen = Boolean(openTables[msg.id]);
                  return (
                    <article
                      key={msg.id}
                      className="bg-white border border-slate-200 rounded-2xl overflow-hidden shadow-xs"
                    >
                      {/* Asked Question Header */}
                      <div className="px-5 py-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
                        <div className="text-xs font-bold text-slate-900 flex items-center gap-2">
                          <span className="px-2 py-0.5 rounded-md bg-teal-700 text-white text-[10px] font-mono uppercase">
                            WHY?
                          </span>
                          <span>{msg.question}</span>
                        </div>
                        <div className="flex items-center gap-2 text-[10px] font-mono text-slate-500">
                          <span className="px-2 py-0.5 rounded bg-emerald-50 border border-emerald-200 text-emerald-800">
                            SPARQL {msg.execution_ms} ms
                          </span>
                          <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200 text-slate-700">
                            {msg.row_count} RDF rows
                          </span>
                        </div>
                      </div>

                      <div className="p-5 space-y-4">
                        {/* Plain-Language Causal Answer */}
                        <div className="space-y-1.5">
                          <h3 className="text-base font-bold text-slate-900">{msg.headline}</h3>
                          <p className="text-xs sm:text-sm text-slate-700 leading-relaxed">{msg.answer}</p>
                        </div>

                        {/* Visual Causal Proof Chain */}
                        {msg.causal_chain?.length > 0 && (
                          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                            <div className="text-[10px] font-mono uppercase text-slate-500 font-semibold">
                              Knowledge Graph Causal Proof Chain
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                              {msg.causal_chain.map((step, idx) => (
                                <React.Fragment key={idx}>
                                  <div className="px-3 py-2 rounded-xl bg-white border border-teal-200 shadow-2xs">
                                    <div className="text-[9px] font-mono uppercase text-teal-700 font-semibold">
                                      {step.role}
                                    </div>
                                    <div className="text-xs font-bold text-slate-900">{step.node}</div>
                                    <div className="text-[10px] text-slate-500">{step.detail}</div>
                                  </div>
                                  {idx < msg.causal_chain.length - 1 && (
                                    <ArrowRight className="w-4 h-4 text-teal-600 shrink-0" />
                                  )}
                                </React.Fragment>
                              ))}
                            </div>
                          </div>
                        )}

                        {/* Causal Factor Attribution Bars */}
                        {msg.factors?.length > 0 && (
                          <div className="space-y-2">
                            <div className="text-[10px] font-mono uppercase text-slate-500 font-semibold">
                              Root-Cause Factor Attribution (From PHKG)
                            </div>
                            <div className="space-y-2">
                              {msg.factors.map((f, fi) => (
                                <div key={fi} className="p-3 rounded-xl bg-slate-50/80 border border-slate-200 space-y-1">
                                  <div className="flex items-center justify-between gap-2 text-xs">
                                    <span className="font-bold text-slate-900 flex items-center gap-1.5">
                                      {f.severity === 'critical' ? (
                                        <ShieldAlert className="w-3.5 h-3.5 text-rose-600 shrink-0" />
                                      ) : f.severity === 'warning' ? (
                                        <Flame className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                                      ) : (
                                        <Sparkles className="w-3.5 h-3.5 text-teal-600 shrink-0" />
                                      )}
                                      {f.factor}
                                    </span>
                                    <span className="font-mono font-bold text-slate-700 shrink-0">
                                      {f.impact_pct}% weight
                                    </span>
                                  </div>
                                  <div className="w-full h-1.5 rounded-full bg-slate-200 overflow-hidden">
                                    <div
                                      className={`h-full rounded-full ${
                                        f.severity === 'critical'
                                          ? 'bg-rose-500'
                                          : f.severity === 'warning'
                                          ? 'bg-amber-500'
                                          : 'bg-teal-500'
                                      }`}
                                      style={{ width: `${Math.min(100, Math.max(8, f.impact_pct))}%` }}
                                    />
                                  </div>
                                  <div className="text-[11px] text-slate-600">{f.evidence}</div>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {/* SWRL Rules Fired + Counterfactual What-If Link */}
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap gap-1.5">
                            {(msg.swrl_rules_triggered || []).map((r, ri) => (
                              <span
                                key={ri}
                                className="px-2 py-0.5 rounded-md bg-indigo-50 border border-indigo-200 text-indigo-800 text-[10px] font-mono"
                              >
                                {r}
                              </span>
                            ))}
                          </div>
                          {msg.what_if_meal_id && onSimulateMeal && (
                            <button
                              type="button"
                              onClick={() => onSimulateMeal(msg.what_if_meal_id)}
                              className="px-3 py-1.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold inline-flex items-center gap-1.5 transition cursor-pointer"
                            >
                              Simulate Avoiding This Spike ({msg.what_if_meal_id}) <ArrowRight className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>

                        {/* LIVE GENERATED SPARQL QUERY CODE BLOCK (ALWAYS VISIBLE!) */}
                        <div className="rounded-xl overflow-hidden border border-slate-800 bg-[#040c1a]">
                          <div className="px-3.5 py-2 bg-slate-900/95 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
                            <div className="text-[10px] font-mono uppercase tracking-wider text-cyan-300 flex items-center gap-1.5">
                              <Code2 className="w-3.5 h-3.5" />
                              Live Translated SPARQL Query Executed on OWL 2 PHKG
                            </div>
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => handleCopySparql(msg.id, msg.sparql_query)}
                                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[10px] font-mono inline-flex items-center gap-1 cursor-pointer"
                              >
                                {copiedId === msg.id ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                                {copiedId === msg.id ? 'Copied' : 'Copy'}
                              </button>
                              <button
                                type="button"
                                onClick={() => openInPlayground(msg.sparql_query)}
                                className="px-2 py-1 rounded bg-cyan-500/20 hover:bg-cyan-500/30 border border-cyan-400/40 text-cyan-200 text-[10px] font-mono inline-flex items-center gap-1 cursor-pointer"
                              >
                                <Play className="w-3 h-3" /> Edit &amp; Re-Run
                              </button>
                            </div>
                          </div>
                          <pre className="p-3.5 text-[11px] font-mono text-cyan-100/95 overflow-x-auto leading-relaxed max-h-60">
                            {msg.sparql_query}
                          </pre>

                          {/* Expandable Live RDF Result Rows */}
                          <div className="border-t border-slate-800 bg-slate-950/90">
                            <button
                              type="button"
                              onClick={() =>
                                setOpenTables((prev) => ({ ...prev, [msg.id]: !prev[msg.id] }))
                              }
                              className="w-full px-3.5 py-2 text-left text-[11px] font-mono text-slate-300 hover:text-white flex items-center justify-between cursor-pointer"
                            >
                              <span className="inline-flex items-center gap-1.5">
                                <Database className="w-3.5 h-3.5 text-emerald-400" />
                                Matched RDF Knowledge Graph Bindings ({msg.row_count} rows · {msg.execution_ms} ms)
                              </span>
                              {tableOpen ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                            </button>

                            {tableOpen && msg.rows?.length > 0 && (
                              <div className="overflow-x-auto max-h-60 border-t border-slate-800 bg-white text-slate-900">
                                <table className="w-full text-[11px] text-left border-collapse font-mono">
                                  <thead>
                                    <tr className="bg-slate-100 border-b border-slate-200 text-[10px] uppercase text-slate-600">
                                      {(msg.columns || []).map((c) => (
                                        <th key={c} className="px-3 py-1.5">
                                          ?{c}
                                        </th>
                                      ))}
                                    </tr>
                                  </thead>
                                  <tbody className="divide-y divide-slate-100">
                                    {msg.rows.map((r, ri) => (
                                      <tr key={ri} className="hover:bg-slate-50">
                                        {(msg.columns || []).map((c) => (
                                          <td key={c} className="px-3 py-1.5 whitespace-nowrap">
                                            {String(r[c] ?? '')}
                                          </td>
                                        ))}
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            )}
                          </div>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      ) : (
        /* MODE 2: LIVE PATIENT-SCOPED SPARQL PLAYGROUND */
        <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-4 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-[10px] font-mono uppercase text-cyan-700 font-semibold">
                Read-Only Patient-Scoped SPARQL 1.1 Endpoint · RBAC Isolated
              </div>
              <h3 className="text-base font-bold text-slate-900">
                Live SPARQL Query Playground ({patientId})
              </h3>
            </div>
            <button
              type="button"
              onClick={() => executePlaygroundSparql()}
              disabled={sparqlRunning}
              className="px-4 py-2 rounded-xl bg-teal-700 hover:bg-teal-800 text-white text-xs font-bold inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-60"
            >
              {sparqlRunning ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
              Execute Live SPARQL
            </button>
          </div>

          <textarea
            rows={12}
            value={sparqlText}
            onChange={(e) => setSparqlText(e.target.value)}
            spellCheck={false}
            className="w-full p-4 rounded-xl bg-[#040c1a] text-cyan-100 font-mono text-xs border border-slate-800 focus:outline-none focus:ring-2 focus:ring-cyan-500"
          />

          {sparqlError && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-mono">
              {sparqlError}
            </div>
          )}

          {sparqlResult && (
            <div className="space-y-2">
              <div className="text-xs font-mono text-slate-600 flex items-center justify-between">
                <span>
                  Returned <strong>{sparqlResult.row_count}</strong> rows in{' '}
                  <strong>{sparqlResult.execution_ms} ms</strong> from{' '}
                  <code className="text-teal-700">{sparqlResult.graph_uri}</code>
                </span>
              </div>
              <div className="overflow-x-auto max-h-80 border border-slate-200 rounded-xl">
                <table className="w-full text-xs text-left border-collapse font-mono">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-600">
                      {(sparqlResult.columns || []).map((c) => (
                        <th key={c} className="px-3 py-2">
                          ?{c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(sparqlResult.rows || []).map((r, ri) => (
                      <tr key={ri} className="hover:bg-teal-50/40">
                        {(sparqlResult.columns || []).map((c) => (
                          <td key={c} className="px-3 py-2 whitespace-nowrap">
                            {String(r[c] ?? '')}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
