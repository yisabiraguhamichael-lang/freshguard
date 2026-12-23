import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api, errorMessage } from "../api/client";
import { Icon } from "../components/Icon";
import { useToast } from "../components/ToastProvider";
import {
  Badge,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  Notice,
  PageHeader,
  Spinner,
  StatCard,
} from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { formatDateTime, relativeTime } from "../utils/format";
import type { SensorLog } from "../types";

interface SparklineProps {
  values: number[];
  tone: "temperature" | "humidity" | "air";
  unit: string;
  label: string;
}

function buildPoints(values: number[], width: number, height: number, padding: number): string {
  if (values.length === 0) return "";
  if (values.length === 1) {
    const middle = height / 2;
    return `${padding},${middle} ${width - padding},${middle}`;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const usableWidth = width - padding * 2;
  const usableHeight = height - padding * 2;
  return values
    .map((value, index) => {
      const x = padding + (index / (values.length - 1)) * usableWidth;
      const y = padding + (1 - (value - min) / span) * usableHeight;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function Sparkline({ values, tone, unit, label }: SparklineProps) {
  const width = 520;
  const height = 150;
  const padding = 14;
  const min = values.length ? Math.min(...values) : 0;
  const max = values.length ? Math.max(...values) : 0;
  const points = buildPoints(values, width, height, padding);
  const area = points ? `${padding},${height - padding} ${points} ${width - padding},${height - padding}` : "";
  const gradientId = `spark-${tone}`;

  return (
    <figure className={`sparkline sparkline-${tone}`}>
      <figcaption>
        <span>{label}</span>
        <span className="spark-range">
          {values.length ? `${min.toFixed(1)} – ${max.toFixed(1)} ${unit}` : "No data"}
        </span>
      </figcaption>
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${label} trend`}>
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="currentColor" stopOpacity="0.28" />
            <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0.25, 0.5, 0.75].map((ratio) => (
          <line
            key={ratio}
            x1={padding}
            x2={width - padding}
            y1={padding + ratio * (height - padding * 2)}
            y2={padding + ratio * (height - padding * 2)}
            className="spark-grid"
          />
        ))}
        {area && <polygon points={area} fill={`url(#${gradientId})`} stroke="none" />}
        {points && <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2.4" />}
      </svg>
      <div className="spark-axis">
        <span>{values.length ? "oldest" : "—"}</span>
        <span>{values.length ? "newest" : "—"}</span>
      </div>
    </figure>
  );
}

function temperatureTone(value: number): "success" | "warning" | "danger" {
  if (value <= 8 && value >= -25) return "success";
  if (value <= 12) return "warning";
  return "danger";
}

function humidityTone(value: number): "success" | "warning" | "danger" {
  if (value >= 30 && value <= 70) return "success";
  if (value >= 20 && value <= 85) return "warning";
  return "danger";
}

function airTone(value: number | null): "success" | "warning" | "danger" | "neutral" {
  if (value === null) return "neutral";
  if (value <= 1000) return "success";
  if (value <= 2000) return "warning";
  return "danger";
}

export function SensorsPage() {
  const { notify } = useToast();

  const devicesLoader = useCallback(() => api.devices.list({ ordering: "name" }), []);
  const {
    data: devices,
    error: devicesError,
    loading: devicesLoading,
    reload: reloadDevices,
  } = useAsync(devicesLoader);

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const activeDevice = useMemo(() => {
    if (!devices?.length) return null;
    return devices.find((device) => device.id === selectedId) ?? devices[0];
  }, [devices, selectedId]);

  const logsLoader = useCallback(async () => {
    if (!activeDevice) return [] as SensorLog[];
    return api.sensors.list({ device: activeDevice.id, ordering: "-timestamp" });
  }, [activeDevice]);

  const {
    data: logs,
    error: logsError,
    loading: logsLoading,
    reload: reloadLogs,
  } = useAsync(logsLoader, [activeDevice?.id]);

  const [temperature, setTemperature] = useState("4.5");
  const [humidity, setHumidity] = useState("62");
  const [airQuality, setAirQuality] = useState("420");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!activeDevice) return;
    const timer = window.setInterval(() => {
      void reloadLogs();
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [activeDevice, reloadLogs]);

  const readings = logs ?? [];
  const latest = readings[0] ?? null;

  const charts = useMemo(() => {
    const chronological = [...readings].reverse().slice(-24);
    return {
      temperatures: chronological.map((log) => Number(log.temperature)),
      humidities: chronological.map((log) => Number(log.humidity)),
      air: chronological
        .map((log) => (log.air_quality === null ? null : Number(log.air_quality)))
        .filter((value): value is number => value !== null),
    };
  }, [readings]);

  const comfort = useMemo(() => {
    if (!latest) return { temp: "neutral" as const, humidity: "neutral" as const, air: "neutral" as const };
    return {
      temp: temperatureTone(Number(latest.temperature)),
      humidity: humidityTone(Number(latest.humidity)),
      air: airTone(latest.air_quality === null ? null : Number(latest.air_quality)),
    };
  }, [latest]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeDevice) return;
    setSubmitting(true);
    setFormError(null);
    try {
      await api.sensors.create({
        device: activeDevice.id,
        temperature: Number(temperature),
        humidity: Number(humidity),
        air_quality: airQuality.trim() === "" ? null : Number(airQuality),
      });
      notify(`Reading recorded for ${activeDevice.name}.`);
      await reloadLogs();
      await reloadDevices();
    } catch (caught) {
      setFormError(errorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  }

  function simulate() {
    setTemperature((3.2 + Math.random() * 2.6).toFixed(1));
    setHumidity((55 + Math.random() * 15).toFixed(0));
    setAirQuality((300 + Math.random() * 500).toFixed(0));
  }

  if (devicesLoading && !devices) {
    return (
      <div className="page-loading">
        <Spinner size={22} />
        <span>Loading sensors…</span>
      </div>
    );
  }

  if (!devices?.length) {
    return (
      <>
        <PageHeader title="Sensors" subtitle="Live temperature, humidity and air quality telemetry." />
        {devicesError && <ErrorBanner message={devicesError} onRetry={reloadDevices} />}
        <EmptyState
          icon="thermometer"
          title="No devices to monitor"
          description="Register a fridge first, then send readings from the dashboard or from your ESP32 firmware."
          action={
            <Link to="/devices" className="btn btn-primary btn-sm">
              <Icon name="plus" size={16} />
              Register a fridge
            </Link>
          }
        />
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Sensors"
        subtitle="Live temperature, humidity and air quality telemetry from your fleet."
        actions={
          <>
            <select
              value={activeDevice?.id ?? ""}
              onChange={(event) => setSelectedId(Number(event.target.value))}
              aria-label="Select device"
            >
              {devices.map((device) => (
                <option key={device.id} value={device.id}>
                  {device.name} ({device.device_uid})
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => {
                void reloadLogs();
                void reloadDevices();
              }}
              disabled={logsLoading}
            >
              <Icon name="refresh" size={17} />
              Refresh
            </button>
          </>
        }
      />

      {devicesError && <ErrorBanner message={devicesError} onRetry={reloadDevices} />}

      <div className="stat-grid">
        <StatCard
          icon="thermometer"
          label="Temperature"
          value={latest ? `${Number(latest.temperature).toFixed(1)}°C` : "—"}
          hint={latest ? `Updated ${relativeTime(latest.timestamp)}` : "No readings yet"}
          tone={comfort.temp}
        />
        <StatCard
          icon="leaf"
          label="Humidity"
          value={latest ? `${Number(latest.humidity).toFixed(0)}%` : "—"}
          hint="Target range 30–70%"
          tone={comfort.humidity}
        />
        <StatCard
          icon="wifi"
          label="Air quality"
          value={latest?.air_quality ? Number(latest.air_quality).toFixed(0) : "—"}
          hint="Lower is better"
          tone={comfort.air}
        />
        <StatCard
          icon="clock"
          label="Readings"
          value={readings.length}
          hint={`For ${activeDevice?.name ?? "this device"}`}
          tone="info"
        />
      </div>

      <div className="sensor-layout">
        <div className="stack">
          <Card
            title="Temperature trend"
            subtitle="Last 24 readings, oldest to newest"
            actions={
              latest ? (
                <Badge tone={comfort.temp}>
                  {comfort.temp === "success" ? "In range" : comfort.temp === "warning" ? "Slightly warm" : "Check fridge"}
                </Badge>
              ) : undefined
            }
          >
            {charts.temperatures.length ? (
              <Sparkline
                values={charts.temperatures}
                tone="temperature"
                unit="°C"
                label="Temperature"
              />
            ) : (
              <EmptyState
                icon="thermometer"
                title="No temperature history"
                description="Record a reading with the form on the right or connect your hardware."
              />
            )}
          </Card>

          <Card title="Humidity trend" subtitle="Relative humidity percentage">
            {charts.humidities.length ? (
              <Sparkline values={charts.humidities} tone="humidity" unit="%" label="Humidity" />
            ) : (
              <EmptyState icon="leaf" title="No humidity history" description="Send a reading to start the trend." />
            )}
          </Card>
        </div>

        <div className="stack">
          <Card title="Record a reading" subtitle="Simulate telemetry or test your hardware contract">
            {formError && <ErrorBanner message={formError} />}
            <form className="form-stack" onSubmit={handleSubmit}>
              <Field label="Fridge" htmlFor="sensor-device">
                <select
                  id="sensor-device"
                  value={activeDevice?.id ?? ""}
                  onChange={(event) => setSelectedId(Number(event.target.value))}
                >
                  {devices.map((device) => (
                    <option key={device.id} value={device.id}>
                      {device.name}
                    </option>
                  ))}
                </select>
              </Field>

              <div className="form-grid">
                <Field label="Temperature (°C)" htmlFor="sensor-temperature">
                  <input
                    id="sensor-temperature"
                    type="number"
                    step="0.1"
                    min={-50}
                    max={100}
                    value={temperature}
                    onChange={(event) => setTemperature(event.target.value)}
                    required
                  />
                </Field>
                <Field label="Humidity (%)" htmlFor="sensor-humidity">
                  <input
                    id="sensor-humidity"
                    type="number"
                    step="0.1"
                    min={0}
                    max={100}
                    value={humidity}
                    onChange={(event) => setHumidity(event.target.value)}
                    required
                  />
                </Field>
              </div>

              <Field
                label="Air quality (optional)"
                htmlFor="sensor-air"
                hint="Raw index; typical indoor air is under 1000."
              >
                <input
                  id="sensor-air"
                  type="number"
                  step="1"
                  min={0}
                  max={10000}
                  value={airQuality}
                  onChange={(event) => setAirQuality(event.target.value)}
                  placeholder="420"
                />
              </Field>

              <div className="form-actions">
                <button type="button" className="btn btn-ghost" onClick={simulate}>
                  <Icon name="sparkles" size={16} />
                  Generate values
                </button>
                <button type="submit" className="btn btn-primary" disabled={submitting}>
                  {submitting ? <Spinner size={15} /> : <Icon name="plus" size={16} />}
                  Record reading
                </button>
              </div>
            </form>
          </Card>

          <Card title="Hardware contract" subtitle="ESP32 firmware payload">
            <pre className="code-block">{`POST /api/sensors/
X-Device-API-Key: <device key>
Content-Type: application/json

{
  "temperature": 4.2,
  "humidity": 61.5,
  "air_quality": 380
}`}</pre>
            <Notice tone="info" icon="shield">
              A device-key write is pinned to the key's own fridge, so telemetry cannot be injected into
              another device.
            </Notice>
          </Card>
        </div>
      </div>

      <Card
        title="Recent readings"
        subtitle={activeDevice ? `Newest first · ${activeDevice.device_uid}` : undefined}
        actions={
          logsLoading ? (
            <span className="inline-loading">
              <Spinner size={14} /> Refreshing
            </span>
          ) : undefined
        }
      >
        {logsError && <ErrorBanner message={logsError} onRetry={reloadLogs} />}

        {logsLoading && !logs ? (
          <div className="page-loading">
            <Spinner size={22} />
            <span>Loading telemetry…</span>
          </div>
        ) : readings.length === 0 ? (
          <EmptyState
            icon="thermometer"
            title="No readings yet"
            description="Use the form above to simulate a reading and mark this device online."
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Timestamp</th>
                  <th className="align-right">Temperature</th>
                  <th className="align-right">Humidity</th>
                  <th className="align-right">Air quality</th>
                  <th>Assessment</th>
                </tr>
              </thead>
              <tbody>
                {readings.slice(0, 25).map((log) => {
                  const tempTone = temperatureTone(Number(log.temperature));
                  return (
                    <tr key={log.id}>
                      <td>
                        <div className="cell-stack">
                          <span>{formatDateTime(log.timestamp)}</span>
                          <small>{relativeTime(log.timestamp)}</small>
                        </div>
                      </td>
                      <td className={`align-right mono ${tempTone === "danger" ? "text-danger" : ""}`}>
                        {Number(log.temperature).toFixed(1)}°C
                      </td>
                      <td className="align-right mono">{Number(log.humidity).toFixed(1)}%</td>
                      <td className="align-right mono">
                        {log.air_quality === null ? "—" : Number(log.air_quality).toFixed(0)}
                      </td>
                      <td>
                        <Badge tone={tempTone}>
                          {tempTone === "success"
                            ? "Healthy"
                            : tempTone === "warning"
                              ? "Monitor"
                              : "Out of range"}
                        </Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
