import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Droplets,
  Eye,
  Footprints,
  HeartPulse,
  Power,
  Radio,
  RotateCcw,
  Scan,
  ShieldAlert,
  Sparkles,
  Thermometer,
  Wind,
  ZoomIn,
} from 'lucide-react';

const STATUS_STYLE = {
  healthy: {
    color: '#10b981',
    glow: 'rgba(16, 185, 129, 0.55)',
    badge: 'bg-emerald-500/15 text-emerald-300 border-emerald-400/35',
    label: 'Optimal',
  },
  warning: {
    color: '#f59e0b',
    glow: 'rgba(245, 158, 11, 0.6)',
    badge: 'bg-amber-500/15 text-amber-300 border-amber-400/35',
    label: 'Monitor',
  },
  critical: {
    color: '#f43f5e',
    glow: 'rgba(244, 63, 94, 0.75)',
    badge: 'bg-rose-500/20 text-rose-200 border-rose-400/50',
    label: 'SWRL Alert',
  },
};

// Precision-aligned anatomical percentages (x%, y%) calibrated directly to male & female 3:4 renders
const ANATOMY_COORDS = {
  male: {
    image: '/anatomy/male_hologram.jpg',
    cgm_patch: { x: 69.2, y: 36.2 },
    organs: {
      brain: { x: 50.0, y: 8.8 },
      heart: { x: 52.5, y: 31.2 },
      lungs: { x: 43.2, y: 30.0 },
      liver: { x: 45.2, y: 38.8 },
      pancreas: { x: 51.0, y: 42.6 },
      kidneys: { x: 45.0, y: 46.2 },
      gi: { x: 50.4, y: 50.8 },
      muscle: { x: 43.2, y: 73.5 },
    },
  },
  female: {
    image: '/anatomy/female_hologram.jpg',
    cgm_patch: { x: 72.0, y: 44.5 },
    organs: {
      brain: { x: 50.0, y: 9.8 },
      heart: { x: 52.8, y: 39.2 },
      lungs: { x: 42.2, y: 37.5 },
      liver: { x: 44.2, y: 47.8 },
      pancreas: { x: 50.5, y: 54.0 },
      kidneys: { x: 43.2, y: 55.2 },
      gi: { x: 50.0, y: 63.0 },
      muscle: { x: 40.2, y: 84.5 },
    },
  },
};

const ORGAN_ORDER = ['brain', 'heart', 'lungs', 'liver', 'pancreas', 'kidneys', 'gi', 'muscle'];

const ORGAN_SHORT = {
  brain: 'Brain / CNS',
  heart: 'Heart & Vascular',
  lungs: 'Lungs / SpO₂',
  liver: 'Liver',
  pancreas: 'Pancreas',
  kidneys: 'Kidneys',
  gi: 'GI Tract',
  muscle: 'Skeletal Muscle',
};

