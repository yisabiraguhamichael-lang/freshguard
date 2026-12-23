import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import { Icon } from "../components/Icon";
import { Notice, Spinner } from "../components/ui";

export function ResetPasswordPage() {
  const [identifier, setIdentifier] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    if (newPassword !== confirmPassword) {
      setError("The two passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      const response = await api.auth.requestPasswordReset(identifier, newPassword);
      setMessage(response.detail);
      setIdentifier("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-shell">
      <section className="auth-panel">
        <div className="brand auth-brand">
          <span className="brand-mark">
            <Icon name="leaf" size={20} />
          </span>
          <span className="brand-text">
            <strong>FreshGuard</strong>
            <small>Reset your password</small>
          </span>
        </div>
        <div className="auth-panel-content">
          <h1>Reset your password</h1>
          <p>
            In this local demo there is no mail server, so you can set a new password directly with
            your username or email. In a production deployment an administrator or an emailed reset
            link would be required.
          </p>
        </div>
      </section>

      <section className="auth-form-side">
        <div className="auth-card">
          <header>
            <h2>Choose a new password</h2>
          </header>

          {message && <Notice tone="success" icon="check">{message}</Notice>}
          {error && (
            <div className="error-banner" role="alert">
              <Icon name="alert" size={18} />
              <div><strong>Reset failed</strong><p>{error}</p></div>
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
              <span className="field-label">New password</span>
              <input
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                placeholder="At least 8 characters"
                required
              />
            </label>
            <label className="field">
              <span className="field-label">Confirm new password</span>
              <input
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                required
              />
            </label>
            <button type="submit" className="btn btn-primary btn-block" disabled={submitting}>
              {submitting ? <Spinner size={16} /> : <Icon name="logout" size={17} />}
              {submitting ? "Updating…" : "Reset password"}
            </button>
          </form>

          <p className="auth-switch">
            Remembered it? <Link to="/login">Back to sign in</Link>
          </p>
        </div>
      </section>
    </div>
  );
}
