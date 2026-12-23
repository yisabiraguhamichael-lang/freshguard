#!/usr/bin/env python3
"""
FreshGuard end-to-end acceptance checks.

This script is deliberately dependency-free: it uses only the Python standard
library, so it runs with the same `python` on PATH that the CMD launchers use.
It verifies the three services exactly as a user experiences them:

  * Django discovery endpoint, admin login, profile, devices, inventory,
    telemetry, analytics and chat history (read-only by default).
  * Optional write checks: create and delete a food item, and ask the assistant
    one deterministic question.
  * FastAPI health, benchmark report, chart/table URLs and a real CSV download.
  * Optional image prediction using a generated PNG (cold start is slow).
  * The frontend shell is served and looks like FreshGuard.

Exit code is 0 when every required check passes, 1 otherwise.

Examples
--------
    verify-all.cmd
    verify-all.cmd --write
    verify-all.cmd --predict
    verify-all.cmd --json

The script never prints passwords or tokens.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass
from datetime import date, timedelta

PASS = "PASS"
FAIL = "FAIL"
SKIP = "SKIP"


class CheckFailure(AssertionError):
    """Raised when an expectation is not met."""


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailure(message)


@dataclass
class HttpResult:
    status: int
    body: bytes
    content_type: str
    payload: object | None


@dataclass
class CheckResult:
    name: str
    status: str
    detail: str
    seconds: float


def http_request(
    method: str,
    url: str,
    *,
    payload: object | None = None,
    token: str | None = None,
    body: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 20.0,
) -> HttpResult:
    """Perform one HTTP request and normalise the response."""
    headers = {"Accept": "application/json, text/html;q=0.9, */*;q=0.8"}
    data = body
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
            response_type = response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as error:
        raw = error.read()
        status = error.code
        response_type = error.headers.get("Content-Type", "")

    parsed: object | None = None
    if raw and ("json" in response_type.lower() or raw[:1] in (b"{", b"[")):
        try:
            parsed = json.loads(raw.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            parsed = None

    return HttpResult(status=status, body=raw, content_type=response_type, payload=parsed)


def describe(result: HttpResult) -> str:
    """Short, human-readable description of a failed response."""
    if isinstance(result.payload, dict):
        detail = result.payload.get("detail")
        if isinstance(detail, str) and detail:
            return detail
        return json.dumps(result.payload)[:180]
    if result.body:
        return result.body.decode("utf-8", "replace")[:180]
    return f"HTTP {result.status}, empty body"


def build_png(size: int = 32) -> bytes:
    """Create a small, valid RGB PNG without Pillow."""
    rows = bytearray()
    for y in range(size):
        rows.append(0)  # no per-row filter
        for x in range(size):
            rows.extend(((x * 8) % 256, (y * 8) % 256, 128))

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )


def post_image(url: str, contents: bytes, timeout: float) -> HttpResult:
    boundary = "----FreshGuardAcceptanceProbe"
    body = (
        f"--{boundary}\r\n".encode("ascii")
        + b'Content-Disposition: form-data; name="file"; filename="acceptance-probe.png"\r\n'
        + b"Content-Type: image/png\r\n\r\n"
        + contents
        + b"\r\n"
        + f"--{boundary}--\r\n".encode("ascii")
    )
    return http_request(
        "POST",
        url,
        body=body,
        content_type=f"multipart/form-data; boundary={boundary}",
        timeout=timeout,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run FreshGuard end-to-end acceptance checks.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--api",
        default=os.getenv("FRESHGUARD_API", "http://127.0.0.1:8000"),
        help="Django API base URL",
    )
    parser.add_argument(
        "--ai",
        default=os.getenv("FRESHGUARD_AI", "http://127.0.0.1:8001"),
        help="FastAPI inference base URL",
    )
    parser.add_argument(
        "--frontend",
        default=os.getenv("FRESHGUARD_FRONTEND", "http://127.0.0.1:5173"),
        help="Frontend base URL",
    )
    parser.add_argument("--user", default="admin", help="Sign-in username")
    parser.add_argument("--password", default="Admin12345!", help="Sign-in password")
    parser.add_argument(
        "--write",
        action="store_true",
        help="Also create/delete a food item and persist one assistant question",
    )
    parser.add_argument(
        "--predict",
        action="store_true",
        help="Also call /predict with a generated 32x32 PNG (TensorFlow cold start)",
    )
    parser.add_argument("--timeout", type=float, default=20.0, help="Per-request timeout in seconds")
    parser.add_argument(
        "--predict-timeout",
        type=float,
        default=240.0,
        help="Timeout for the optional prediction request",
    )
    parser.add_argument("--json", action="store_true", help="Print a JSON summary instead of a table")
    args = parser.parse_args(argv)

    api = args.api.rstrip("/")
    ai = args.ai.rstrip("/")
    frontend = args.frontend.rstrip("/")

    results: list[CheckResult] = []
    state: dict[str, object] = {"token": None, "devices": [], "user": None}

    def check(name: str, action) -> None:
        started = time.perf_counter()
        try:
            detail = action()
            results.append(CheckResult(name, PASS, str(detail or "ok"), time.perf_counter() - started))
        except CheckFailure as error:
            results.append(CheckResult(name, FAIL, str(error), time.perf_counter() - started))
        except Exception as error:  # noqa: BLE001 - the report must survive any failure.
            results.append(
                CheckResult(name, FAIL, f"{type(error).__name__}: {error}", time.perf_counter() - started)
            )

    def skip(name: str, reason: str) -> None:
        results.append(CheckResult(name, SKIP, reason, 0.0))

    # -- Django ------------------------------------------------------------
    def backend_discovery() -> str:
        response = http_request("GET", f"{api}/", timeout=args.timeout)
        expect(response.status == 200, f"GET / returned {response.status}: {describe(response)}")
        payload = response.payload
        expect(isinstance(payload, dict), "root response is not JSON")
        service = str(payload.get("service", ""))
        expect("Food Storage" in service, f"unexpected service name: {service!r}")
        return f"{service} v{payload.get('version', '?')}"

    check("Backend discovery", backend_discovery)

    def login() -> str:
        response = http_request(
            "POST",
            f"{api}/api/auth/login/",
            payload={"username": args.user, "password": args.password},
            timeout=args.timeout,
        )
        expect(
            response.status in (200, 201),
            f"login returned {response.status}: {describe(response)}",
        )
        payload = response.payload
        expect(isinstance(payload, dict), "login response is not JSON")
        token = payload.get("access")
        expect(isinstance(token, str) and token, "login response has no access token")
        user = payload.get("user")
        expect(isinstance(user, dict), "login response has no user object")
        state["token"] = token
        state["user"] = user
        return f"{user.get('username')} ({user.get('role')})"

    check("Admin login", login)

    token = state["token"]

    def profile() -> str:
        response = http_request("GET", f"{api}/api/auth/me/", token=str(token), timeout=args.timeout)
        expect(response.status == 200, f"GET /me/ returned {response.status}: {describe(response)}")
        payload = response.payload
        expect(isinstance(payload, dict), "profile is not JSON")
        expect(payload.get("username") == args.user, "profile username does not match")
        return f"{payload.get('display_name')} / {payload.get('role')}"

    check("Authenticated profile", profile)

    def devices() -> str:
        response = http_request("GET", f"{api}/api/devices/", token=str(token), timeout=args.timeout)
        expect(response.status == 200, f"GET /devices/ returned {response.status}: {describe(response)}")
        payload = response.payload
        expect(isinstance(payload, list), "device list is not JSON")
        state["devices"] = payload
        online = sum(1 for item in payload if isinstance(item, dict) and item.get("is_online"))
        return f"{len(payload)} device(s), {online} online"

    check("Device fleet", devices)

    def inventory() -> str:
        response = http_request("GET", f"{api}/api/food/", token=str(token), timeout=args.timeout)
        expect(response.status == 200, f"GET /food/ returned {response.status}: {describe(response)}")
        payload = response.payload
        expect(isinstance(payload, list), "food list is not JSON")
        return f"{len(payload)} item(s)"

    check("Food inventory", inventory)

    def telemetry() -> str:
        response = http_request(
            "GET", f"{api}/api/sensors/latest/", token=str(token), timeout=args.timeout
        )
        expect(
            response.status == 200,
            f"GET /sensors/latest/ returned {response.status}: {describe(response)}",
        )
        payload = response.payload
        if payload is None:
            return "no readings yet"
        expect(isinstance(payload, dict), "latest reading is not JSON")
        return (
            f"{payload.get('device_name')}: {payload.get('temperature')} C, "
            f"{payload.get('humidity')}% humidity"
        )

    check("Latest telemetry", telemetry)

    def analytics() -> str:
        response = http_request(
            "GET", f"{api}/api/analytics/summary/", token=str(token), timeout=args.timeout
        )
        expect(
            response.status == 200,
            f"GET /analytics/summary/ returned {response.status}: {describe(response)}",
        )
        payload = response.payload
        expect(isinstance(payload, dict), "analytics summary is not JSON")
        expect("total_food_items" in payload, "analytics summary is missing total_food_items")
        return (
            f"{payload.get('total_devices')} device(s), "
            f"{payload.get('total_food_items')} item(s), "
            f"{payload.get('expiring_soon_items')} expiring soon"
        )

    check("Analytics summary", analytics)

    def chat_history() -> str:
        response = http_request("GET", f"{api}/api/chat/", token=str(token), timeout=args.timeout)
        expect(response.status == 200, f"GET /chat/ returned {response.status}: {describe(response)}")
        payload = response.payload
        expect(isinstance(payload, list), "chat history is not JSON")
        return f"{len(payload)} message(s)"

    check("Chat history", chat_history)

    # -- FastAPI -----------------------------------------------------------
    def ai_health() -> str:
        response = http_request("GET", f"{ai}/health", timeout=args.timeout)
        expect(response.status == 200, f"GET /health returned {response.status}: {describe(response)}")
        payload = response.payload
        expect(isinstance(payload, dict), "health response is not JSON")
        expect(payload.get("status") == "ok", f"AI status is {payload.get('status')!r}")
        expect(payload.get("model_artifact_present") is True, "champion model artifact is missing")
        return f"champion {payload.get('champion_model')}"

    check("AI health", ai_health)

    def ai_classes() -> str:
        response = http_request("GET", f"{ai}/classes", timeout=args.timeout)
        expect(response.status == 200, f"GET /classes returned {response.status}: {describe(response)}")
        payload = response.payload
        expect(isinstance(payload, dict), "classes response is not JSON")
        names = payload.get("classes")
        expect(isinstance(names, list) and names, "classes response has no labels")
        threshold = payload.get("confidence_threshold")
        expect(isinstance(threshold, (int, float)) and 0 < threshold < 1, "missing confidence threshold")
        return f"{len(names)} classes, threshold {threshold}"

    check("AI classes", ai_classes)

    def ai_artifacts() -> str:
        response = http_request("GET", f"{ai}/metrics", timeout=args.timeout)
        expect(response.status == 200, f"GET /metrics returned {response.status}: {describe(response)}")
        payload = response.payload
        expect(isinstance(payload, dict), "metrics response is not JSON")
        charts = payload.get("charts")
        tables = payload.get("tables")
        expect(isinstance(charts, dict) and charts, "metrics lists no charts")
        expect(isinstance(tables, dict) and tables, "metrics lists no CSV tables")
        name = next(iter(tables))
        url = tables[name]
        expect(isinstance(url, str) and url.startswith("http"), "table URL is not absolute")
        download = http_request("GET", url, timeout=args.timeout)
        expect(download.status == 200, f"CSV download returned {download.status}")
        expect(
            "csv" in download.content_type.lower(),
            f"CSV download content-type is {download.content_type!r}",
        )
        expect(len(download.body) > 20, "CSV download is empty")
        return f"{len(charts)} chart(s), {len(tables)} CSV table(s), {name} {len(download.body)} B"

    check("AI benchmark artifacts", ai_artifacts)

    # -- Frontend ----------------------------------------------------------
    def frontend_shell() -> str:
        response = http_request("GET", f"{frontend}/", timeout=args.timeout)
        expect(response.status == 200, f"GET / returned {response.status}")
        expect(b"FreshGuard" in response.body, "frontend HTML does not mention FreshGuard")
        expect(b'id="root"' in response.body, 'frontend HTML has no #root container')
        return f"{len(response.body)} B shell"

    check("Frontend shell", frontend_shell)

    # -- Optional writes ---------------------------------------------------
    if args.write:
        probe: dict[str, object] = {}

        def inventory_write() -> str:
            devices_list = state["devices"]
            expect(isinstance(devices_list, list) and devices_list, "no device available for the probe")
            device = devices_list[0]
            expect(isinstance(device, dict) and "id" in device, "device has no id")
            expiry = (date.today() + timedelta(days=14)).isoformat()
            created = http_request(
                "POST",
                f"{api}/api/food/",
                token=str(token),
                payload={
                    "device": device["id"],
                    "name": "Acceptance probe (safe to delete)",
                    "category": "Test",
                    "quantity": 1,
                    "expiry_date": expiry,
                    "storage_location": "Fridge",
                },
                timeout=args.timeout,
            )
            expect(
                created.status == 201,
                f"food create returned {created.status}: {describe(created)}",
            )
            record = created.payload
            expect(isinstance(record, dict) and record.get("id"), "created food has no id")
            expect(record.get("name") == "Acceptance probe (safe to delete)", "created name mismatch")
            probe["id"] = record["id"]
            removed = http_request(
                "DELETE", f"{api}/api/food/{record['id']}/", token=str(token), timeout=args.timeout
            )
            expect(
                removed.status == 204,
                f"food delete returned {removed.status}: {describe(removed)}",
            )
            return f"created and deleted food #{record['id']}"

        check("Inventory write/delete", inventory_write)

        def assistant_write() -> str:
            response = http_request(
                "POST",
                f"{api}/api/chat/",
                token=str(token),
                payload={"message": "What temperature should my fridge be?", "language": "en"},
                timeout=max(args.timeout, 60.0),
            )
            expect(
                response.status == 201,
                f"chat create returned {response.status}: {describe(response)}",
            )
            payload = response.payload
            expect(isinstance(payload, dict), "chat response is not JSON")
            answer = str(payload.get("bot_response", ""))
            expect(len(answer) > 40, "assistant answer is too short")
            expect(
                "1-4" in answer and "celsius" in answer.lower(),
                f"unexpected assistant answer: {answer[:120]!r}",
            )
            return f"answered with {len(answer)} characters"

        check("Assistant answer", assistant_write)
    else:
        skip("Inventory write/delete", "use --write to create and delete a probe item")
        skip("Assistant answer", "use --write to persist one assistant question")

    # -- Optional prediction ----------------------------------------------
    if args.predict:
        def prediction() -> str:
            started = time.perf_counter()
            response = post_image(
                f"{ai}/predict", build_png(), timeout=args.predict_timeout
            )
            elapsed = time.perf_counter() - started
            expect(
                response.status == 200,
                f"/predict returned {response.status}: {describe(response)}",
            )
            payload = response.payload
            expect(isinstance(payload, dict), "prediction response is not JSON")
            predictions = payload.get("top_predictions")
            expect(isinstance(predictions, list) and predictions, "prediction has no top_predictions")
            top = predictions[0]
            expect(isinstance(top, dict), "top prediction is not an object")
            expect(isinstance(payload.get("food"), str) and payload["food"], "no food name returned")
            expect(
                payload.get("decision") in {"known", "best_match", "unknown"},
                f"unexpected decision {payload.get('decision')!r}",
            )
            return (
                f"{payload['food']} {float(top.get('confidence', 0)) * 100:.1f}% "
                f"({payload['decision']}) via {payload.get('champion_model')} in {elapsed:.2f}s"
            )

        check("Image prediction", prediction)
    else:
        skip("Image prediction", "use --predict (TensorFlow cold start may take 30 s)")

    failures = [result for result in results if result.status == FAIL]
    passed = sum(1 for result in results if result.status == PASS)
    skipped = sum(1 for result in results if result.status == SKIP)
    elapsed = sum(result.seconds for result in results)

    if args.json:
        print(
            json.dumps(
                {
                    "services": {"api": api, "ai": ai, "frontend": frontend},
                    "host": platform.node(),
                    "python": platform.python_version(),
                    "passed": passed,
                    "failed": len(failures),
                    "skipped": skipped,
                    "seconds": round(elapsed, 2),
                    "results": [result.__dict__ for result in results],
                },
                indent=2,
            )
        )
        return 1 if failures else 0

    print("FreshGuard end-to-end acceptance")
    print(f"  API       {api}")
    print(f"  AI        {ai}")
    print(f"  Frontend  {frontend}")
    print(f"  Host      {platform.node()} / Python {platform.python_version()}")
    print("")
    width = max(len(result.name) for result in results) + 2
    for result in results:
        detail = f" - {result.detail}" if result.detail else ""
        print(f"[{result.status}] {result.name.ljust(width)}{detail} ({result.seconds:.2f}s)")
    print("")
    print(f"Summary: {passed} passed, {len(failures)} failed, {skipped} skipped in {elapsed:.2f}s")
    if failures:
        print("")
        print("Failed checks:")
        for result in failures:
            print(f"  - {result.name}: {result.detail}")
        print("")
        print("Start the stack with start-all.cmd, then rerun verify-all.cmd.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
