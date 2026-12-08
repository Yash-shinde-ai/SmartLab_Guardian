import { useState } from 'react';
import type { FormEvent } from 'react';
import { BellRing, Eye, EyeOff, LockKeyhole, Monitor, ShieldCheck, Sparkles } from 'lucide-react';
import { Navigate, useNavigate } from 'react-router-dom';
import { ApiClient, ApiError } from '../services/api';
import { useToken } from '../services/session';

const features = [
  { icon: Monitor, title: 'Live workstation telemetry', text: 'CPU, memory, disk and check-ins streamed every few seconds.' },
  { icon: BellRing, title: 'Security alerts', text: 'Second-user sign-ins, restricted apps and blocked websites.' },
  { icon: Sparkles, title: 'Lab Copilot', text: 'Ask about your labs and act with one confirmed click.' },
];

export default function Login() {
  const token = useToken();
  const navigate = useNavigate();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  if (token) return <Navigate to="/dashboard" replace />;

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    setLoading(true);
    try {
      await ApiClient.login({ username: username.trim(), password });
      navigate('/dashboard', { replace: true });
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Unable to reach the authentication service.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="sg-login">
      <aside className="sg-login-art">
        <div className="sg-brand" style={{ border: 0, padding: 0 }}>
          <div className="sg-brand-mark"><ShieldCheck size={20} /></div>
          <div><div className="sg-brand-name">SmartLab Guardian</div><div className="sg-brand-sub">LAB CONTROL</div></div>
        </div>
        <div>
          <h1>Every lab workstation, in one calm view.</h1>
          <p>Monitor your computer labs in real time, catch misuse the moment it happens, and save energy safely.</p>
        </div>
        <div className="sg-login-feats">
          {features.map(({ icon: Icon, title, text }) => (
            <div key={title} className="sg-login-feat"><div><Icon size={20} /></div><div><strong>{title}</strong><small>{text}</small></div></div>
          ))}
        </div>
      </aside>
      <main className="sg-login-panel">
        <div className="sg-login-card">
          <div className="sg-brand-mark"><ShieldCheck size={20} /></div>
          <h2>Sign in</h2>
          <p className="sg-muted">Use your SmartLab Guardian administrator account.</p>
          <form onSubmit={signIn}>
            <label htmlFor="username">Username
              <input id="username" required autoComplete="username" disabled={loading} value={username} onChange={event => setUsername(event.target.value)} />
            </label>
            <label htmlFor="password">Password
              <div className="sg-password">
                <input id="password" required type={showPassword ? 'text' : 'password'} autoComplete="current-password" disabled={loading} value={password} onChange={event => setPassword(event.target.value)} />
                <button type="button" className="sg-btn ghost icon" onClick={() => setShowPassword(value => !value)} aria-label={showPassword ? 'Hide password' : 'Show password'}>
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </label>
            {error && <p role="alert" className="sg-notice error">{error}</p>}
            <button className="sg-btn primary" disabled={loading || !username.trim() || !password}>
              <LockKeyhole size={16} /> {loading ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}
