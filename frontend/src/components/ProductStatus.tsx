import { useState } from "react";

import { Icon } from "./Icon";
import { Modal } from "./ui";

const AVAILABLE = [
  {
    title: "Role-based access",
    detail: "JWT sign-in for system owners and customers, with owner-isolated data.",
  },
  {
    title: "Inventory and expiry",
    detail: "Add, filter and track food across every fridge, freezer and pantry.",
  },
  {
    title: "Device fleet",
    detail: "Register fridges, rotate hardware keys and see connectivity at a glance.",
  },
  {
    title: "Live telemetry",
    detail: "Temperature, humidity and air quality with configurable safety thresholds.",
  },
  {
    title: "Food assistant",
    detail: "Live inventory and storage answers in English.",
  },
  {
    title: "AI insights",
    detail: "Champion vision model, benchmark tables, 300-DPI charts and numeric CSV exports.",
  },
  {
    title: "Calibrated image prediction",
    detail: "Uploads always show the top five classes. Results are labelled known, best match or not recognised using thresholds measured on this dataset.",
  },
  {
    title: "One-command AI startup",
    detail: "Starting the backend also starts the AI service; start-all.cmd opens the backend and frontend together.",
  },
  {
    title: "Fleet analytics",
    detail: "Freshness mix, category distribution and a five-item expiry watchlist.",
  },
  {
    title: "Windows CMD launchers",
    detail: "Setup and per-service scripts, verified from a plain Command Prompt.",
  },
  {
    title: "End-to-end acceptance",
    detail: "verify-all.cmd checks discovery, auth, inventory, telemetry, analytics, chat, AI artifacts and the frontend shell.",
  },
  {
    title: "Backup and restore",
    detail: "Timestamped ZIP archives with SHA-256 manifests and staged or in-place restore.",
  },
  {
    title: "Offline fallback",
    detail: "If the optional language-model endpoint is unavailable, the assistant keeps answering from the built-in guide.",
  },
];

const COMING_SOON = [
  {
    title: "Docker Compose stack",
    detail: "Config authored and reviewed; runtime validation pending because Docker is not installed on this host.",
  },
  {
    title: "HTTPS reverse proxy",
    detail: "Ready-to-use Nginx and Caddy examples; TLS certificates still need provisioning.",
  },
  {
    title: "Full-length AI benchmark",
    detail: "All usable images, 10–15 epochs and multi-seed mean ± standard deviation.",
  },
  {
    title: "Physical ESP32 validation",
    detail: "Bench-tested hardware with offline buffering, a watchdog and TLS.",
  },
  {
    title: "Automated end-to-end tests",
    detail: "Component and Playwright tests are still open; the acceptance script covers the API flow.",
  },
  {
    title: "List pagination",
    detail: "Server-side paging for accounts and fleets that outgrow a single response.",
  },
  {
    title: "Rate limiting",
    detail: "DRF and proxy limits on login, registration and image prediction.",
  },
  {
    title: "Cookie-based sessions",
    detail: "httpOnly cookies with CSRF protection instead of tokens in localStorage.",
  },
  {
    title: "Sensor-linked assistant answers",
    detail: "Assistant replies that also interpret live temperature and humidity readings.",
  },
  {
    title: "Fleet operations",
    detail: "Over-the-air updates and provisioning records. Backup and restore is now available.",
  },
];

export function ProductStatus() {
  const [open, setOpen] = useState(false);

  return (
    <>
      <button
        type="button"
        className="status-pill"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        title="See what is available now and what is coming soon"
      >
        <span className="status-pill-dot" aria-hidden="true" />
        <span className="status-pill-label">Status</span>
      </button>

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="Product status"
        description="A transparent view of what this build does today and what is planned next."
        size="lg"
        footer={
          <button type="button" className="btn btn-primary" onClick={() => setOpen(false)}>
            <Icon name="check" size={16} />
            Close
          </button>
        }
      >
        <div className="status-summary">
          <div className="status-summary-card is-live">
            <strong>{AVAILABLE.length}</strong>
            <span>working now</span>
          </div>
          <div className="status-summary-card is-soon">
            <strong>{COMING_SOON.length}</strong>
            <span>coming soon</span>
          </div>
          <p className="status-summary-note">
            The project separates verified behaviour from planned work. Nothing on the right is
            presented as complete.
          </p>
        </div>

        <section className="status-block" aria-labelledby="status-available">
          <header>
            <span className="status-block-icon is-live">
              <Icon name="check" size={15} />
            </span>
            <div>
              <h3 id="status-available">Available now</h3>
              <p>Implemented, tested and usable from the dashboard today.</p>
            </div>
          </header>
          <ul className="status-list">
            {AVAILABLE.map((item) => (
              <li key={item.title}>
                <Icon name="check" size={14} />
                <div>
                  <strong>{item.title}</strong>
                  <span>{item.detail}</span>
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section className="status-block" aria-labelledby="status-soon">
          <header>
            <span className="status-block-icon is-soon">
              <Icon name="clock" size={15} />
            </span>
            <div>
              <h3 id="status-soon">Coming soon</h3>
              <p>Designed but not shipped. No dates are promised in this build.</p>
            </div>
          </header>
          <ul className="status-list is-soon">
            {COMING_SOON.map((item) => (
              <li key={item.title}>
                <Icon name="clock" size={14} />
                <div>
                  <strong>{item.title}</strong>
                  <span>{item.detail}</span>
                </div>
              </li>
            ))}
          </ul>
        </section>

        <p className="status-footnote">
          <Icon name="info" size={14} />
          Confidence comes from the dataset-trained benchmark model. Open <strong>AI insights</strong>{" "}
          for the full report, training details and artifacts.
        </p>
      </Modal>
    </>
  );
}
