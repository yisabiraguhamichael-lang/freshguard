import { useCallback, useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Icon } from "../components/Icon";
import { Spinner } from "../components/ui";
import { config } from "../config";
import { useAsync } from "../hooks/useAsync";

interface LocationState {
  from?: string;
}

const DEMO_ACCOUNTS = [
  { label: "System owner", username: "admin", password: "Admin12345!" },
  { label: "Customer", username: "demo", password: "Demo12345!" },
];

export function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const classesLoader = useCallback(() => api.ai.classes(), []);
  const { data: trainedClasses } = useAsync(classesLoader);

  if (user) return <Navigate to="/" replace />;

  const redirectTo = (location.state as LocationState | null)?.from ?? "/";

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(identifier, password);
      navigate(redirectTo, { replace: true });
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  }

  function fillDemo(account: (typeof DEMO_ACCOUNTS)[number]) {
    setIdentifier(account.username);
    setPassword(account.password);
    setError(null);
  }

  return (
    <div className="auth-shell">
      <section className="auth-panel">
        <div className="brand auth-brand">
          <span className="brand-mark">
            <Icon name="leaf" size={20} />
          </span>
          <span className="brand-text">
            <strong>{config.appName}</strong>
            <small>{config.appTagline}</small>
          </span>
        </div>

        <div className="auth-panel-content">
          <h1>Keep every shelf fresh, deliberate and waste-free.</h1>
          <p>
            Monitor your smart fridges, track expiry dates, read live sensor telemetry and identify food
            with the trained vision model — all from one dashboard.
          </p>
          <ul className="auth-features">
            <li>
              <Icon name="fridge" size={18} />
              Multi-device fleet with per-device API keys
            </li>
            <li>
              <Icon name="sparkles" size={18} />
              Full-dataset AI model trained on every supported food class
            </li>
            <li>
              <Icon name="chat" size={18} />
              English-only food storage assistant
            </li>
          </ul>
        </div>

        <div className="auth-stats">
          <div>
            <strong>{trainedClasses?.count ?? "—"}</strong>
            <span>food classes</span>
          </div>
          <div>
            <strong>5</strong>
            <span>benchmarked models</span>
          </div>
          <div>
            <strong>1</strong>
            <span>assistant language</span>
          </div>
        </div>
      </section>

      <section className="auth-form-side">
        <div className="auth-card">
          <header>
            <h2>Welcome back in freshguard</h2>
          </header>

          {error && (
            <div className="error-banner" role="alert">
              <Icon name="alert" size={18} />
              <div>
                <strong>Sign-in failed</strong>
                <p>{error}</p>
              </div>
            </div>
          )}

          <form onSubmit={handleSubmit} className="form-stack">
            <label className="field">
              <span className="field-label">Username or email</span>
              <input
                type="text"
                autoComplete="username"
                value={identifier}
                onChange={(event) => setIdentifier(event.target.value)}
                placeholder="demo"
                required
                autoFocus
              />
            </label>

            <label className="field">
              <span className="field-label">Password</span>
              <span className="input-with-action">
                <input
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="••••••••"
                  required
                />
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => setShowPassword((visible) => !visible)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                >
                  <Icon name={showPassword ? "eyeOff" : "eye"} size={17} />
                </button>
              </span>
            </label>

            <p className="auth-switch">
              Forgot password? <Link to="/reset-password">Reset it here</Link>
            </p>

            <button type="submit" className="btn btn-primary btn-block" disabled={submitting}>
              {submitting ? <Spinner size={16} /> : <Icon name="logout" size={17} />}
              {submitting ? "Signing in…" : "Sign in"}
            </button>
          </form>

          <div className="demo-accounts">
            <span>Demo accounts (after seeding)</span>
            <div>
              {DEMO_ACCOUNTS.map((account) => (
                <button key={account.username} type="button" className="chip-btn" onClick={() => fillDemo(account)}>
                  {account.label}
                </button>
              ))}
            </div>
          </div>

          <p className="auth-switch">
            New here? <Link to="/register">Create a customer account</Link>
          </p>
        </div>
      </section>
    </div>
  );
}
