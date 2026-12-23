import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Icon } from "../components/Icon";
import {
  Badge,
  Card,
  EmptyState,
  ErrorBanner,
  PageHeader,
  Spinner,
  StatCard,
} from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { daysLabel, formatDateTime, freshnessLabel, freshnessTone } from "../utils/format";

// ⬇️ ESP32 device endpoint (live sensor data)
const ESP32_URL = "http://192.168.218.183/data";

export function DashboardPage() {
  const { user } = useAuth();

  // Live ESP32 sensor state — null until first fetch succeeds
  const [live, setLive] = useState(null);
  const [liveError, setLiveError] = useState(null);

  useEffect(() => {
    let stop = false;
    const load = async () => {
      try {
        const res = await fetch(ESP32_URL, { cache: "no-store" });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const d = await res.json();
        if (!stop) {
          setLive(d);
          setLiveError(null);
        }
      } catch (e) {
        if (!stop) setLiveError(e.message || "fetch failed");
      }
    };
    load();
    const id = setInterval(load, 1000);
    return () => {
      stop = true;
      clearInterval(id);
    };
  }, []);

  const loader = useCallback(async () => {
    const [summary, expiring, devices] = await Promise.all([
      api.analytics.summary(),
      api.food.list({ status: "expiring_soon", ordering: "expiry_date" }),
      api.devices.list({ ordering: "name" }),
    ]);
    return { summary, expiring: expiring.slice(0, 6), devices };
  }, []);

  const { data, error, loading, reload } = useAsync(loader);

  const firstName = user?.first_name || user?.display_name || user?.username || "there";

  return (
    <>
      <PageHeader
        title={`Welcome back, ${firstName}`}
        subtitle={new Intl.DateTimeFormat(undefined, {
          weekday: "long",
          month: "long",
          day: "numeric",
        }).format(new Date())}
        actions={
          <Link to="/inventory" className="btn btn-primary">
            <Icon name="plus" size={17} />
            Add food item
          </Link>
        }
      />

      {error && <ErrorBanner message={error} onRetry={reload} />}

      {loading && !data ? (
        <div className="page-loading">
          <Spinner size={24} />
          <span>Loading your kitchen…</span>
        </div>
      ) : data ? (
        <>
          <div className="stat-grid">
            <StatCard
              icon="fridge"
              label="Registered fridges"
              value={data.summary.total_devices}
              hint={`${data.summary.online_devices} online right now`}
              tone="brand"
            />
            <StatCard
              icon="box"
              label="Food items tracked"
              value={data.summary.total_food_items}
              hint={`${data.summary.fresh_items} fresh`}
              tone="info"
            />
            <StatCard
              icon="clock"
              label="Expiring within 3 days"
              value={data.summary.expiring_soon_items}
              hint="Prioritise these meals"
              tone="warning"
            />
            <StatCard
              icon="alert"
              label="Already expired"
              value={data.summary.expired_items}
              hint="Remove from the fridge"
              tone="danger"
            />
          </div>

          <div className="dashboard-grid">
            <Card
              title="Eat this first"
              subtitle="Items expiring in the next three days"
              actions={
                <Link to="/inventory" className="link-inline">
                  Open inventory <Icon name="arrowRight" size={15} />
                </Link>
              }
            >
              {data.expiring.length === 0 ? (
                <EmptyState
                  icon="check"
                  title="Nothing is about to expire"
                  description="Your fridge is in good shape. Add items to keep tracking freshness."
                  action={
                    <Link to="/inventory" className="btn btn-secondary btn-sm">
                      <Icon name="plus" size={16} />
                      Add an item
                    </Link>
                  }
                />
              ) : (
                <ul className="food-list">
                  {data.expiring.map((item) => (
                    <li key={item.id} className="food-row">
                      <span className="food-avatar">
                        <Icon name="box" size={18} />
                      </span>
                      <div className="food-main">
                        <strong>{item.name}</strong>
                        <small>
                          {item.quantity} × {item.device_name ?? "Account inventory"} ·{" "}
                          {item.storage_location}
                        </small>
                      </div>
                      <div className="food-side">
                        <Badge tone={freshnessTone(item.freshness_status)}>
                          {freshnessLabel(item.freshness_status)}
                        </Badge>
                        <small>{daysLabel(item.days_until_expiry)}</small>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <div className="stack">
              <Card title="Latest sensor reading" subtitle="Newest telemetry across your devices">
                {/* ⬇️ THIS CARD NOW SHOWS LIVE ESP32 DATA */}
                {live ? (
                  <div className="sensor-snapshot">
                    <div className="sensor-metric">
                      <Icon name="thermometer" size={20} />
                      <strong>
                        {live.temp_c != null ? Number(live.temp_c).toFixed(1) : "—"}°C
                      </strong>
                      <span>Temperature</span>
                    </div>
                    <div className="sensor-metric">
                      <Icon name="leaf" size={20} />
                      <strong>
                        {live.humidity_pct != null ? Number(live.humidity_pct).toFixed(0) : "—"}%
                      </strong>
                      <span>Humidity</span>
                    </div>
                    <div className="sensor-metric">
                      <Icon name="wifi" size={20} />
                      <strong>
                        {live.gas_raw != null ? Number(live.gas_raw).toFixed(0) : "—"}
                      </strong>
                      <span>Air quality</span>
                    </div>
                    <p className="sensor-meta">
                      ESP32 · {live.ts ? live.ts.replace("T", " ") : "—"}
                    </p>
                  </div>
                ) : liveError ? (
                  <EmptyState
                    icon="thermometer"
                    title="ESP32 not reachable"
                    description={`Could not fetch ${ESP32_URL} — ${liveError}`}
                  />
                ) : (
                  <div className="page-loading">
                    <Spinner size={20} />
                    <span>Connecting to ESP32…</span>
                  </div>
                )}
              </Card>

              <Card
                title="Your fridges"
                subtitle={`${data.devices.filter((device) => device.is_online).length} of ${data.devices.length} online`}
                actions={
                  <Link to="/devices" className="link-inline">
                    Manage <Icon name="arrowRight" size={15} />
                  </Link>
                }
              >
                {data.devices.length === 0 ? (
                  <EmptyState
                    icon="fridge"
                    title="No fridges registered"
                    description="Register a device to start adding food and collecting sensor data."
                    action={
                      <Link to="/devices" className="btn btn-secondary btn-sm">
                        <Icon name="plus" size={16} />
                        Register fridge
                      </Link>
                    }
                  />
                ) : (
                  <ul className="device-list compact">
                    {data.devices.slice(0, 4).map((device) => (
                      <li key={device.id}>
                        <span className={`status-dot ${device.is_online ? "is-online" : "is-offline"}`} />
                        <div>
                          <strong>{device.name}</strong>
                          <small>{device.device_uid}</small>
                        </div>
                        <Badge tone={device.is_online ? "success" : "neutral"}>
                          {device.is_online ? "Online" : "Offline"}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>
          </div>

          <div className="quick-actions">
            <Link to="/sensors" className="quick-action">
              <Icon name="thermometer" size={20} />
              <div>
                <strong>Log a sensor reading</strong>
                <span>Simulate temperature and humidity</span>
              </div>
            </Link>
            <Link to="/assistant" className="quick-action">
              <Icon name="chat" size={20} />
              <div>
                <strong>Ask the food assistant</strong>
                <span>Storage advice in English</span>
              </div>
            </Link>
            <Link to="/ai-insights" className="quick-action">
              <Icon name="sparkles" size={20} />
              <div>
                <strong>Identify a food image</strong>
                <span>Powered by the champion vision model</span>
              </div>
            </Link>
          </div>
        </>
      ) : null}
    </>
  );
}