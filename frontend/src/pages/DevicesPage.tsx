import { useCallback, useMemo, useState, type FormEvent } from "react";

import { api, errorMessage } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Icon } from "../components/Icon";
import { useToast } from "../components/ToastProvider";
import {
  Badge,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  Modal,
  PageHeader,
  Spinner,
  StatCard,
} from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { copyText } from "../utils/clipboard";
import { formatDate, formatDateTime } from "../utils/format";
import type { Device } from "../types";

interface DeviceDraft {
  device_uid: string;
  name: string;
}

const EMPTY_DRAFT: DeviceDraft = { device_uid: "", name: "" };

export function DevicesPage() {
  const { user } = useAuth();
  const { notify } = useToast();
  const loader = useCallback(() => api.devices.list({ ordering: "name" }), []);
  const { data, error, loading, reload } = useAsync(loader);

  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<Device | null>(null);
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState<Device | null>(null);
  const [draft, setDraft] = useState<DeviceDraft>(EMPTY_DRAFT);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [revealed, setRevealed] = useState<Record<number, boolean>>({});
  const [rotating, setRotating] = useState<number | null>(null);

  const devices = useMemo(() => data ?? [], [data]);

  const visible = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (!term) return devices;
    return devices.filter((device) =>
      `${device.name} ${device.device_uid} ${device.owner_username}`.toLowerCase().includes(term),
    );
  }, [devices, search]);

  const online = devices.filter((device) => device.is_online).length;

  function openCreate() {
    setDraft(EMPTY_DRAFT);
    setFormError(null);
    setCreating(true);
  }

  function openEdit(device: Device) {
    setDraft({ device_uid: device.device_uid, name: device.name });
    setFormError(null);
    setEditing(device);
  }

  function closeForm() {
    if (saving) return;
    setCreating(false);
    setEditing(null);
    setFormError(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setFormError(null);
    try {
      if (editing) {
        await api.devices.update(editing.id, draft);
        notify(`${draft.name} was updated.`);
      } else {
        await api.devices.create(draft);
        notify(`${draft.name} is ready. Add food or send telemetry.`);
      }
      closeForm();
      reload();
    } catch (caught) {
      setFormError(errorMessage(caught));
    } finally {
      setSaving(false);
    }
  }

  async function handleRotate(device: Device) {
    if (
      !window.confirm(
        `Rotate the API key for ${device.name}? Firmware using the old key will stop working immediately.`,
      )
    ) {
      return;
    }
    setRotating(device.id);
    try {
      await api.devices.rotateKey(device.id);
      setRevealed((current) => ({ ...current, [device.id]: true }));
      notify("A new hardware key was issued. Update the device firmware now.", "info");
      reload();
    } catch (caught) {
      notify(errorMessage(caught), "error");
    } finally {
      setRotating(null);
    }
  }

  async function handleDelete() {
    if (!deleting) return;
    setSaving(true);
    try {
      await api.devices.remove(deleting.id);
      notify(`${deleting.name} and its inventory were removed.`);
      setDeleting(null);
      reload();
    } catch (caught) {
      notify(errorMessage(caught), "error");
    } finally {
      setSaving(false);
    }
  }

  async function copyKey(device: Device) {
    await copyText(device.api_key);
    notify("API key copied to the clipboard.");
  }

  const formOpen = creating || editing !== null;

  return (
    <>
      <PageHeader
        title="Smart fridges"
        subtitle="Register devices, manage hardware keys and keep an eye on connectivity."
        actions={
          <button type="button" className="btn btn-primary" onClick={openCreate}>
            <Icon name="plus" size={17} />
            Register fridge
          </button>
        }
      />

      <div className="stat-grid">
        <StatCard icon="fridge" label="Registered" value={devices.length} hint="Simulated or physical" />
        <StatCard
          icon="wifi"
          label="Online"
          value={online}
          hint={devices.length ? `${Math.round((online / devices.length) * 100)}% of the fleet` : "No devices yet"}
          tone="success"
        />
        <StatCard
          icon="wifiOff"
          label="Offline"
          value={devices.length - online}
          hint="Send a reading to bring a device online"
          tone="warning"
        />
        <StatCard
          icon="users"
          label="Scope"
          value={user?.is_admin ? "Whole fleet" : "My devices"}
          hint={user?.is_admin ? "System-owner visibility" : "Owner-isolated data"}
          tone="info"
        />
      </div>

      <Card
        title="Device fleet"
        subtitle="Each fridge has a unique UID and a secret key for ESP32 firmware."
        actions={
          <div className="search-box">
            <Icon name="search" size={16} />
            <input
              type="search"
              placeholder="Search devices…"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              aria-label="Search devices"
            />
          </div>
        }
      >
        {error && <ErrorBanner message={error} onRetry={reload} />}

        {loading && !data ? (
          <div className="page-loading">
            <Spinner size={22} />
            <span>Loading devices…</span>
          </div>
        ) : visible.length === 0 ? (
          <EmptyState
            icon="fridge"
            title={devices.length ? "No devices match your search" : "No fridges registered yet"}
            description={
              devices.length
                ? "Try a different name, UID or owner."
                : "Register your first fridge to start tracking inventory and telemetry."
            }
            action={
              !devices.length ? (
                <button type="button" className="btn btn-secondary btn-sm" onClick={openCreate}>
                  <Icon name="plus" size={16} />
                  Register fridge
                </button>
              ) : undefined
            }
          />
        ) : (
          <div className="device-card-grid">
            {visible.map((device) => (
              <article key={device.id} className="device-card">
                <header className="device-card-head">
                  <span className="device-icon">
                    <Icon name="fridge" size={22} />
                  </span>
                  <div className="device-title">
                    <strong>{device.name}</strong>
                    <small>{device.device_uid}</small>
                  </div>
                  <Badge tone={device.is_online ? "success" : "neutral"}>
                    {device.is_online ? "Online" : "Offline"}
                  </Badge>
                </header>

                <dl className="device-meta">
                  <div>
                    <dt>Owner</dt>
                    <dd>{device.owner_username}</dd>
                  </div>
                  <div>
                    <dt>Registered</dt>
                    <dd>{formatDate(device.created_at)}</dd>
                  </div>
                  <div>
                    <dt>Last activity</dt>
                    <dd>
                      {device.is_online ? "Telemetry received recently" : "No recent telemetry"}
                    </dd>
                  </div>
                </dl>

                <div className="api-key">
                  <span className="api-key-label">
                    <Icon name="key" size={14} />
                    Hardware API key
                  </span>
                  <code>{revealed[device.id] ? device.api_key : "•".repeat(28)}</code>
                  <div className="api-key-actions">
                    <button
                      type="button"
                      className="icon-btn icon-btn-sm"
                      onClick={() =>
                        setRevealed((current) => ({ ...current, [device.id]: !current[device.id] }))
                      }
                      aria-label={revealed[device.id] ? "Hide API key" : "Show API key"}
                      title={revealed[device.id] ? "Hide key" : "Show key"}
                    >
                      <Icon name={revealed[device.id] ? "eyeOff" : "eye"} size={15} />
                    </button>
                    <button
                      type="button"
                      className="icon-btn icon-btn-sm"
                      onClick={() => copyKey(device)}
                      aria-label="Copy API key"
                      title="Copy key"
                    >
                      <Icon name="copy" size={15} />
                    </button>
                  </div>
                </div>

                <footer className="device-card-foot">
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => openEdit(device)}>
                    <Icon name="edit" size={15} />
                    Edit
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => handleRotate(device)}
                    disabled={rotating === device.id}
                  >
                    {rotating === device.id ? <Spinner size={14} /> : <Icon name="key" size={15} />}
                    Rotate key
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm btn-danger-text"
                    onClick={() => setDeleting(device)}
                  >
                    <Icon name="trash" size={15} />
                    Delete
                  </button>
                </footer>
              </article>
            ))}
          </div>
        )}
      </Card>

      <Card title="Provisioning checklist" subtitle="What the ESP32 firmware needs to talk to FreshGuard">
        <ol className="steps-list">
          <li>
            <span>1</span>
            <div>
              <strong>Copy the hardware API key</strong>
              <p>Store it in the device's secure flash memory. Never ship it in a public repository.</p>
            </div>
          </li>
          <li>
            <span>2</span>
            <div>
              <strong>POST readings with the key</strong>
              <p>
                Send telemetry to <code>POST /api/sensors/</code> with the header{" "}
                <code>X-Device-API-Key</code>. The device is marked online automatically.
              </p>
            </div>
          </li>
          <li>
            <span>3</span>
            <div>
              <strong>Rotate when compromised</strong>
              <p>Rotating the key immediately invalidates the previous value, so re-flash the firmware.</p>
            </div>
          </li>
        </ol>
      </Card>

      <Modal
        open={formOpen}
        title={editing ? "Edit fridge" : "Register a fridge"}
        description={
          editing
            ? "Update the display name or hardware UID. Existing telemetry and food stay attached."
            : "Use the UID printed on the device, for example FRIDGE-001."
        }
        onClose={closeForm}
        footer={
          <>
            <button type="button" className="btn btn-ghost" onClick={closeForm} disabled={saving}>
              Cancel
            </button>
            <button type="submit" form="device-form" className="btn btn-primary" disabled={saving}>
              {saving ? <Spinner size={15} /> : <Icon name="check" size={16} />}
              {editing ? "Save changes" : "Register fridge"}
            </button>
          </>
        }
      >
        {formError && <ErrorBanner message={formError} />}
        <form id="device-form" className="form-stack" onSubmit={handleSubmit}>
          <Field label="Display name" htmlFor="device-name">
            <input
              id="device-name"
              value={draft.name}
              onChange={(event) => setDraft((current) => ({ ...current, name: event.target.value }))}
              placeholder="Kitchen fridge"
              required
              maxLength={120}
              autoFocus
            />
          </Field>
          <Field
            label="Hardware UID"
            htmlFor="device-uid"
            hint="Unique across the fleet. Letters, numbers and dashes are recommended."
          >
            <input
              id="device-uid"
              value={draft.device_uid}
              onChange={(event) =>
                setDraft((current) => ({ ...current, device_uid: event.target.value.toUpperCase() }))
              }
              placeholder="FRIDGE-001"
              required
              maxLength={64}
            />
          </Field>
          {editing && (
            <p className="muted small">
              Last registered {formatDateTime(editing.created_at)} · owner {editing.owner_username}
            </p>
          )}
        </form>
      </Modal>

      <Modal
        open={deleting !== null}
        title="Delete this fridge?"
        description="This permanently removes the device together with its food items and telemetry."
        size="sm"
        onClose={() => (saving ? undefined : setDeleting(null))}
        footer={
          <>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => setDeleting(null)}
              disabled={saving}
            >
              Keep fridge
            </button>
            <button type="button" className="btn btn-danger" onClick={handleDelete} disabled={saving}>
              {saving ? <Spinner size={15} /> : <Icon name="trash" size={16} />}
              Delete permanently
            </button>
          </>
        }
      >
        <p>
          You are about to delete <strong>{deleting?.name}</strong> ({deleting?.device_uid}). This action
          cannot be undone.
        </p>
      </Modal>
    </>
  );
}