export default function VirtualPatientModel({
  virtualPatient,
  profile,
  activeDrugs = [],
  simulationPreview = null,
  compact = false,
}) {
  const [selectedOrgan, setSelectedOrgan] = useState('pancreas');
  const [cgmActive, setCgmActive] = useState(false);
  const [viewMode, setViewMode] = useState('hologram'); // 'hologram' | 'thermal'
  const [showHud, setShowHud] = useState(true);
  const [showScan, setShowScan] = useState(true);
  const [zoomToOrgan, setZoomToOrgan] = useState(false);
  const [tilt, setTilt] = useState({ rx: 0, ry: 0 });

  if (!virtualPatient) return null;

  const { organs, glycemic_pulse: pulse, phenotype, health_score: score } = virtualPatient;
  const isFemale = String(phenotype?.sex || '').toUpperCase().startsWith('F');
  const rig = isFemale ? ANATOMY_COORDS.female : ANATOMY_COORDS.male;

  // Core vitals (Body Temperature & Oxygen Saturation SpO2) with safe fallback
  const rawTempC = Number(virtualPatient.vitals?.body_temp_c ?? profile?.Body_Temperature_C ?? 36.8);
  const bodyTempC = Number.isFinite(rawTempC) ? rawTempC : 36.8;
  const bodyTempF = Number(virtualPatient.vitals?.body_temp_f ?? (bodyTempC * 9) / 5 + 32);
  const tempStatus =
    virtualPatient.vitals?.body_temp_status ||
    (bodyTempC >= 38.0 || bodyTempC < 35.5
      ? 'critical'
      : bodyTempC >= 37.3 || bodyTempC < 36.1
      ? 'warning'
      : 'healthy');
  const tempLabel =
    virtualPatient.vitals?.body_temp_label ||
    (bodyTempC >= 38.0
      ? 'Fever'
      : bodyTempC < 35.5
      ? 'Hypothermia'
      : bodyTempC >= 37.3
      ? 'Low-Grade'
      : bodyTempC < 36.1
      ? 'Cool'
      : 'Afebrile');

  const rawSpo2 = Number(virtualPatient.vitals?.spo2_pct ?? profile?.SpO2_pct ?? 98.0);
  const spo2Pct = Number.isFinite(rawSpo2) ? rawSpo2 : 98.0;
  const spo2Status =
    virtualPatient.vitals?.spo2_status ||
    (spo2Pct < 92 ? 'critical' : spo2Pct < 95 ? 'warning' : 'healthy');
  const spo2Label =
    virtualPatient.vitals?.spo2_label ||
    (spo2Pct < 92 ? 'Hypoxemia' : spo2Pct < 95 ? 'Borderline' : 'Normal');

  const tempStyle = STATUS_STYLE[tempStatus] || STATUS_STYLE.healthy;
  const spo2Style = STATUS_STYLE[spo2Status] || STATUS_STYLE.healthy;
  const availableOrgans = ORGAN_ORDER.filter((k) => Boolean(organs[k]));

  // Live simulation override when What-If sliders are active
  const displayGlucose = simulationPreview?.simulatedPeak ?? pulse.current_glucose;
  const isSimulating = Boolean(simulationPreview);
  const simWalkSteps = simulationPreview?.walkSteps ?? 0;

  let auraColor = '#334155';
  let auraBadge = 'bg-slate-800/80 text-slate-300 border-slate-600/60';
  let auraLabel = 'CGM Standby';
  if (cgmActive) {
    auraColor = '#06b6d4';
    auraBadge = 'bg-emerald-500/20 text-emerald-300 border-emerald-400/40';
    auraLabel = 'Euglycemic Target';
    if (displayGlucose < 70) {
      auraColor = '#f59e0b';
      auraBadge = 'bg-amber-500/20 text-amber-200 border-amber-400/40';
      auraLabel = 'Hypoglycemia Risk';
    } else if (displayGlucose > pulse.target_max) {
      auraColor = '#f43f5e';
      auraBadge = 'bg-rose-500/20 text-rose-200 border-rose-400/45';
      auraLabel = 'Hyperglycemic Excursion';
    }
  }

  const activeOrg = organs[selectedOrgan] || organs.pancreas;
  const activeStyle = STATUS_STYLE[activeOrg.status] || STATUS_STYLE.healthy;
  const selCoord = rig.organs[selectedOrgan] || rig.organs.pancreas;

  // Compute zoom transform centered directly on the selected anatomical organ
  const stageTransform = zoomToOrgan
    ? `scale(1.62) translate(${(50 - selCoord.x) * 0.58}%, ${(50 - selCoord.y) * 0.58}%)`
    : `perspective(1000px) rotateX(${tilt.rx}deg) rotateY(${tilt.ry}deg)`;

  function handleMouseMove(e) {
    if (zoomToOrgan) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const nx = (e.clientX - rect.left) / rect.width - 0.5;
    const ny = (e.clientY - rect.top) / rect.height - 0.5;
    setTilt({ rx: -(ny * 6), ry: nx * 8 });
  }

  function handleMouseLeave() {
    setTilt({ rx: 0, ry: 0 });
  }

  // Count critical & warning organ systems for top summary
  const criticalCount = availableOrgans.filter((k) => organs[k]?.status === 'critical').length;
  const warningCount = availableOrgans.filter((k) => organs[k]?.status === 'warning').length;

  return (
    <div className="bg-[#020817] text-slate-100 rounded-2xl border border-cyan-500/25 shadow-2xl overflow-hidden">
      {/* Holographic Command Header */}
      <div className="px-5 py-3.5 border-b border-cyan-500/20 bg-gradient-to-r from-[#020817] via-slate-900/95 to-cyan-950/50 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-cyan-500/15 border border-cyan-400/40 flex items-center justify-center text-cyan-300 shadow-[0_0_15px_rgba(6,182,212,0.25)]">
            <Cpu className="w-4 h-4" />
          </div>
          <div>
            <div className="text-[10px] font-mono uppercase tracking-[0.14em] text-cyan-300 flex items-center gap-2">
              <span>Holographic Anatomical Digital Twin</span>
              <span className="text-slate-500">·</span>
              <span>{virtualPatient.patient_id}</span>
              {isSimulating && (
                <span className="px-2 py-0.5 rounded-full bg-sky-500/25 border border-sky-400/50 text-sky-200">
                  WHAT-IF LIVE
                </span>
              )}
            </div>
            <div className="text-sm font-semibold text-white mt-0.5">
              {phenotype.age}y {isFemale ? 'Female' : 'Male'} · BMI {phenotype.bmi} kg/m² · Sensitivity:{' '}
              <span className="text-cyan-300">{String(phenotype.insulin_sensitivity).replace('_', ' ')}</span>
            </div>
          </div>
        </div>

        {/* Interactive Viewport Controls */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setViewMode((v) => (v === 'hologram' ? 'thermal' : 'hologram'))}
            className={`px-2.5 py-1.5 rounded-lg text-[11px] font-mono border inline-flex items-center gap-1.5 transition cursor-pointer ${
              viewMode === 'thermal'
                ? 'bg-amber-500/20 border-amber-400/50 text-amber-200'
                : 'bg-slate-900/80 border-slate-700 text-slate-300 hover:border-cyan-400/50'
            }`}
          >
            <Eye className="w-3.5 h-3.5" />
            {viewMode === 'thermal' ? 'Thermal Bio-Mode' : 'Cyan Hologram'}
          </button>

          <button
            type="button"
            onClick={() => setZoomToOrgan((z) => !z)}
            className={`px-2.5 py-1.5 rounded-lg text-[11px] font-mono border inline-flex items-center gap-1.5 transition cursor-pointer ${
              zoomToOrgan
                ? 'bg-cyan-500/25 border-cyan-400 text-cyan-200'
                : 'bg-slate-900/80 border-slate-700 text-slate-300 hover:border-cyan-400/50'
            }`}
          >
            {zoomToOrgan ? <RotateCcw className="w-3.5 h-3.5" /> : <ZoomIn className="w-3.5 h-3.5" />}
            {zoomToOrgan ? 'Reset Zoom' : 'Focus Organ'}
          </button>

          <button
            type="button"
            onClick={() => setShowHud((h) => !h)}
            className={`px-2.5 py-1.5 rounded-lg text-[11px] font-mono border inline-flex items-center gap-1.5 transition cursor-pointer ${
              showHud
                ? 'bg-cyan-500/15 border-cyan-500/40 text-cyan-200'
                : 'bg-slate-900/80 border-slate-700 text-slate-400'
            }`}
          >
            <Radio className="w-3.5 h-3.5" /> HUD
          </button>

          <button
            type="button"
            onClick={() => setShowScan((s) => !s)}
            className={`px-2.5 py-1.5 rounded-lg text-[11px] font-mono border inline-flex items-center gap-1.5 transition cursor-pointer ${
              showScan
                ? 'bg-cyan-500/15 border-cyan-500/40 text-cyan-200'
                : 'bg-slate-900/80 border-slate-700 text-slate-400'
            }`}
          >
            <Scan className="w-3.5 h-3.5" /> Scan
          </button>

          <div className="px-3 py-1 rounded-xl bg-slate-950 border border-cyan-500/30 text-right">
            <div className="text-[9px] font-mono uppercase tracking-wider text-slate-400">Twin Score</div>
            <div className="text-base font-bold font-mono leading-tight text-emerald-400">
              {score}
              <span className="text-[11px] text-slate-500">/100</span>
            </div>
          </div>
        </div>
      </div>

      {/* Main Split: Holographic 3D Anatomy Stage (Left) + Clinical Telemetry Panel (Right) */}
      <div className={`grid grid-cols-1 ${compact ? 'xl:grid-cols-12' : 'lg:grid-cols-12'}`}>
        {/* LEFT: Photorealistic Holographic Anatomical Viewport */}
        <div
          onMouseMove={handleMouseMove}
          onMouseLeave={handleMouseLeave}
          className={`${compact ? 'xl:col-span-7' : 'lg:col-span-7'} relative min-h-[520px] sm:min-h-[580px] bg-[#020817] flex items-center justify-center overflow-hidden select-none`}
        >
          {/* Ambient Biomedical Radial Glow & Perspective Grid Floor */}
          <div
            className="pointer-events-none absolute inset-0 opacity-60 transition-colors duration-700"
            style={{
              background: `radial-gradient(circle at 50% 48%, ${auraColor}24 0%, rgba(2,8,23,0.1) 52%, #020817 85%)`,
            }}
          />
          <div
            className="pointer-events-none absolute inset-x-0 bottom-0 h-28 opacity-35"
            style={{
              backgroundImage:
                'linear-gradient(rgba(34,211,238,0.22) 1px, transparent 1px), linear-gradient(90deg, rgba(34,211,238,0.22) 1px, transparent 1px)',
              backgroundSize: '28px 28px',
              transform: 'perspective(320px) rotateX(68deg)',
              transformOrigin: 'bottom center',
            }}
          />

          {/* Holographic Bio-Scan Laser Line */}
          {showScan && (
            <div className="pointer-events-none absolute inset-x-0 top-0 h-16 z-20 animate-bioscan">
              <div className="h-[2px] w-full bg-gradient-to-r from-transparent via-cyan-300 to-transparent shadow-[0_0_18px_rgba(34,211,238,0.95)]" />
              <div className="h-14 w-full bg-gradient-to-b from-cyan-400/18 to-transparent" />
            </div>
          )}

          {/* Centered 3:4 Anatomical Image + Precision Organ Pin Overlay Container */}
          <div
            className="relative w-full max-w-[420px] aspect-[3/4] transition-transform duration-500 ease-out"
            style={{ transform: stageTransform }}
          >
            {/* Photorealistic Translucent Hologram Image */}
            <img
              src={rig.image}
              alt={`${isFemale ? 'Female' : 'Male'} Holographic Medical Anatomy`}
              draggable={false}
              className="w-full h-full object-contain rounded-xl transition-all duration-500"
              style={{
                filter:
                  viewMode === 'thermal'
                    ? 'hue-rotate(155deg) saturate(1.65) contrast(1.18) brightness(1.05)'
                    : 'contrast(1.06) brightness(1.04)',
                maskImage: 'radial-gradient(ellipse 88% 92% at 50% 50%, black 72%, transparent 100%)',
                WebkitMaskImage: 'radial-gradient(ellipse 88% 92% at 50% 50%, black 72%, transparent 100%)',
              }}
            />

            {/* Skeletal Muscle Walk Boost Holographic Halo */}
            {simWalkSteps > 0 && (
              <div
                className="pointer-events-none absolute rounded-full blur-2xl opacity-55 transition-opacity"
                style={{
                  left: '28%',
                  top: '68%',
                  width: '44%',
                  height: '24%',
                  background: 'radial-gradient(circle, rgba(56,189,248,0.65), transparent 70%)',
                }}
              />
            )}

            {/* SVG Holographic Connector Lines (Only stream when CGM Sensor is clicked ON) */}
            <svg
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              className="pointer-events-none absolute inset-0 w-full h-full z-10"
            >
              {/* Animated energy arc from Arm CGM Patch to Upper-Right CGM HUD */}
              {cgmActive && showHud && !zoomToOrgan && (
                <path
                  d={`M ${rig.cgm_patch.x} ${rig.cgm_patch.y} Q 84 ${rig.cgm_patch.y - 6} 96 18`}
                  fill="none"
                  stroke="#22d3ee"
                  strokeWidth="0.48"
                  strokeOpacity="0.9"
                  className="animate-glucose-flow"
                />
              )}

              {/* Subtle Vascular Energy Flow connecting Heart -> Pancreas -> Kidneys when CGM is active */}
              {cgmActive && (
                <path
                  d={`M ${rig.organs.heart.x} ${rig.organs.heart.y} L ${rig.organs.pancreas.x} ${rig.organs.pancreas.y} L ${rig.organs.kidneys.x} ${rig.organs.kidneys.y}`}
                  fill="none"
                  stroke={auraColor}
                  strokeWidth="0.45"
                  strokeOpacity="0.6"
                  className="animate-glucose-flow"
                />
              )}
            </svg>

            {/* Clickable Arm CGM Sensor Patch Button (Toggles CGM Telemetry ON / OFF) */}
            <button
              type="button"
              onClick={() => setCgmActive((on) => !on)}
              title={cgmActive ? 'Arm CGM Active — Click to turn OFF' : 'Arm CGM Standby — Click to turn ON'}
              style={{ left: `${rig.cgm_patch.x}%`, top: `${rig.cgm_patch.y}%` }}
              className="absolute -translate-x-1/2 -translate-y-1/2 z-30 group cursor-pointer focus:outline-none"
            >
              {/* Pulsing wireless ring when active, subtle beacon when standby */}
              <span
                className={`absolute inset-0 -m-3 rounded-full border-2 animate-pulse-ring ${
                  cgmActive ? 'border-cyan-400' : 'border-sky-300/60'
                }`}
              />
              <span
                className={`relative flex items-center justify-center w-6 h-6 rounded-full border-2 transition-all duration-200 group-hover:scale-115 ${
                  cgmActive
                    ? 'bg-cyan-400 border-white text-slate-950 shadow-[0_0_22px_rgba(34,211,238,0.95)]'
                    : 'bg-slate-900/90 border-cyan-400/70 text-cyan-300 shadow-[0_0_12px_rgba(34,211,238,0.35)]'
                }`}
              >
                <Power className="w-3 h-3" />
              </span>
              <span
                className={`pointer-events-none absolute left-1/2 -translate-x-1/2 -top-8 whitespace-nowrap px-2 py-0.5 rounded-md text-[10px] font-mono font-semibold border backdrop-blur-md transition-opacity ${
                  cgmActive
                    ? 'opacity-0 group-hover:opacity-100 bg-cyan-950/95 border-cyan-400 text-cyan-200'
                    : 'opacity-100 bg-slate-950/90 border-cyan-500/60 text-cyan-300 shadow-lg'
                }`}
              >
                {cgmActive ? 'CGM ON · Click to Turn Off' : 'Click CGM Sensor'}
              </span>
            </button>

            {/* Precision Clickable Anatomical Organ Hotspots */}
            {availableOrgans.map((key) => {
              const coord = rig.organs[key];
              const org = organs[key];
              if (!coord || !org) return null;
              const st = STATUS_STYLE[org.status] || STATUS_STYLE.healthy;
              const isSelected = selectedOrgan === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setSelectedOrgan(key)}
                  title={`${org.name} (${st.label}) — ${org.metric_value}`}
                  style={{ left: `${coord.x}%`, top: `${coord.y}%` }}
                  className="absolute -translate-x-1/2 -translate-y-1/2 z-20 group cursor-pointer focus:outline-none"
                >
                  {/* Bioluminescent radar pulse for alerts or selected organ */}
                  {(org.status !== 'healthy' || isSelected) && (
                    <span
                      className="absolute inset-0 -m-2.5 rounded-full border-2 animate-pulse-ring"
                      style={{ borderColor: st.color }}
                    />
                  )}

                  {/* Precision Reticle Ring */}
                  <span
                    className={`relative flex items-center justify-center rounded-full transition-all duration-200 ${
                      isSelected ? 'w-5 h-5 scale-115' : 'w-3.5 h-3.5 group-hover:scale-125'
                    }`}
                    style={{
                      backgroundColor: st.color,
                      boxShadow: `0 0 ${isSelected ? '18px' : '10px'} ${st.glow}, 0 0 0 ${isSelected ? '2.5px' : '1.5px'} rgba(255,255,255,0.92)`,
                    }}
                  >
                    <span className="w-1.5 h-1.5 rounded-full bg-white/95" />
                  </span>

                  {/* Hover / Selected Micro-Label */}
                  <span
                    className={`pointer-events-none absolute left-1/2 -translate-x-1/2 -top-7 whitespace-nowrap px-2 py-0.5 rounded-md text-[10px] font-mono font-semibold border backdrop-blur-md transition-opacity ${
                      isSelected
                        ? 'opacity-100 bg-slate-950/90 border-cyan-400/70 text-white shadow-lg'
                        : 'opacity-0 group-hover:opacity-100 bg-slate-950/85 border-slate-700 text-slate-200'
                    }`}
                  >
                    {ORGAN_SHORT[key]}
                  </span>
                </button>
              );
            })}
          </div>

          {/* FLOATING GLASSMORPHIC BIOMEDICAL HUD OVERLAYS (Reference Image Style!) */}
          {showHud && !zoomToOrgan && (
            <>
              {/* Top-Left HUD Stack: Cardiac/ECG + Core Vitals (Body Temp & SpO2) */}
              <div className="hidden sm:flex flex-col gap-2.5 absolute top-4 left-4 z-20 w-48">
                {/* Live Cardiac & ECG Telemetry */}
                <div className="p-3 rounded-xl bg-slate-950/70 backdrop-blur-md border border-cyan-500/30 shadow-[0_0_24px_rgba(6,182,212,0.12)]">
                  <div className="flex items-center justify-between text-[10px] font-mono uppercase text-cyan-300 mb-1">
                    <span className="inline-flex items-center gap-1">
                      <HeartPulse className="w-3 h-3 text-rose-400" /> Cardio HUD
                    </span>
                    <span className="text-[9px] text-slate-400">LOINC</span>
                  </div>
                  <svg viewBox="0 0 120 26" className="w-full h-6 my-1">
                    <path
                      d="M0 14 L22 14 L28 14 L33 5 L39 23 L45 2 L51 19 L56 14 L78 14 L84 8 L90 14 L120 14"
                      fill="none"
                      stroke={organs.heart.status === 'critical' ? '#fb7185' : '#22d3ee'}
                      strokeWidth="1.6"
                      className="animate-ecg"
                    />
                  </svg>
                  <div className="flex items-baseline justify-between">
                    <span className="text-xs font-mono font-bold text-white">{organs.heart.metric_value}</span>
                    <span
                      className="text-[9px] font-mono uppercase px-1.5 py-0.5 rounded"
                      style={{
                        color: STATUS_STYLE[organs.heart.status].color,
                        backgroundColor: `${STATUS_STYLE[organs.heart.status].color}20`,
                      }}
                    >
                      {STATUS_STYLE[organs.heart.status].label}
                    </span>
                  </div>
                </div>

                {/* Thermal & SpO2 Oximetry Telemetry */}
                <div className="p-3 rounded-xl bg-slate-950/70 backdrop-blur-md border border-cyan-500/25 shadow-[0_0_24px_rgba(6,182,212,0.1)] space-y-2">
                  <div className="flex items-center justify-between text-[10px] font-mono uppercase text-cyan-300">
                    <span className="inline-flex items-center gap-1">
                      <Thermometer className="w-3 h-3 text-amber-300" /> Vitals HUD
                    </span>
                    <span className="text-[9px] text-slate-400">TEMP · SpO₂</span>
                  </div>

                  {/* Body Temperature */}
                  <div className="flex items-center justify-between gap-1.5">
                    <div>
                      <div className="text-[9px] font-mono uppercase text-slate-400">Body Temp</div>
                      <div className="text-xs font-mono font-bold text-white leading-tight">
                        {bodyTempC.toFixed(1)}°C{' '}
                        <span className="text-[10px] font-normal text-slate-400">({bodyTempF.toFixed(1)}°F)</span>
                      </div>
                    </div>
                    <span
                      className="text-[9px] font-mono uppercase px-1.5 py-0.5 rounded shrink-0"
                      style={{
                        color: tempStyle.color,
                        backgroundColor: `${tempStyle.color}20`,
                      }}
                    >
                      {tempLabel}
                    </span>
                  </div>

                  {/* Oxygen Saturation (SpO2) */}
                  <div className="pt-1.5 border-t border-cyan-500/15">
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="text-[9px] font-mono uppercase text-slate-400 inline-flex items-center gap-1">
                        <Wind className="w-2.5 h-2.5 text-cyan-400" /> SpO₂ Level
                      </span>
                      <span
                        className="text-[9px] font-mono uppercase px-1.5 py-0.5 rounded"
                        style={{
                          color: spo2Style.color,
                          backgroundColor: `${spo2Style.color}20`,
                        }}
                      >
                        {spo2Label}
                      </span>
                    </div>
                    <div className="flex items-baseline justify-between mt-0.5">
                      <span className="text-sm font-mono font-bold text-white">{spo2Pct.toFixed(1)}%</span>
                      <span className="text-[9px] font-mono text-slate-400">LOINC 59408-5</span>
                    </div>
                    <div className="w-full h-1.5 rounded-full bg-slate-800/90 mt-1 overflow-hidden">
                      <div
                        className="h-full rounded-full transition-all duration-500"
                        style={{
                          width: `${Math.max(0, Math.min(100, spo2Pct))}%`,
                          backgroundColor: spo2Status === 'healthy' ? '#22d3ee' : spo2Style.color,
                          boxShadow: `0 0 8px ${spo2Style.glow}`,
                        }}
                      />
                    </div>
                  </div>
                </div>
              </div>

              {/* Top-Right HUD: Interactive Wireless CGM Sensor Readout (Click to Toggle ON/OFF) */}
              <div
                className={`absolute top-4 right-4 z-20 w-52 p-3 rounded-xl backdrop-blur-md border transition-all duration-300 ${
                  cgmActive
                    ? 'bg-slate-950/80 border-cyan-400/50 shadow-[0_0_28px_rgba(6,182,212,0.22)]'
                    : 'bg-slate-950/75 border-slate-700/80'
                }`}
              >
                <div className="flex items-center justify-between text-[10px] font-mono uppercase">
                  <span className={`inline-flex items-center gap-1 ${cgmActive ? 'text-cyan-300' : 'text-slate-400'}`}>
                    <Radio className={`w-3 h-3 ${cgmActive ? 'animate-pulse text-cyan-300' : 'text-slate-500'}`} />
                    {cgmActive ? (isSimulating ? 'Sim CGM' : 'Arm CGM Live') : 'Arm CGM Off'}
                  </span>
                  <button
                    type="button"
                    onClick={() => setCgmActive((on) => !on)}
                    className={`px-1.5 py-0.5 rounded text-[9px] font-bold border inline-flex items-center gap-1 transition cursor-pointer ${
                      cgmActive
                        ? 'bg-rose-500/20 text-rose-200 border-rose-400/40 hover:bg-rose-500/35'
                        : 'bg-cyan-500/20 text-cyan-200 border-cyan-400/50 hover:bg-cyan-500/35'
                    }`}
                  >
                    <Power className="w-2.5 h-2.5" />
                    {cgmActive ? 'Turn Off' : 'Turn On'}
                  </button>
                </div>

                {cgmActive ? (
                  <>
                    <div className="mt-2 flex items-baseline justify-between gap-1.5">
                      <div>
                        <span className="text-2xl font-bold font-mono text-white leading-none">{displayGlucose}</span>
                        <span className="text-[11px] font-mono text-slate-400 ml-1">mg/dL</span>
                      </div>
                      <span className={`px-1.5 py-0.5 rounded text-[9px] font-mono border ${auraBadge}`}>
                        {displayGlucose > pulse.target_max ? 'HIGH' : displayGlucose < 70 ? 'LOW' : 'IN TARGET'}
                      </span>
                    </div>
                    <div className="mt-1.5 pt-1.5 border-t border-cyan-500/20 flex items-center justify-between text-[10px] font-mono text-slate-300">
                      <span>+60m: {pulse.predicted_60m}</span>
                      <span className="text-emerald-300">TIR {pulse.tir_pct}%</span>
                    </div>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={() => setCgmActive(true)}
                    className="mt-2 w-full py-2 px-2.5 rounded-lg bg-slate-900/90 hover:bg-cyan-950/60 border border-dashed border-cyan-500/40 text-left transition cursor-pointer"
                  >
                    <div className="text-sm font-mono font-bold text-slate-500">--- mg/dL</div>
                    <div className="text-[10px] text-cyan-300 mt-0.5">
                      Click arm sensor patch to start live CGM stream
                    </div>
                  </button>
                )}
              </div>

              {/* Bottom-Left HUD: Renal & Hepatic Biomarkers */}
              <div className="hidden sm:block absolute bottom-4 left-4 z-20 w-44 p-3 rounded-xl bg-slate-950/70 backdrop-blur-md border border-cyan-500/25 space-y-1.5">
                <div className="text-[9px] font-mono uppercase tracking-wider text-cyan-300">
                  Organ Clearance HUD
                </div>
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className="text-slate-400">eGFR</span>
                  <span
                    className="font-bold"
                    style={{ color: STATUS_STYLE[organs.kidneys.status].color }}
                  >
                    {organs.kidneys.metric_value}
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className="text-slate-400">ALT</span>
                  <span
                    className="font-bold"
                    style={{ color: STATUS_STYLE[organs.liver.status].color }}
                  >
                    {organs.liver.metric_value}
                  </span>
                </div>
              </div>

              {/* Bottom-Right HUD: Endocrine & GLUT4 Activity */}
              <div className="hidden sm:block absolute bottom-4 right-4 z-20 w-48 p-3 rounded-xl bg-slate-950/70 backdrop-blur-md border border-cyan-500/25 space-y-1.5">
                <div className="text-[9px] font-mono uppercase tracking-wider text-cyan-300">
                  Endocrine &amp; Muscle HUD
                </div>
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className="text-slate-400">HbA1c / GMI</span>
                  <span className="font-bold text-white">
                    {profile?.Baseline_HbA1c_pct}% / {pulse.gmi_pct}%
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className="text-slate-400">GLUT4 Steps</span>
                  <span className="font-bold text-sky-300">
                    {simWalkSteps > 0 ? `+${simWalkSteps} sim` : organs.muscle.metric_value}
                  </span>
                </div>
              </div>
            </>
          )}

          {/* Bottom Status Hint Bar */}
          <div className="absolute bottom-2.5 left-1/2 -translate-x-1/2 z-20 px-3 py-1 rounded-full bg-slate-950/80 border border-slate-800 text-[10px] font-mono text-slate-400 whitespace-nowrap">
            {zoomToOrgan
              ? `Focused on ${activeOrg.name} · Click Reset Zoom to view full anatomy`
              : `${criticalCount} Critical · ${warningCount} Monitor · Click any glowing organ node`}
          </div>
        </div>

        {/* RIGHT: Clinical Organ Telemetry & Pharmacodynamic Inspector */}
        <div className={`${compact ? 'xl:col-span-5' : 'lg:col-span-5'} p-5 border-t lg:border-t-0 lg:border-l border-cyan-500/20 bg-slate-950/90 flex flex-col justify-between`}>
          <div>
            <div className="flex items-center justify-between mb-3">
              <div className="text-[10px] font-mono uppercase tracking-wider text-cyan-300 font-semibold">
                Anatomical System Selector ({availableOrgans.length} Organs)
              </div>
              <span className={`text-[10px] font-mono px-2 py-0.5 rounded-full border ${auraBadge}`}>
                {auraLabel}
              </span>
            </div>

            {/* Interactive Organ Grid Selector */}
            <div className="grid grid-cols-2 gap-1.5 mb-4">
              {availableOrgans.map((key) => {
                const org = organs[key];
                const st = STATUS_STYLE[org.status] || STATUS_STYLE.healthy;
                const active = selectedOrgan === key;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setSelectedOrgan(key)}
                    className={`px-3 py-2 rounded-xl text-left border transition cursor-pointer flex items-center justify-between gap-2 ${
                      active
                        ? 'bg-cyan-500/15 border-cyan-400 text-white shadow-[0_0_14px_rgba(34,211,238,0.18)]'
                        : 'bg-slate-900/80 border-slate-800 text-slate-300 hover:border-slate-600'
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className="w-2.5 h-2.5 rounded-full shrink-0"
                        style={{ backgroundColor: st.color, boxShadow: `0 0 8px ${st.glow}` }}
                      />
                      <span className="text-xs font-semibold truncate">{ORGAN_SHORT[key]}</span>
                    </div>
                    <span className="text-[10px] font-mono text-slate-400 shrink-0">
                      {org.status === 'critical' ? 'ALERT' : org.status === 'warning' ? 'WARN' : 'OK'}
                    </span>
                  </button>
                );
              })}
            </div>

            {/* Selected Organ Deep-Dive Card */}
            <div className="p-4 rounded-xl bg-gradient-to-br from-slate-900 to-[#050f24] border border-cyan-500/25 mb-4">
              <div className="flex items-start justify-between gap-2 mb-3">
                <div>
                  <div className="text-[10px] font-mono uppercase tracking-wider text-cyan-400">
                    Active Anatomical Node
                  </div>
                  <h3 className="text-base font-bold text-white mt-0.5">{activeOrg.name}</h3>
                </div>
                <span className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${activeStyle.badge}`}>
                  {activeStyle.label}
                </span>
              </div>

              <div className="p-3 rounded-lg bg-slate-950/90 border border-slate-800 flex items-center justify-between mb-3">
                <span className="text-xs text-slate-400">{activeOrg.metric_label}</span>
                <span className="text-sm font-mono font-bold text-cyan-200">{activeOrg.metric_value}</span>
              </div>

              <ul className="space-y-2">
                {(activeOrg.notes || []).map((note, idx) => (
                  <li key={idx} className="text-xs text-slate-200 flex items-start gap-2 leading-relaxed">
                    {activeOrg.status === 'critical' ? (
                      <ShieldAlert className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                    ) : activeOrg.status === 'warning' ? (
                      <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                    ) : (
                      <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                    )}
                    <span>{note}</span>
                  </li>
                ))}
              </ul>
            </div>

            {/* Core Biometric Vitals: Body Temperature & Oxygen Saturation (SpO2) */}
            <div className="grid grid-cols-2 gap-2 mb-2">
              <div className="p-2.5 rounded-xl bg-slate-900/90 border border-slate-800">
                <div className="flex items-center justify-between gap-1">
                  <div className="text-[9px] font-mono uppercase text-slate-400 flex items-center gap-1">
                    <Thermometer className="w-3 h-3 text-amber-400" /> Body Temp
                  </div>
                  <span
                    className="text-[9px] font-mono uppercase px-1.5 py-0.5 rounded"
                    style={{
                      color: tempStyle.color,
                      backgroundColor: `${tempStyle.color}20`,
                    }}
                  >
                    {tempLabel}
                  </span>
                </div>
                <div className="text-sm font-bold font-mono text-white mt-1">
                  {bodyTempC.toFixed(1)} °C{' '}
                  <span className="text-[11px] font-normal text-slate-400">/ {bodyTempF.toFixed(1)} °F</span>
                </div>
                <div className="text-[10px] text-slate-400 mt-0.5">LOINC 8310-5 · Core Thermal</div>
              </div>

              <div className="p-2.5 rounded-xl bg-slate-900/90 border border-slate-800">
                <div className="flex items-center justify-between gap-1">
                  <div className="text-[9px] font-mono uppercase text-slate-400 flex items-center gap-1">
                    <Wind className="w-3 h-3 text-cyan-400" /> Oxygen (SpO₂)
                  </div>
                  <span
                    className="text-[9px] font-mono uppercase px-1.5 py-0.5 rounded"
                    style={{
                      color: spo2Style.color,
                      backgroundColor: `${spo2Style.color}20`,
                    }}
                  >
                    {spo2Label}
                  </span>
                </div>
                <div className="text-sm font-bold font-mono text-cyan-300 mt-1">
                  {spo2Pct.toFixed(1)}%
                  <span className="text-[10px] font-normal text-slate-400 ml-1.5">Pulse Ox</span>
                </div>
                <div className="w-full h-1 rounded-full bg-slate-800 mt-1.5 overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all duration-500"
                    style={{
                      width: `${Math.max(0, Math.min(100, spo2Pct))}%`,
                      backgroundColor: spo2Status === 'healthy' ? '#22d3ee' : spo2Style.color,
                    }}
                  />
                </div>
              </div>
            </div>

            {/* Live Glycemic Pulse Mini-Metrics (synced with Arm CGM ON/OFF toggle) */}
            <div className="grid grid-cols-3 gap-2 mb-4">
              <div className="p-2.5 rounded-xl bg-slate-900/90 border border-slate-800">
                <div className="text-[9px] font-mono uppercase text-slate-400 flex items-center gap-1">
                  <Droplets className="w-3 h-3 text-cyan-400" /> Target TIR
                </div>
                <div className="text-sm font-bold font-mono text-white mt-0.5">
                  {cgmActive ? `${pulse.tir_pct}%` : '—'}
                </div>
                <div className="text-[10px] text-slate-400">
                  {cgmActive ? `${pulse.target_min}–${pulse.target_max}` : 'CGM Off'}
                </div>
              </div>
              <div className="p-2.5 rounded-xl bg-slate-900/90 border border-slate-800">
                <div className="text-[9px] font-mono uppercase text-slate-400 flex items-center gap-1">
                  <Activity className="w-3 h-3 text-emerald-400" /> +60m Pred
                </div>
                <div className="text-sm font-bold font-mono text-cyan-300 mt-0.5">
                  {cgmActive ? pulse.predicted_60m : '—'}
                </div>
                <div className="text-[10px] text-slate-400">
                  {cgmActive ? (pulse.trend_15m >= 0 ? `+${pulse.trend_15m}/15m` : `${pulse.trend_15m}/15m`) : 'Tap sensor'}
                </div>
              </div>
              <div className="p-2.5 rounded-xl bg-slate-900/90 border border-slate-800">
                <div className="text-[9px] font-mono uppercase text-slate-400 flex items-center gap-1">
                  <Footprints className="w-3 h-3 text-sky-400" /> Activity
                </div>
                <div className="text-sm font-bold font-mono text-white mt-0.5">
                  {simWalkSteps > 0 ? `+${simWalkSteps}` : organs.muscle.metric_value.split(' ')[0]}
                </div>
                <div className="text-[10px] text-slate-400">{simWalkSteps > 0 ? 'Sim walk' : 'Steps/day'}</div>
              </div>
            </div>
          </div>

          {/* Active Medications Monitored on the Virtual Patient */}
          <div className="pt-3 border-t border-slate-800">
            <div className="text-[10px] font-mono uppercase tracking-wider text-slate-400 mb-2 flex items-center gap-1.5">
              <Sparkles className="w-3 h-3 text-cyan-400" /> Active Pharmacodynamics &amp; SWRL Guards
            </div>
            <div className="flex flex-wrap gap-1.5">
              {activeDrugs.length > 0 ? (
                activeDrugs.map((d) => (
                  <span
                    key={d.iri_name}
                    className={`px-2 py-1 rounded-md text-[11px] font-mono border ${
                      d.status === 'forbidden'
                        ? 'bg-rose-500/20 border-rose-400/50 text-rose-200'
                        : d.status === 'caution'
                        ? 'bg-amber-500/20 border-amber-400/50 text-amber-200'
                        : 'bg-cyan-500/10 border-cyan-500/30 text-cyan-200'
                    }`}
                  >
                    {d.display}
                    {d.status === 'forbidden' ? ' · BLOCKED' : d.status === 'caution' ? ' · CAUTION' : ''}
                  </span>
                ))
              ) : (
                <span className="text-xs text-slate-400">
                  {profile?.Prescribed_Diabetes_Regimen || 'Lifestyle monitored'}
                </span>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
