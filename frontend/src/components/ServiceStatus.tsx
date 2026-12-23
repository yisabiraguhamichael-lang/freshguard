import { useEffect, useRef, useState } from "react";

import { api } from "../api/client";
import { Icon } from "./Icon";
import { cx } from "./ui";

type Status = "checking" | "starting" | "online" | "degraded" | "offline";

// The AI child is supervised by the backend and can take a while to bind its
// port on a cold start. Show "starting" (and poll quickly) during this window
// instead of alarming the user with "offline".
const STARTUP_GRACE_MS = 180_000;

/** Small live indicator for the FastAPI inference service. */
export function ServiceStatus() {
  const [status, setStatus] = useState<Status>("checking");
  const startedAt = useRef(Date.now());

  useEffect(() => {
    let active = true;
    let failures = 0;
    let timer: number;

    async function check() {
      let next: Status;
      try {
        const health = await api.ai.health();
        failures = 0;
        next =
          health.status === "ok"
            ? "online"
            : health.status === "degraded"
              ? "degraded"
              : "offline";
      } catch {
        failures += 1;
        next = Date.now() - startedAt.current < STARTUP_GRACE_MS ? "starting" : "offline";
      }
      if (!active) return;
      setStatus(next);

      const delay =
        next === "starting"
          ? 5_000
          : next === "online"
            ? 60_000
            : Math.min(60_000 * 2 ** Math.max(0, failures - 1), 480_000);
      timer = window.setTimeout(() => void check(), delay);
    }

    void check();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, []);

  const label =
    status === "online"
      ? "AI service online"
      : status === "starting"
        ? "AI service starting..."
        : status === "degraded"
          ? "AI service needs setup"
          : status === "offline"
            ? "AI service offline"
            : "Checking AI service";

  return (
    <div className={cx("service-status", `is-${status}`)} title={label}>
      <Icon name={status === "offline" ? "wifiOff" : "wifi"} size={15} />
      <span>{label}</span>
    </div>
  );
}
