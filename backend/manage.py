#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""

import atexit
import glob
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.request

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AI_SERVICE_DIR = PROJECT_ROOT / "ai_service"
AI_HEALTH_URL = "http://127.0.0.1:8001/health"

_ai_process: subprocess.Popen[bytes] | None = None
_stop_event = threading.Event()
_supervisor_thread: threading.Thread | None = None


def _base_python() -> str:
    """Return a non-virtualenv Python so pipenv can be launched reliably."""
    configured = os.getenv("FRESHGUARD_BASE_PYTHON")
    if configured and Path(configured).exists():
        return configured
    installed = Path(os.getenv("LOCALAPPDATA", "")) / "Programs/Python/Python312/python.exe"
    if installed.exists():
        return str(installed)
    return sys.executable


def _ai_responding() -> bool:
    """True only when a FreshGuard health response comes back from port 8001.

    Checking the JSON body stops an unrelated HTTP 200 on that port from being
    mistaken for a healthy AI service.
    """
    try:
        with urllib.request.urlopen(AI_HEALTH_URL, timeout=2) as response:
            if response.status != 200:
                return False
            body = response.read(4096).decode("utf-8", "ignore")
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                return False
            return (
                isinstance(payload, dict)
                and "status" in payload
                and "model_loaded" in payload
            )
    except Exception:
        return False


def _find_ai_python() -> str | None:
    """Locate the Python interpreter of the ai_service Pipenv environment."""
    override = os.getenv("FRESHGUARD_AI_PYTHON")
    if override and Path(override).exists():
        return override

    try:
        result = subprocess.run(
            [_base_python(), "-m", "pipenv", "--venv"],
            cwd=str(AI_SERVICE_DIR),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        venv = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
        if result.returncode == 0 and venv:
            for relative in ("Scripts/python.exe", "bin/python"):
                candidate = Path(venv) / relative
                if candidate.exists():
                    return str(candidate)
    except (OSError, subprocess.SubprocessError):
        pass

    pattern = os.path.expanduser("~/.virtualenvs/ai_service-*/Scripts/python.exe")
    candidates = sorted(glob.glob(pattern))
    return candidates[-1] if candidates else None


def _launch_ai() -> subprocess.Popen[bytes] | None:
    """Spawn one AI child with the CPU-safe TensorFlow environment."""
    python = _find_ai_python()
    if not python:
        return None
    environment = os.environ.copy()
    environment.update(
        {
            "TF_ENABLE_ONEDNN_OPTS": "0",
            "TF_NUM_INTRAOP_THREADS": "1",
            "TF_NUM_INTEROP_THREADS": "1",
            "OMP_NUM_THREADS": "1",
            "TF_CPP_MIN_LOG_LEVEL": "2",
        }
    )
    try:
        return subprocess.Popen(
            [python, "api.py"],
            cwd=str(AI_SERVICE_DIR),
            env=environment,
        )
    except OSError as exc:
        print(f"[FreshGuard][AI] Could not spawn the service: {exc}", flush=True)
        return None


def _terminate(process: subprocess.Popen[bytes]) -> None:
    """Stop a child process, escalating to kill if it ignores terminate()."""
    if process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=5)
    except Exception:
        try:
            process.kill()
            process.wait(timeout=2)
        except Exception:
            pass


def _supervise_ai() -> None:
    """Keep exactly one AI service online for as long as the backend runs."""
    global _ai_process
    backoff = 3
    while not _stop_event.is_set():
        # A manually started service (start-ai.cmd) already owns port 8001.
        # Never spawn a duplicate; watch it and take over if it disappears.
        if _ai_responding():
            _stop_event.wait(10)
            continue

        process = _launch_ai()
        if process is None:
            print(
                "[FreshGuard][AI] virtualenv not found; retrying in 60s "
                "(run setup.cmd once if this keeps happening)",
                flush=True,
            )
            _stop_event.wait(60)
            continue

        _ai_process = process
        print(f"[FreshGuard][AI] STARTING pid={process.pid}", flush=True)

        deadline = time.monotonic() + 120
        while (
            process.poll() is None
            and not _stop_event.is_set()
            and time.monotonic() < deadline
            and not _ai_responding()
        ):
            _stop_event.wait(1)

        if _stop_event.is_set():
            break

        if process.poll() is None and _ai_responding():
            print("[FreshGuard][AI] READY http://127.0.0.1:8001/health", flush=True)
            backoff = 3
        elif process.poll() is None:
            print(
                "[FreshGuard][AI] process is up but health is slow; continuing to monitor.",
                flush=True,
            )

        # Steady state: restart when our child exits, or if it stops answering
        # health for a full minute. The generous threshold avoids a restart
        # during the first prediction, which can keep TensorFlow busy for a
        # while on this CPU-only host.
        health_failures = 0
        while process.poll() is None and not _stop_event.is_set():
            _stop_event.wait(10)
            if process.poll() is not None:
                break
            if _ai_responding():
                health_failures = 0
            else:
                health_failures += 1
                if health_failures >= 6:
                    print(
                        "[FreshGuard][AI] no health response for 60s; restarting.",
                        flush=True,
                    )
                    break

        _terminate(process)
        return_code = process.returncode
        _ai_process = None

        if _stop_event.is_set():
            break
        print(
            f"[FreshGuard][AI] EXITED code={return_code}; RESTARTING in {backoff}s",
            flush=True,
        )
        _stop_event.wait(backoff)
        backoff = min(backoff * 2, 60)

    print("[FreshGuard][AI] Supervisor stopped.", flush=True)


def _stop_ai() -> None:
    """Signal the supervisor to stop and terminate the AI child it owns."""
    global _supervisor_thread
    _stop_event.set()
    process = _ai_process
    if process is not None:
        _terminate(process)
    if _supervisor_thread is not None and _supervisor_thread.is_alive():
        _supervisor_thread.join(timeout=3)
    _supervisor_thread = None


def _maybe_start_ai_service() -> None:
    """Supervise the FastAPI service alongside ``manage.py runserver``.

    One backend start therefore brings up — and keeps up — both APIs. The
    supervisor is skipped for every other management command, when Django's
    autoreloader child starts, and when the operator explicitly sets
    FRESHGUARD_AI_AUTOSTART=0.
    """
    global _supervisor_thread

    if not any(argument.startswith("runserver") for argument in sys.argv[1:]):
        return
    if os.getenv("RUN_MAIN") == "true":
        return
    if os.getenv("FRESHGUARD_AI_AUTOSTART", "1").lower() in {"0", "false", "no"}:
        print("[FreshGuard][AI] Auto-start disabled (FRESHGUARD_AI_AUTOSTART).", flush=True)
        return
    if not AI_SERVICE_DIR.exists():
        return

    atexit.register(_stop_ai)
    _supervisor_thread = threading.Thread(target=_supervise_ai, daemon=True)
    _supervisor_thread.start()
    print(
        "[FreshGuard] AI supervisor started; it restarts the service if it exits.",
        flush=True,
    )


def main() -> None:
    """Run administrative tasks."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it is installed and available "
            "on your PYTHONPATH environment variable? Did you forget to activate "
            "a virtual environment?"
        ) from exc
    _maybe_start_ai_service()
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
