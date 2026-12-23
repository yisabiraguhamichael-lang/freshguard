import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { config } from "../config";
import { cx } from "./ui";
import { ChatWidget } from "./ChatWidget";
import { Icon, type IconName } from "./Icon";
import { ProductStatus } from "./ProductStatus";
import { ServiceStatus } from "./ServiceStatus";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  end?: boolean;
  adminOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "Dashboard", icon: "dashboard", end: true },
  { to: "/inventory", label: "Inventory", icon: "box" },
  { to: "/devices", label: "Devices", icon: "fridge" },
  { to: "/sensors", label: "Sensors", icon: "thermometer" },
  { to: "/analytics", label: "Analytics", icon: "chart" },
  { to: "/assistant", label: "Food assistant", icon: "chat" },
  { to: "/ai-insights", label: "AI insights", icon: "sparkles" },
  { to: "/admin/users", label: "Users", icon: "users", adminOnly: true },
];

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (!parts.length) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [sidebarOpen, setSidebarOpen] = useState(false);

  useEffect(() => {
    setSidebarOpen(false);
  }, [location.pathname]);

  const items = NAV_ITEMS.filter((item) => !item.adminOnly || user?.is_admin);
  const current = [...items]
    .sort((a, b) => b.to.length - a.to.length)
    .find((item) => (item.end ? location.pathname === item.to : location.pathname.startsWith(item.to)));

  function handleLogout() {
    logout();
    navigate("/login", { replace: true });
  }

  return (
    <div className="app-shell">
      <aside className={cx("sidebar", sidebarOpen && "is-open")}>
        <div className="brand">
          <span className="brand-mark">
            <Icon name="leaf" size={20} />
          </span>
          <span className="brand-text">
            <strong>{config.appName}</strong>
            <small>{config.appTagline}</small>
          </span>
        </div>

        <nav className="nav" aria-label="Main navigation">
          <span className="nav-label">Workspace</span>
          {items.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => cx("nav-item", isActive && "is-active")}
            >
              <Icon name={item.icon} size={19} />
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <ServiceStatus />
          <div className="user-chip">
            <span className="avatar">{initials(user?.display_name ?? user?.username ?? "?")}</span>
            <span className="user-chip-text">
              <strong>{user?.display_name ?? user?.username}</strong>
              <small>{user?.is_admin ? "System owner" : "Customer"}</small>
            </span>
          </div>
          <button type="button" className="btn btn-ghost btn-block" onClick={handleLogout}>
            <Icon name="logout" size={17} />
            Sign out
          </button>
        </div>
      </aside>

      {sidebarOpen && (
        <button
          type="button"
          className="sidebar-scrim"
          aria-label="Close navigation"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <div className="app-main">
        <header className="topbar">
          <button
            type="button"
            className="icon-btn topbar-menu"
            onClick={() => setSidebarOpen((open) => !open)}
            aria-label="Toggle navigation"
          >
            <Icon name="menu" size={20} />
          </button>
          <div className="topbar-title">{current?.label ?? "FreshGuard"}</div>
          <div className="topbar-actions">
            <ProductStatus />
            <span className={cx("badge", user?.is_admin ? "badge-admin" : "badge-customer")}>
              {user?.is_admin ? "System owner" : "Customer"}
            </span>
          </div>
        </header>

        <main className="page">
          <Outlet />
        </main>
      </div>

      <ChatWidget />
    </div>
  );
}
