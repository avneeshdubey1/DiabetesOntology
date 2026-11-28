import React, { useEffect, useState } from 'react';
import { api, clearSession, getStoredToken, getStoredUser } from './api';
import DoctorPortal from './components/DoctorPortal';
import LoginView from './components/LoginView';
import PatientPortal from './components/PatientPortal';

export default function App() {
  const [user, setUser] = useState(() => getStoredUser());
  const [checking, setChecking] = useState(() => Boolean(getStoredToken()));

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setChecking(false);
      return;
    }
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => {
        clearSession();
        setUser(null);
      })
      .finally(() => setChecking(false));
  }, []);

  function handleLogout() {
    clearSession();
    setUser(null);
  }

  if (checking) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-200 flex items-center justify-center text-sm font-mono">
        Verifying RBAC session...
      </div>
    );
  }

  if (!user) {
    return <LoginView onAuthenticated={setUser} />;
  }

  if (user.role === 'doctor') {
    return <DoctorPortal user={user} onLogout={handleLogout} />;
  }

  return <PatientPortal user={user} onLogout={handleLogout} />;
}
