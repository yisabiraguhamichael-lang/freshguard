import { useCallback, useMemo } from "react";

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
import { freshnessLabel, freshnessTone, percent } from "../utils/format";

interface BarDatum {
  label: string;
  value: number;
  tone?: "brand" | "success" | "warning" | "danger" | "info" | "neutral";
}

function BarList({ data, unit = "items" }: { data: BarDatum[]; unit?: string }) {
  const max = Math.max(...data.map((entry) => entry.value), 1);
  if (!data.length) {
    return <p className="muted small">No data available yet.</p>;
  }
  return (
    <ul className="bar-list">
      {data.map((entry) => (
        <li key={entry.label}>
          <div className="bar-label">
            <span>{entry.label}</span>
            <strong>
              {entry.value} <small>{unit}</small>
            </strong>
          </div>
          <div className="bar-track">
            <span
              className={`bar-fill tone-${entry.tone ?? "brand"}`}
              style={{ width: `${Math.max((entry.value / max) * 100, entry.value ? 4 : 0)}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

export function AnalyticsPage() {
  const { user } = useAuth();

  const loader = useCallback(async () => {
    const [summary, devices, food] = await Promise.all([
      api.analytics.summary(),
      api.devices.list({ ordering: "name" }),
      api.food.list({ ordering: "expiry_date" }),
    ]);
    return { summary, devices, food };
  }, []);

  const { data, error, loading, reload } = useAsync(loader);

  const analytics = useMemo(() => {
    if (!data) return null;
    const { summary, devices, food } = data;

    const categoryCounts = new Map<string, number>();
    const storageCounts = new Map<string, number>();
    const deviceCounts = new Map<number, { total: number; expiring: number; expired: number }>();
    let accountInventoryCount = 0;

    for (const item of food) {
      categoryCounts.set(item.category || "Uncategorized", (categoryCounts.get(item.category || "Uncategorized") ?? 0) + item.quantity);
      storageCounts.set(item.storage_location, (storageCounts.get(item.storage_location) ?? 0) + item.quantity);
      if (item.device === null) {
        accountInventoryCount += item.quantity;
        continue;
      }
      const entry = deviceCounts.get(item.device) ?? { total: 0, expiring: 0, expired: 0 };
      entry.total += item.quantity;
      if (item.freshness_status === "expiring_soon") entry.expiring += 1;
      if (item.freshness_status === "expired") entry.expired += 1;
      deviceCounts.set(item.device, entry);
    }

    const categoryBars: BarDatum[] = [...categoryCounts.entries()]
      .map(([label, value]) => ({ label, value, tone: "brand" as const }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 8);

    const storageBars: BarDatum[] = ["Fridge", "Freezer", "Pantry"].map((label) => ({
      label,
      value: storageCounts.get(label) ?? 0,
      tone: label === "Fridge" ? "info" : label === "Freezer" ? "brand" : "warning",
    }));

    const freshnessTotal = summary.fresh_items + summary.expiring_soon_items + summary.expired_items || 1;
    const freshnessBars: BarDatum[] = [
      {
        label: "Fresh",
        value: summary.fresh_items,
        tone: "success",
      },
      {
        label: "Expiring soon",
        value: summary.expiring_soon_items,
        tone: "warning",
      },
      {
        label: "Expired",
        value: summary.expired_items,
        tone: "danger",
      },
    ];

    const deviceRows = devices.map((device) => {
      const counts = deviceCounts.get(device.id) ?? { total: 0, expiring: 0, expired: 0 };
      return { device, ...counts };
    });

    return {
      summary,
      devices,
      food,
      categoryBars,
      storageBars,
      freshnessBars,
      freshnessTotal,
      deviceRows,
      accountInventoryCount,
    };
  }, [data]);

  return (
    <>
      <PageHeader
        title="Analytics"
        subtitle={
          user?.is_admin
            ? "Fleet-wide inventory health and utilisation for system owners."
            : "Inventory health across your account and smart fridges."
        }
        actions={
          <button type="button" className="btn btn-ghost" onClick={reload} disabled={loading}>
            <Icon name="refresh" size={17} />
            Refresh
          </button>
        }
      />

      {error && <ErrorBanner message={error} onRetry={reload} />}

      {loading && !analytics ? (
        <div className="page-loading">
          <Spinner size={24} />
          <span>Crunching your inventory…</span>
        </div>
      ) : analytics ? (
        <>
          <div className="stat-grid">
            <StatCard
              icon="fridge"
              label="Fleet size"
              value={analytics.summary.total_devices}
              hint={`${analytics.summary.online_devices} online`}
            />
            <StatCard
              icon="box"
              label="Items tracked"
              value={analytics.summary.total_food_items}
              hint={`${analytics.devices.length} devices contributing`}
              tone="info"
            />
            <StatCard
              icon="clock"
              label="At-risk items"
              value={analytics.summary.expiring_soon_items + analytics.summary.expired_items}
              hint={`${percent(
                (analytics.summary.expiring_soon_items + analytics.summary.expired_items) /
                  (analytics.summary.total_food_items || 1),
              )} of inventory`}
              tone="warning"
            />
            <StatCard
              icon="check"
              label="Fresh share"
              value={percent(analytics.summary.fresh_items / (analytics.summary.total_food_items || 1), 0)}
              hint="More than 3 days remaining"
              tone="success"
            />
          </div>

          <div className="analytics-grid">
            <Card title="Freshness mix" subtitle="Items grouped by expiry urgency">
              <div className="freshness-visual">
                {analytics.freshnessBars.map((bar) => (
                  <div key={bar.label} className={`freshness-segment tone-${bar.tone}`}>
                    <span style={{ flexGrow: Math.max(bar.value, 0.001) }} />
                  </div>
                ))}
              </div>
              <ul className="legend-list">
                {analytics.freshnessBars.map((bar) => (
                  <li key={bar.label}>
                    <span className={`legend-dot tone-${bar.tone}`} />
                    <span>{bar.label}</span>
                    <strong>{bar.value}</strong>
                    <small>{percent(bar.value / analytics.freshnessTotal, 0)}</small>
                  </li>
                ))}
              </ul>
              <div className="freshness-callout">
                <Icon name={analytics.summary.expired_items ? "alert" : "check"} size={18} />
                <p>
                  {analytics.summary.expired_items
                    ? `${analytics.summary.expired_items} expired item${
                        analytics.summary.expired_items === 1 ? "" : "s"
                      } should be removed to keep the fridge safe.`
                    : "No expired items right now. Nice work keeping the fridge clean."}
                </p>
              </div>
            </Card>

            <Card title="Category distribution" subtitle="Quantity by food category">
              <BarList data={analytics.categoryBars} />
            </Card>

            <Card title="Storage locations" subtitle="Where your quantity is stored">
              <BarList data={analytics.storageBars} />
              <div className="micro-stats">
                <div>
                  <span>Fridge</span>
                  <strong>{analytics.storageBars[0]?.value ?? 0}</strong>
                </div>
                <div>
                  <span>Freezer</span>
                  <strong>{analytics.storageBars[1]?.value ?? 0}</strong>
                </div>
                <div>
                  <span>Pantry</span>
                  <strong>{analytics.storageBars[2]?.value ?? 0}</strong>
                </div>
              </div>
            </Card>

            <Card title="Expiry watchlist" subtitle="The five items closest to expiry">
              {analytics.food.length === 0 ? (
                <EmptyState icon="box" title="No items to watch" description="Add food to see the next expiries." />
              ) : (
                <ul className="watch-list">
                  {analytics.food.slice(0, 5).map((item) => (
                    <li key={item.id}>
                      <div>
                        <strong>{item.name}</strong>
                        <small>
                          {item.device_name} · {item.storage_location}
                        </small>
                      </div>
                      <div className="watch-side">
                        <Badge tone={freshnessTone(item.freshness_status)}>
                          {freshnessLabel(item.freshness_status)}
                        </Badge>
                        <small>
                          {item.days_until_expiry < 0
                            ? `${Math.abs(item.days_until_expiry)}d overdue`
                            : item.days_until_expiry === 0
                              ? "today"
                              : `${item.days_until_expiry}d`}
                        </small>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          <Card
            title="Device breakdown"
            subtitle="Per-fridge counts; account-level inventory is not assigned to a device."
          >
            {analytics.deviceRows.length === 0 ? (
              <EmptyState icon="fridge" title="No devices yet" description="Register a fridge to see per-device analytics." />
            ) : (
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Fridge</th>
                      <th>Owner</th>
                      <th>Status</th>
                      <th className="align-right">Items</th>
                      <th className="align-right">Expiring</th>
                      <th className="align-right">Expired</th>
                      <th>Health</th>
                    </tr>
                  </thead>
                  <tbody>
                    {analytics.deviceRows.map(({ device, total, expiring, expired }) => {
                      const tone = expired ? "danger" : expiring ? "warning" : "success";
                      return (
                        <tr key={device.id}>
                          <td>
                            <div className="cell-stack">
                              <strong>{device.name}</strong>
                              <small>{device.device_uid}</small>
                            </div>
                          </td>
                          <td>{device.owner_username}</td>
                          <td>
                            <Badge tone={device.is_online ? "success" : "neutral"}>
                              {device.is_online ? "Online" : "Offline"}
                            </Badge>
                          </td>
                          <td className="align-right">{total}</td>
                          <td className="align-right">{expiring}</td>
                          <td className="align-right">{expired}</td>
                          <td>
                            <Badge tone={tone}>
                              {tone === "danger" ? "Needs attention" : tone === "warning" ? "Watch" : "Healthy"}
                            </Badge>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {analytics.accountInventoryCount > 0 && (
              <p className="muted small">
                Account inventory: {analytics.accountInventoryCount} item
                {analytics.accountInventoryCount === 1 ? "" : "s"} not linked to a fridge.
              </p>
            )}
          </Card>

          {analytics.summary.users && (
            <Card title="Account overview" subtitle="System-owner view across every registered user">
              <div className="stat-grid stat-grid-tight">
                <StatCard icon="users" label="Total users" value={analytics.summary.users.total} />
                <StatCard icon="shield" label="System owners" value={analytics.summary.users.admins} tone="admin" />
                <StatCard
                  icon="users"
                  label="Customers"
                  value={analytics.summary.users.customers}
                  tone="customer"
                />
                <StatCard
                  icon="fridge"
                  label="Devices per customer"
                  value={
                    analytics.summary.users.customers
                      ? (analytics.summary.total_devices / analytics.summary.users.customers).toFixed(1)
                      : "—"
                  }
                  tone="info"
                />
              </div>
            </Card>
          )}
        </>
      ) : null}
    </>
  );
}
