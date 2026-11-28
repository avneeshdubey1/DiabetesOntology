import React, { useEffect, useState } from 'react';
import {
  Activity,
  ArrowRight,
  Lock,
  ShieldCheck,
  Stethoscope,
  User,
  UserPlus,
} from 'lucide-react';
import { api, setSession } from '../api';

export default function LoginView({ onAuthenticated }) {
  const [mode, setMode] = useState('login'); // 'login' | 'register'
  const [username, setUsername] = useState('doctor');
  const [password, setPassword] = useState('doctor123');
  const [regId, setRegId] = useState('P_New01');
  const [regName, setRegName] = useState('');
  const [regPassword, setRegPassword] = useState('patient123');
  const [demoData, setDemoData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    api.demoAccounts().then(setDemoData).catch(() => {});
  }, []);

  async function handleLogin(u = username, p = password) {
    setError('');
    setLoading(true);
    try {
      const res = await api.login(u, p);
      setSession(res.access_token, res.user);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err.message || 'Sign in failed');
    } finally {
      setLoading(false);
    }
  }

  async function handleRegister(e) {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await api.registerPatient({
        patient_id: regId.trim(),
        full_name: regName.trim() || `Patient ${regId.trim()}`,
        password: regPassword,
      });
      setSession(res.access_token, res.user);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err.message || 'Registration failed');
    } finally {
      setLoading(false);
    }
  }

  const riskBadge = (risk) => {
    if (risk === 'critical') return 'bg-rose-100 text-rose-700 border-rose-200';
    if (risk === 'moderate') return 'bg-amber-100 text-amber-700 border-amber-200';
    return 'bg-emerald-100 text-emerald-700 border-emerald-200';
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-950 via-slate-900 to-teal-950 text-slate-100 flex items-center justify-center p-4 md:p-8">
      <div className="w-full max-w-6xl grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
        {/* Left Clinical Platform Overview */}
        <div className="lg:col-span-5 bg-white/5 backdrop-blur-xl border border-white/10 rounded-2xl p-7 flex flex-col justify-between">
          <div>
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-teal-500/15 border border-teal-400/30 text-teal-300 text-xs font-mono uppercase tracking-wider mb-5">
              <Activity className="w-3.5 h-3.5" />
              Neuro-Symbolic DIKW Digital Twin v2.0
            </div>
            <h1 className="text-3xl font-bold tracking-tight text-white leading-tight mb-3">
              Diabetes Ontology &amp; Virtual Patient Platform
            </h1>
            <p className="text-slate-300 text-sm leading-relaxed mb-6">
              Role-based clinical intelligence coupling HL7 FHIR R5 standardization, OWL 2 Personal
              Health Knowledge Graphs, Pellet SWRL safety guardrails, and an online self-calibrating
              predictive Digital Twin.
            </p>

            <div className="space-y-3">
              <div className="flex items-start gap-3 p-3.5 rounded-xl bg-white/5 border border-white/10">
                <div className="p-2 rounded-lg bg-teal-500/20 text-teal-300">
                  <Stethoscope className="w-4 h-4" />
                </div>
                <div>
                  <div className="text-sm font-semibold text-white">Doctor Clinical Workbench</div>
                  <div className="text-xs text-slate-400 mt-0.5">
                    Multi-patient risk triage, 24h AGP analytics, interactive PHKG &amp; Comorbidity Sandbox,
                    calibration benchmarks, bulk uploads, and FHIR/OWL exports.
                  </div>
                </div>
              </div>

              <div className="flex items-start gap-3 p-3.5 rounded-xl bg-white/5 border border-white/10">
                <div className="p-2 rounded-lg bg-sky-500/20 text-sky-300">
                  <User className="w-4 h-4" />
                </div>
                <div>
                  <div className="text-sm font-semibold text-white">Personalized Patient Portal &amp; Virtual Patient</div>
                  <div className="text-xs text-slate-400 mt-0.5">
                    Interactive anatomical Virtual Patient body model synced to live CGM &amp; labs,
                    self-service CSV/Excel upload running the full DIKW pipeline, and What-If meal/walk simulator.
                  </div>
                </div>
              </div>

              <div className="flex items-start gap-3 p-3.5 rounded-xl bg-white/5 border border-white/10">
                <div className="p-2 rounded-lg bg-emerald-500/20 text-emerald-300">
                  <ShieldCheck className="w-4 h-4" />
                </div>
                <div>
                  <div className="text-sm font-semibold text-white">Strict RBAC &amp; Zero Hardcoding</div>
                  <div className="text-xs text-slate-400 mt-0.5">
                    Signed bearer-token isolation ensures patients access only their own twin while any
                    uploaded CGM dataset dynamically runs Layers 1–4B.
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="mt-6 pt-4 border-t border-white/10 flex items-center justify-between text-xs font-mono text-slate-400">
            <span>HL7 FHIR R5 · OWL 2 DL · Pellet SWRL</span>
            <span>{demoData?.patients?.length ?? 0} Active Twins</span>
          </div>
        </div>

        {/* Right Sign In + Quick RBAC Switcher */}
        <div className="lg:col-span-7 bg-white text-slate-900 rounded-2xl shadow-2xl p-7 flex flex-col justify-between">
          <div>
            <div className="flex items-center gap-2 border-b border-slate-200 pb-4 mb-5">
              <button
                type="button"
                onClick={() => { setMode('login'); setError(''); }}
                className={`px-4 py-2 rounded-lg text-sm font-semibold transition ${
                  mode === 'login'
                    ? 'bg-slate-900 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                Sign In (Doctor / Patient)
              </button>
              <button
                type="button"
                onClick={() => { setMode('register'); setError(''); }}
                className={`px-4 py-2 rounded-lg text-sm font-semibold inline-flex items-center gap-1.5 transition ${
                  mode === 'register'
                    ? 'bg-teal-700 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                <UserPlus className="w-4 h-4" />
                New Patient Account
              </button>
            </div>

            {error && (
              <div className="mb-4 p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-sm">
                {error}
              </div>
            )}

            {mode === 'login' ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleLogin();
                }}
                className="space-y-4"
              >
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
                      Username / Patient ID
                    </label>
                    <input
                      type="text"
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      placeholder="doctor or p_001"
                      className="w-full px-3.5 py-2.5 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
                      required
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
                      Password
                    </label>
                    <input
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="••••••••"
                      className="w-full px-3.5 py-2.5 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
                      required
                    />
                  </div>
                </div>
                <button
                  type="submit"
                  disabled={loading}
                  className="w-full py-2.5 px-4 rounded-lg bg-teal-700 hover:bg-teal-800 text-white font-semibold text-sm inline-flex items-center justify-center gap-2 transition disabled:opacity-60 cursor-pointer"
                >
                  <Lock className="w-4 h-4" />
                  {loading ? 'Authenticating...' : 'Sign In to Platform'}
                  <ArrowRight className="w-4 h-4" />
                </button>
              </form>
            ) : (
              <form onSubmit={handleRegister} className="space-y-4">
                <p className="text-xs text-slate-600">
                  Create a fresh patient account, then upload your own CGM CSV or Excel file directly
                  from your Patient Portal to run the full 4-layer DIKW pipeline and generate your Virtual Patient.
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
                      Patient ID
                    </label>
                    <input
                      type="text"
                      value={regId}
                      onChange={(e) => setRegId(e.target.value)}
                      placeholder="P_011"
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                      required
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
                      Display Name
                    </label>
                    <input
                      type="text"
                      value={regName}
                      onChange={(e) => setRegName(e.target.value)}
                      placeholder="Alex Morgan"
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
                      Password
                    </label>
                    <input
                      type="password"
                      value={regPassword}
                      onChange={(e) => setRegPassword(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                      required
                    />
                  </div>
                </div>
                <button
                  type="submit"
                  disabled={loading}
                  className="w-full py-2.5 px-4 rounded-lg bg-teal-700 hover:bg-teal-800 text-white font-semibold text-sm inline-flex items-center justify-center gap-2 transition cursor-pointer"
                >
                  <UserPlus className="w-4 h-4" />
                  {loading ? 'Creating Account...' : 'Create Patient Account & Open Portal'}
                </button>
              </form>
            )}

            {/* Dynamic Quick-Access RBAC Demo Cards */}
            <div className="mt-6 pt-5 border-t border-slate-200">
              <div className="flex items-center justify-between mb-3">
                <span className="text-xs font-mono uppercase tracking-wider text-slate-500 font-semibold">
                  Quick RBAC Portal Launch
                </span>
                <span className="text-[11px] font-mono text-slate-400">
                  Doctor: doctor/doctor123 · Patient: p_00x/patient123
                </span>
              </div>

              {/* Doctor 1-click button */}
              <button
                type="button"
                onClick={() => handleLogin('doctor', 'doctor123')}
                disabled={loading}
                className="w-full mb-3 p-3 rounded-xl border-2 border-teal-600/30 bg-teal-50/70 hover:bg-teal-50 hover:border-teal-600 transition text-left flex items-center justify-between cursor-pointer"
              >
                <div className="flex items-center gap-3">
                  <div className="w-9 h-9 rounded-lg bg-teal-700 text-white flex items-center justify-center">
                    <Stethoscope className="w-4 h-4" />
                  </div>
                  <div>
                    <div className="text-sm font-bold text-slate-900">
                      {demoData?.doctor?.display_name || 'Dr. Elena Vance, MD'}
                    </div>
                    <div className="text-xs text-slate-600">
                      Doctor Role · Full Cohort Triage, PHKG Sandbox, Calibration &amp; Bulk Upload
                    </div>
                  </div>
                </div>
                <span className="px-2.5 py-1 rounded-md bg-teal-700 text-white text-xs font-semibold shrink-0 ml-2">
                  Enter as Doctor
                </span>
              </button>

              {/* Dynamic Patient Cohort Cards */}
              <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-2">
                Patient Portals (Strictly Scoped to Individual Digital Twin)
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-56 overflow-y-auto pr-1">
                {(demoData?.patients || []).map((pt) => (
                  <button
                    key={pt.patient_id}
                    type="button"
                    disabled={loading}
                    onClick={() => handleLogin(pt.username, demoData?.patient_hint_password || 'patient123')}
                    className="p-2.5 rounded-lg border border-slate-200 hover:border-sky-500 hover:bg-sky-50/50 transition text-left cursor-pointer"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-xs font-bold text-slate-900">{pt.label}</span>
                      <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded border uppercase ${riskBadge(pt.risk_level)}`}>
                        {pt.risk_level}
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-500 truncate mt-0.5">{pt.summary}</div>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
