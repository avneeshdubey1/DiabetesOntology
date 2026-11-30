const TOKEN_KEY = 'dikw_twin_token';
const USER_KEY = 'dikw_twin_user';

export function getStoredToken() {
  return localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser() {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export function setSession(token, user) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

async function apiFetch(path, options = {}) {
  const token = getStoredToken();
  const headers = { ...(options.headers || {}) };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (!(options.body instanceof FormData) && options.body && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }

  const res = await fetch(path, { ...options, headers });
  if (res.status === 401) {
    clearSession();
    throw new Error('Session expired or unauthorized. Please sign in again.');
  }
  if (!res.ok) {
    if (res.status === 502 || res.status === 503 || res.status === 504) {
      throw new Error(
        'Backend API (port 8000) is unreachable. Start it with: .\\.venv\\Scripts\\uvicorn.exe backend.main:app --port 8000'
      );
    }
    let msg = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) msg = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  const ct = res.headers.get('content-type') || '';
  if (ct.includes('application/json')) {
    return res.json();
  }
  return res.text();
}

export const api = {
  health: () => apiFetch('/api/health'),
  demoAccounts: () => apiFetch('/api/auth/demo-accounts'),
  login: (username, password) =>
    apiFetch('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  registerPatient: (payload) =>
    apiFetch('/api/auth/register-patient', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  me: () => apiFetch('/api/auth/me'),
  cohort: () => apiFetch('/api/cohort'),
  patientDashboard: (patientId) => apiFetch(`/api/patients/${encodeURIComponent(patientId)}/dashboard`),
  patientRecommendations: (patientId) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/recommendations`),
  updateRecommendations: (patientId, payload) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/recommendations`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  resetRecommendations: (patientId) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/recommendations/overrides`, {
      method: 'DELETE',
    }),
  explainEvents: (patientId) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/explain/events`),
  explainAsk: (patientId, { question, eventObsId = null }) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/explain/ask`, {
      method: 'POST',
      body: JSON.stringify({ question, event_obs_id: eventObsId }),
    }),
  explainSparql: (patientId, { query, limit = 80 }) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/explain/sparql`, {
      method: 'POST',
      body: JSON.stringify({ query, limit }),
    }),
  patientTimeseries: (patientId, dayStart = 1, dayEnd = 14) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/timeseries?day_start=${dayStart}&day_end=${dayEnd}`),
  runWhatIf: (patientId, payload) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/what-if`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runSandbox: (patientId, payload) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/sandbox`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateProfile: (patientId, payload) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/profile`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  addNote: (patientId, payload) =>
    apiFetch(`/api/patients/${encodeURIComponent(patientId)}/notes`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  uploadDataset: (file, { patientId = null, profileObj = null, runPellet = true } = {}) => {
    const fd = new FormData();
    fd.append('file', file);
    if (patientId) fd.append('patient_id', patientId);
    if (profileObj) fd.append('profile_json', JSON.stringify(profileObj));
    fd.append('run_pellet', String(runPellet));
    return apiFetch('/api/upload', { method: 'POST', body: fd });
  },
  ablationBenchmark: () => apiFetch('/api/benchmarks/ablation'),
  downloadExport: async (patientId, artifact, filename) => {
    const token = getStoredToken();
    const res = await fetch(`/api/patients/${encodeURIComponent(patientId)}/export/${artifact}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw new Error(`Export failed (${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
};
