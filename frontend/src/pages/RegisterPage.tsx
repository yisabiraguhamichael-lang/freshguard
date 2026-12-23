import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router-dom";

import { ApiError, errorMessage, extractErrorMessage } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Icon } from "../components/Icon";
import { Spinner } from "../components/ui";
import { config } from "../config";
import type { FieldErrors } from "../types";

const INITIAL_FORM = {
  username: "",
  email: "",
  first_name: "",
  last_name: "",
  password: "",
  password_confirm: "",
};

export function RegisterPage() {
  const { user, register } = useAuth();
  const [form, setForm] = useState(INITIAL_FORM);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [submitting, setSubmitting] = useState(false);

  if (user) return <Navigate to="/" replace />;

  function update(field: keyof typeof INITIAL_FORM, value: string) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setFieldErrors({});

    if (form.password !== form.password_confirm) {
      setFieldErrors({ password_confirm: ["Passwords do not match."] });
      return;
    }
    if (form.password.length < 8) {
      setFieldErrors({ password: ["Use at least 8 characters."] });
      return;
    }

    setSubmitting(true);
    try {
      await register({
        username: form.username.trim(),
        email: form.email.trim(),
        first_name: form.first_name.trim(),
        last_name: form.last_name.trim(),
        password: form.password,
        password_confirm: form.password_confirm,
      });
    } catch (caught) {
      if (caught instanceof ApiError && caught.data && typeof caught.data === "object") {
        setFieldErrors(caught.data as FieldErrors);
      }
      setError(
        caught instanceof ApiError && caught.status === 400
          ? extractErrorMessage(caught.data, caught.status)
          : errorMessage(caught),
      );
    } finally {
      setSubmitting(false);
    }
  }

  function fieldError(name: string): string | undefined {
    const value = fieldErrors[name];
    if (Array.isArray(value)) return value[0];
    return value;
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
          <h1>Set up your fridge in a couple of minutes.</h1>
          <p>
            Create a customer account, register your first smart fridge and start tracking what is inside.
            System-owner accounts are provisioned separately for security.
          </p>
          <ul className="auth-features">
            <li>
              <Icon name="shield" size={18} />
              Password strength validated by Django
            </li>
            <li>
              <Icon name="wifi" size={18} />
              Hardware-ready device API keys
            </li>
            <li>
              <Icon name="clock" size={18} />
              Automatic expiry and freshness tracking
            </li>
          </ul>
        </div>
      </section>

      <section className="auth-form-side">
        <div className="auth-card auth-card-wide">
          <header>
            <span className="eyebrow">Create account</span>
            <h2>Join FreshGuard</h2>
            <p>All fields marked with an asterisk are required.</p>
          </header>

          {error && (
            <div className="error-banner" role="alert">
              <Icon name="alert" size={18} />
              <div>
                <strong>Could not create the account</strong>
                <p>{error}</p>
              </div>
            </div>
          )}

          <form onSubmit={handleSubmit} className="form-stack">
            <div className="form-grid">
              <label className={`field ${fieldError("username") ? "field-invalid" : ""}`}>
                <span className="field-label">Username *</span>
                <input
                  value={form.username}
                  onChange={(event) => update("username", event.target.value)}
                  autoComplete="username"
                  required
                  minLength={3}
                />
                {fieldError("username") && <span className="field-error">{fieldError("username")}</span>}
              </label>

              <label className={`field ${fieldError("email") ? "field-invalid" : ""}`}>
                <span className="field-label">Email *</span>
                <input
                  type="email"
                  value={form.email}
                  onChange={(event) => update("email", event.target.value)}
                  autoComplete="email"
                  required
                />
                {fieldError("email") && <span className="field-error">{fieldError("email")}</span>}
              </label>

              <label className="field">
                <span className="field-label">First name</span>
                <input
                  value={form.first_name}
                  onChange={(event) => update("first_name", event.target.value)}
                  autoComplete="given-name"
                />
              </label>

              <label className="field">
                <span className="field-label">Last name</span>
                <input
                  value={form.last_name}
                  onChange={(event) => update("last_name", event.target.value)}
                  autoComplete="family-name"
                />
              </label>

              <label className={`field ${fieldError("password") ? "field-invalid" : ""}`}>
                <span className="field-label">Password *</span>
                <input
                  type="password"
                  value={form.password}
                  onChange={(event) => update("password", event.target.value)}
                  autoComplete="new-password"
                  required
                  minLength={8}
                />
                <span className="field-hint">At least 8 characters, not entirely numeric.</span>
                {fieldError("password") && <span className="field-error">{fieldError("password")}</span>}
              </label>

              <label className={`field ${fieldError("password_confirm") ? "field-invalid" : ""}`}>
                <span className="field-label">Confirm password *</span>
                <input
                  type="password"
                  value={form.password_confirm}
                  onChange={(event) => update("password_confirm", event.target.value)}
                  autoComplete="new-password"
                  required
                />
                {fieldError("password_confirm") && (
                  <span className="field-error">{fieldError("password_confirm")}</span>
                )}
              </label>
            </div>

            <button type="submit" className="btn btn-primary btn-block" disabled={submitting}>
              {submitting ? <Spinner size={16} /> : <Icon name="plus" size={17} />}
              {submitting ? "Creating account…" : "Create account"}
            </button>
          </form>

          <p className="auth-switch">
            Already registered? <Link to="/login">Sign in instead</Link>
          </p>
        </div>
      </section>
    </div>
  );
}
