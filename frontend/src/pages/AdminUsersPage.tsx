import { useCallback, useMemo, useState } from "react";

import { api } from "../api/client";
import { Icon } from "../components/Icon";
import {
  Badge,
  Card,
  EmptyState,
  ErrorBanner,
  Notice,
  PageHeader,
  Spinner,
  StatCard,
} from "../components/ui";
import { useAsync } from "../hooks/useAsync";
import { formatDate, relativeTime } from "../utils/format";
import type { Role } from "../types";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (!parts.length) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function AdminUsersPage() {
  const loader = useCallback(() => api.auth.users({ ordering: "-date_joined" }), []);
  const { data, error, loading, reload } = useAsync(loader);

  const [search, setSearch] = useState("");
  const [role, setRole] = useState<"" | Role>("");
  const [status, setStatus] = useState<"" | "active" | "inactive">("");

  const users = useMemo(() => data ?? [], [data]);

  const counts = useMemo(
    () => ({
      total: users.length,
      admins: users.filter((user) => user.role === "ADMIN").length,
      customers: users.filter((user) => user.role === "CUSTOMER").length,
      active: users.filter((user) => user.is_active).length,
    }),
    [users],
  );

  const visible = useMemo(() => {
    const term = search.trim().toLowerCase();
    return users.filter((user) => {
      if (term && !`${user.username} ${user.email} ${user.display_name}`.toLowerCase().includes(term)) {
        return false;
      }
      if (role && user.role !== role) return false;
      if (status === "active" && !user.is_active) return false;
      if (status === "inactive" && user.is_active) return false;
      return true;
    });
  }, [users, search, role, status]);

  return (
    <>
      <PageHeader
        title="User accounts"
        subtitle="System-owner view of every registered customer and administrator."
        actions={
          <button type="button" className="btn btn-ghost" onClick={reload} disabled={loading}>
            <Icon name="refresh" size={17} />
            Refresh
          </button>
        }
      />

      <Notice tone="info" icon="shield">
        Public registration always creates customers. Create additional system owners with the Django
        admin site or the <code>createsuperuser</code> command.
      </Notice>

      <div className="stat-grid">
        <StatCard icon="users" label="Total accounts" value={counts.total} hint="All roles" />
        <StatCard icon="shield" label="System owners" value={counts.admins} hint="Full fleet access" tone="admin" />
        <StatCard icon="users" label="Customers" value={counts.customers} hint="Owner-isolated data" tone="customer" />
        <StatCard icon="check" label="Active" value={counts.active} hint="Can sign in" tone="success" />
      </div>

      <Card
        title="Directory"
        subtitle={`${visible.length} of ${users.length} accounts`}
        actions={
          <div className="filter-bar filter-bar-inline">
            <div className="search-box">
              <Icon name="search" size={16} />
              <input
                type="search"
                placeholder="Search name or email…"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                aria-label="Search users"
              />
            </div>
            <select
              value={role}
              onChange={(event) => setRole(event.target.value as "" | Role)}
              aria-label="Filter by role"
            >
              <option value="">All roles</option>
              <option value="ADMIN">System owners</option>
              <option value="CUSTOMER">Customers</option>
            </select>
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value as "" | "active" | "inactive")}
              aria-label="Filter by status"
            >
              <option value="">Any status</option>
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </select>
          </div>
        }
      >
        {error && <ErrorBanner message={error} onRetry={reload} />}

        {loading && !data ? (
          <div className="page-loading">
            <Spinner size={22} />
            <span>Loading user accounts…</span>
          </div>
        ) : visible.length === 0 ? (
          <EmptyState
            icon="users"
            title="No accounts match your filters"
            description="Adjust the search term, role or status filter."
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Account</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Joined</th>
                  <th>Last login</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((user) => (
                  <tr key={user.id}>
                    <td>
                      <div className="user-cell">
                        <span className="avatar avatar-sm">{initials(user.display_name)}</span>
                        <div className="cell-stack">
                          <strong>{user.display_name}</strong>
                          <small>@{user.username}</small>
                        </div>
                      </div>
                    </td>
                    <td>
                      <a href={`mailto:${user.email}`} className="table-link">
                        {user.email}
                      </a>
                    </td>
                    <td>
                      <Badge tone={user.role === "ADMIN" ? "admin" : "customer"}>
                        {user.role === "ADMIN" ? "System owner" : "Customer"}
                      </Badge>
                    </td>
                    <td>
                      <Badge tone={user.is_active ? "success" : "neutral"}>
                        {user.is_active ? "Active" : "Disabled"}
                      </Badge>
                    </td>
                    <td>{formatDate(user.date_joined)}</td>
                    <td>{user.last_login ? relativeTime(user.last_login) : "Never"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Role model" subtitle="How access is enforced by the API">
        <div className="role-grid">
          <div className="role-card">
            <span className="role-icon">
              <Icon name="shield" size={20} />
            </span>
            <h3>System owner</h3>
            <ul className="feature-list">
              <li>
                <Icon name="check" size={15} /> Sees every device, food item and sensor reading
              </li>
              <li>
                <Icon name="check" size={15} /> Can search, create and delete across the fleet
              </li>
              <li>
                <Icon name="check" size={15} /> Has access to the user directory and fleet summary
              </li>
            </ul>
          </div>
          <div className="role-card">
            <span className="role-icon">
              <Icon name="users" size={20} />
            </span>
            <h3>Customer</h3>
            <ul className="feature-list">
              <li>
                <Icon name="check" size={15} /> Only sees devices and inventory they own
              </li>
              <li>
                <Icon name="check" size={15} /> Cannot read another customer's telemetry or chat
              </li>
              <li>
                <Icon name="check" size={15} /> Can register devices and manage their own food
              </li>
            </ul>
          </div>
        </div>
      </Card>
    </>
  );
}
