import React, { useState } from 'react';
import {
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api';

export default function UploadModal({
  isOpen,
  onClose,
  user,
  onUploadComplete,
  defaultPatientId = '',
}) {
  const [file, setFile] = useState(null);
  const [patientId, setPatientId] = useState(
    user?.role === 'patient' ? user.patient_id : defaultPatientId
  );
  const [showProfileFields, setShowProfileFields] = useState(false);
  const [profileForm, setProfileForm] = useState({
    Age_Years: '',
    Sex: 'M',
    Height_cm: '',
    Weight_kg: '',
    Baseline_HbA1c_pct: '',
    eGFR_mL_min: '',
    ALT_U_L: '',
    Body_Temperature_C: '',
    SpO2_pct: '',
    Comorbidities: '',
    Drug_Allergies: '',
    Food_Allergies_Restrictions: '',
    Target_Glucose_Min: '70',
    Target_Glucose_Max: '180',
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);

  if (!isOpen) return null;

  async function handleSubmit(e) {
    e.preventDefault();
    if (!file) {
      setError('Please select a .csv or .xlsx CGM dataset file.');
      return;
    }
    setError('');
    setLoading(true);
    setResult(null);

    try {
      const cleanedProfile = {};
      if (showProfileFields) {
        Object.entries(profileForm).forEach(([k, v]) => {
          if (v !== '' && v !== null && v !== undefined) {
            cleanedProfile[k] = v;
          }
        });
      }

      const res = await api.uploadDataset(file, {
        patientId: user?.role === 'patient' ? user.patient_id : patientId.trim() || null,
        profileObj: Object.keys(cleanedProfile).length > 0 ? cleanedProfile : null,
        runPellet: true,
      });
      setResult(res);
      if (onUploadComplete) {
        onUploadComplete(res);
      }
    } catch (err) {
      setError(err.message || 'Upload failed');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-2xl max-h-[90vh] overflow-y-auto">
        <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between">
          <div>
            <div className="text-xs font-mono uppercase tracking-wider text-teal-700 font-semibold">
              Dynamic DIKW Pipeline Ingestion
            </div>
            <h2 className="text-lg font-bold text-slate-900">
              {user?.role === 'doctor'
                ? 'Upload Multi-Patient Cohort or Single-Patient CGM Data'
                : `Upload Your CGM Data (${user?.patient_id})`}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-5">
          <div className="p-3.5 rounded-xl bg-teal-50/70 border border-teal-200 text-xs text-slate-700 flex flex-wrap items-center justify-between gap-2">
            <span>
              Runs <strong>Layer 1 Audit → Layer 2 HL7 FHIR R5 → Layer 3 OWL 2 PHKG → Layer 4A Pellet SWRL → Layer 4B Digital Twin &amp; Virtual Patient</strong> live on your uploaded file.
            </span>
            <a
              href="/api/template/csv"
              download="cgm_upload_template.csv"
              className="inline-flex items-center gap-1 font-semibold text-teal-800 hover:underline shrink-0"
            >
              <Download className="w-3.5 h-3.5" /> Sample CSV Template
            </a>
          </div>

          {/* Dropzone */}
          <label className="block border-2 border-dashed border-slate-300 hover:border-teal-600 rounded-xl p-6 text-center cursor-pointer transition bg-slate-50/60">
            <input
              type="file"
              accept=".xlsx,.xls,.csv"
              onChange={(e) => {
                setFile(e.target.files?.[0] || null);
                setError('');
              }}
              className="hidden"
            />
            <FileSpreadsheet className="w-9 h-9 text-teal-700 mx-auto mb-2" />
            {file ? (
              <div>
                <div className="text-sm font-bold text-slate-900">{file.name}</div>
                <div className="text-xs text-slate-500 mt-0.5">
                  {(file.size / 1024).toFixed(1)} KB · Click to change file
                </div>
              </div>
            ) : (
              <div>
                <div className="text-sm font-semibold text-slate-800">
                  Click to choose an Excel (.xlsx) or CSV (.csv) CGM file
                </div>
                <div className="text-xs text-slate-500 mt-1">
                  Supports multi-patient workbooks (Patient_Static_Profiles + CGM_TimeSeries_All) or single-patient CGM logs
                </div>
              </div>
            )}
          </label>

          {/* Optional Patient ID (Doctor only) */}
          {user?.role === 'doctor' && (
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
                Patient ID (Optional for single-patient CSV; auto-detected for multi-patient Excel)
              </label>
              <input
                type="text"
                value={patientId}
                onChange={(e) => setPatientId(e.target.value)}
                placeholder="e.g., P_011 (leave blank for multi-patient workbooks)"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
          )}

          {/* Collapsible Optional Profile Metadata */}
          <div className="border border-slate-200 rounded-xl overflow-hidden">
            <button
              type="button"
              onClick={() => setShowProfileFields((s) => !s)}
              className="w-full px-4 py-2.5 bg-slate-50 text-left text-xs font-semibold text-slate-700 flex items-center justify-between cursor-pointer"
            >
              <span>Optional Clinical Profile Metadata (Age, eGFR, ALT, Comorbidities, Allergies)</span>
              <span className="font-mono text-teal-700">{showProfileFields ? 'Hide' : 'Configure'}</span>
            </button>
            {showProfileFields && (
              <div className="p-4 grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
                {[
                  ['Age_Years', 'Age (yrs)', '54'],
                  ['Height_cm', 'Height (cm)', '170'],
                  ['Weight_kg', 'Weight (kg)', '76'],
                  ['Baseline_HbA1c_pct', 'HbA1c (%)', '6.8'],
                  ['eGFR_mL_min', 'eGFR (mL/min)', '82'],
                  ['ALT_U_L', 'ALT (U/L)', '28'],
                  ['Body_Temperature_C', 'Body Temp (°C)', '36.8'],
                  ['SpO2_pct', 'SpO₂ (%)', '98'],
                ].map(([key, lbl, ph]) => (
                  <div key={key}>
                    <label className="block text-[11px] font-medium text-slate-600 mb-1">{lbl}</label>
                    <input
                      type="number"
                      step="any"
                      value={profileForm[key]}
                      onChange={(e) => setProfileForm((p) => ({ ...p, [key]: e.target.value }))}
                      placeholder={ph}
                      className="w-full px-2.5 py-1.5 rounded-md border border-slate-300"
                    />
                  </div>
                ))}
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">Sex</label>
                  <select
                    value={profileForm.Sex}
                    onChange={(e) => setProfileForm((p) => ({ ...p, Sex: e.target.value }))}
                    className="w-full px-2.5 py-1.5 rounded-md border border-slate-300 bg-white"
                  >
                    <option value="M">M</option>
                    <option value="F">F</option>
                  </select>
                </div>
                <div className="col-span-2">
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    Comorbidities (semicolon separated, e.g. CKD_Stage_4; Hypertension)
                  </label>
                  <input
                    type="text"
                    value={profileForm.Comorbidities}
                    onChange={(e) => setProfileForm((p) => ({ ...p, Comorbidities: e.target.value }))}
                    placeholder="Hypertension; NAFLD_Hepatic_Impairment"
                    className="w-full px-2.5 py-1.5 rounded-md border border-slate-300"
                  />
                </div>
                <div className="col-span-3 grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] font-medium text-slate-600 mb-1">Drug Allergies</label>
                    <input
                      type="text"
                      value={profileForm.Drug_Allergies}
                      onChange={(e) => setProfileForm((p) => ({ ...p, Drug_Allergies: e.target.value }))}
                      placeholder="Sulfa_Allergy"
                      className="w-full px-2.5 py-1.5 rounded-md border border-slate-300"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-600 mb-1">Food Restrictions</label>
                    <input
                      type="text"
                      value={profileForm.Food_Allergies_Restrictions}
                      onChange={(e) =>
                        setProfileForm((p) => ({ ...p, Food_Allergies_Restrictions: e.target.value }))
                      }
                      placeholder="Lactose_Intolerant; Nut_Allergy"
                      className="w-full px-2.5 py-1.5 rounded-md border border-slate-300"
                    />
                  </div>
                </div>
              </div>
            )}
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs">
              {error}
            </div>
          )}

          {result && (
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-xs space-y-2">
              <div className="flex items-center gap-2 font-bold text-emerald-900">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                DIKW Pipeline Completed for {result.patients_processed.length} Patient(s):{' '}
                {result.patients_processed.join(', ')}
              </div>
              <div className="text-emerald-800">
                FHIR R5 bundle, OWL 2 PHKG, Pellet SWRL inferences, personalized Digital Twin model, and Virtual Patient state are now live.
              </div>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg text-sm font-medium text-slate-600 hover:bg-slate-100 cursor-pointer"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={loading || !file}
              className="px-5 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-sm font-semibold inline-flex items-center gap-2 transition disabled:opacity-60 cursor-pointer"
            >
              {loading ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" /> Running Layers 1–4B &amp; Pellet...
                </>
              ) : (
                <>
                  <Upload className="w-4 h-4" /> Process &amp; Build Digital Twin
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
