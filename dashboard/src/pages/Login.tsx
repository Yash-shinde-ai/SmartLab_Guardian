import React, { useState } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  BarChart3,
  Eye,
  EyeOff,
  Gauge,
  Leaf,
  LockKeyhole,
  Loader2,
  Monitor,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { ApiClient, ApiError } from '../services/api';
import { useToken } from '../services/session';
import { getDefaultHomeRoute } from '../utils/roles';

const featureTiles = [
  { icon: <Monitor size={20} />, title: 'Real-time Monitoring', text: 'Track workstation activity, performance and availability.', tone: 'cyan' },
  { icon: <Leaf size={20} />, title: 'Energy Optimization', text: 'Reduce unnecessary power consumption and operational costs.', tone: 'green' },
  { icon: <ShieldCheck size={20} />, title: 'Privacy First', text: 'Your data and systems remain secure and private.', tone: 'purple' },
  { icon: <BarChart3 size={20} />, title: 'Intelligent Analytics', text: 'AI-powered insights for smarter lab management.', tone: 'blue' },
];

export default function Login() {
  const token = useToken();
  const navigate = useNavigate();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [supportNotice, setSupportNotice] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  if (token && ApiClient.hasValidSession()) {
    return <Navigate to={getDefaultHomeRoute(ApiClient.getCurrentRole())} replace />;
  }

  const handleLogin = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await ApiClient.login({ username: username.trim(), password });
      navigate(getDefaultHomeRoute(res?.role ?? ApiClient.getCurrentRole()), { replace: true });
    } catch (cause) {
      const msg = cause instanceof Error ? cause.message : '';
      if (msg.includes('Failed to fetch') || msg.includes('NetworkError') || msg.includes('HTTP 404')) {
        setError('Unable to reach authentication service.');
      } else {
        setError(
          cause instanceof ApiError
            ? cause.message
            : msg || 'Authentication failed. Please verify your credentials.',
        );
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-layout">
        <aside className="auth-visual-panel">
          <div className="lab-visual-grid" aria-hidden="true" />

          <div className="brand-header">
            <div className="brand-mark">
              <ShieldCheck size={18} />
            </div>
            <div className="brand-copy">
              <span className="brand-smart">SmartLab</span>
              <span className="brand-guardian">Guardian</span>
            </div>
          </div>

          <div className="auth-eyebrow">Privacy-Preserving AI • IoT Laboratory Management</div>

          <div className="hero-copy">
            <h1>
              Smarter Labs. <span>Safer Tomorrow.</span>
            </h1>
            <p>
              SmartLab Guardian intelligently monitors laboratory computers using AI and IoT sensors to ensure energy efficiency,
              privacy, and responsible usage. Our system helps institutions build secure, sustainable and smart laboratory environments.
            </p>
          </div>

          <div className="feature-grid">
            {featureTiles.map((feature) => (
              <div key={feature.title} className={`feature-tile ${feature.tone}`}>
                <div className="feature-icon">{feature.icon}</div>
                <div>
                  <div className="feature-title">{feature.title}</div>
                  <div className="feature-text">{feature.text}</div>
                </div>
              </div>
            ))}
          </div>

          <div className="mini-dashboard">
            <div className="mini-card mini-card--wide">
              <div className="mini-card__label">Pilot preview</div>
              <div className="mini-card__title">Workstation monitoring</div>
              <div className="mini-card__status">Illustrative interface</div>
              <div className="mini-card__meta">Not connected to live system data</div>
            </div>
            <div className="mini-card mini-card--stack">
              <div className="mini-card__label">System health</div>
              <div className="mini-card__value">Not available</div>
              <div className="mini-card__meta">See pilot status after sign-in</div>
            </div>
          </div>

          <div className="trust-bar">
            <div className="trust-item">
              <div className="trust-icon"><ShieldCheck size={16} /></div>
              <div>
                <strong>Authentication</strong>
                <span>Server-verified administrator sign-in</span>
              </div>
            </div>
            <div className="trust-item">
              <div className="trust-icon"><Gauge size={16} /></div>
              <div>
                <strong>Workstations</strong>
                <span>Enrolled devices report status</span>
              </div>
            </div>
            <div className="trust-item">
              <div className="trust-icon"><Sparkles size={16} /></div>
              <div>
                <strong>Pilot scope</strong>
                <span>See available features and limitations</span>
              </div>
            </div>
          </div>
        </aside>

        <main className="auth-login-panel">
          <div className="login-card">
            <div className="login-brand-row">
              <div className="login-mark">
                <ShieldCheck size={22} />
              </div>
            </div>

            <div className="login-heading">Welcome Back!</div>
            <div className="login-subheading">Sign in to your SmartLab Guardian account</div>

            <form onSubmit={handleLogin} className="login-form">
              <div className="field-block">
                <label htmlFor="username">Username</label>
                <div className="input-wrap">
                  <span className="input-icon"><Activity size={16} /></span>
                  <input
                    id="username"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="Enter your username"
                    autoComplete="username"
                    disabled={loading}
                  />
                </div>
              </div>

              <div className="field-block">
                <label htmlFor="password">Password</label>
                <div className="input-wrap">
                  <span className="input-icon"><LockKeyhole size={16} /></span>
                  <input
                    id="password"
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Enter your password"
                    autoComplete="current-password"
                    disabled={loading}
                  />
                  <button
                    type="button"
                    className="password-toggle"
                    onClick={() => setShowPassword((value) => !value)}
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                  >
                    {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
              </div>

              <div className="form-options">
                <label className="remember-row">
                  <input
                    type="checkbox"
                    onChange={(e) => {
                      if (e.target.checked) {
                        setSupportNotice('Browser sessions expire automatically on the server schedule for lab security.');
                      }
                    }}
                  />
                  <span>Remember me</span>
                </label>
                <button
                  type="button"
                  className="text-button"
                  onClick={() =>
                    setSupportNotice('Ask a Super Administrator to reset your password or run scripts/create_local_admin.py on the server.')
                  }
                >
                  Forgot Password?
                </button>
              </div>

              {supportNotice && <div className="login-error" role="status" style={{ background: 'rgba(59,130,246,0.12)', borderColor: 'rgba(96,165,250,0.35)', color: '#dbeafe' }}>{supportNotice}</div>}
              {error && <div className="login-error">{error}</div>}

              <button type="submit" className="primary-button" disabled={loading || !username || !password}>
                {loading ? (
                  <>
                    <Loader2 size={16} className="spinner" />
                    Authenticating...
                  </>
                ) : (
                  <>
                    <LockKeyhole size={16} />
                    Sign In
                    <ArrowRight size={16} />
                  </>
                )}
              </button>

              <div className="auth-divider"><span>OR</span></div>

              <button type="button" className="google-button" disabled>
                <span className="google-icon">G</span>
                Sign in with Google
              </button>
            </form>

            <div className="contact-row">
              <span>Don&apos;t have an account?</span>
              <button
                type="button"
                className="text-button text-button--inline"
                onClick={() =>
                  setSupportNotice('Accounts are provisioned by a Super Administrator under Users (Ctrl+K -> Users) or the server admin CLI.')
                }
              >
                Contact Administrator
              </button>
            </div>

            <div className="footer-copy">
              <span>SmartLab Guardian v1.0.0</span>
              <span>© 2026 All rights reserved.</span>
            </div>
          </div>
        </main>
      </div>
    </div>
  );
}
