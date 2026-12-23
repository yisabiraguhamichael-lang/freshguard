# FreshGuard — Smart Food Storage System

FreshGuard is a complete, multi-role smart-fridge platform. It combines an ESP32-ready
telemetry API, a food-inventory and expiry tracker, an English-only food-storage assistant,
an administrator console, and a real TensorFlow image-classification benchmark exposed
through a React dashboard.

The project is built to run well on modest hardware. The reference machine is a
**2-vCPU / 8 GB RAM, CPU-only Windows PC**, so every layer has an intentional low-resource
path: a local PostgreSQL service instead of a remote database server, a single TensorFlow worker,
a full-dataset benchmark, and a frontend with no chart or UI framework dependencies.

> Current state: **Phases 1–4 complete.** Backend, AI service, React frontend, Windows
> CMD deployment, end-to-end acceptance, backup/restore tooling and deployment templates
> are implemented and verified locally. Docker/Nginx/Caddy/systemd templates are provided
> but were not executed on this Windows host because Docker and Linux are unavailable.

---

## Table of contents

1. [What works today](#what-works-today)
2. [Architecture](#architecture)
3. [Repository layout](#repository-layout)
4. [Quick start](#quick-start)
5. [Demo accounts](#demo-accounts)
6. [AI benchmark results](#ai-benchmark-results)
7. [API at a glance](#api-at-a-glance)
8. [Hardware adaptation](#hardware-adaptation)
9. [Configuration reference](#configuration-reference)
10. [Tests](#tests)
11. [Docker](#docker)
12. [Troubleshooting](#troubleshooting)
13. [Security notes](#security-notes)
14. [Documentation](#documentation)

---

## What works today

| Area | Status | Notes |
|---|---|---|
| JWT authentication | ✅ | Login with username **or** email; access-token refresh; role in token |
| Roles and isolation | ✅ | `ADMIN` sees the whole fleet; `CUSTOMER` only ever sees owned data |
| Device registry | ✅ | CRUD, hardware API keys, key rotation, online/offline state |
| Food inventory | ✅ | CRUD, categories, quantities, fridge/freezer/pantry, computed freshness, uploaded photo, suggested storage location and expiry |
| Sensor telemetry | ✅ | JWT writes from the dashboard and `X-Device-API-Key` writes from ESP32 |
| English-only assistant | ✅ | English; live inventory answers, curated guides and Wikipedia context |
| Floating assistant | ✅ | Launcher on every authenticated page, shared history, copy, retry, keyboard and mobile support |
| In-app status panel | ✅ | Topbar **Status** pill listing what works now and what is coming soon |
| Analytics | ✅ | Fleet KPIs, freshness mix, category/storage breakdown, expiry watchlist |
| AI benchmark | ✅ | Five models compared, champion selected, JSON/Markdown/PNG/CSV artefacts |
| Continued training | ✅ | `continue_training.cmd` merges new images into the same 36 classes, fine-tunes the champion with replay, and promotes only if no class is forgotten |
| Image prediction | ✅ | FastAPI `/predict`, every trained class ranked by confidence plus compact top five, calibrated known / best-match / unknown result, upload validation |
| Image → inventory | ✅ | Upload a photo, see the suggested storage location and expiry, save it as an inventory item with the photo attached |
| Numeric exports | ✅ | `model_comparison.csv`, `per_class_metrics.csv`, `confusion_matrix.csv` |
| React dashboard | ✅ | Login, dashboard, devices, inventory, sensors, chat, analytics, AI insights, admin |
| Windows CMD launchers | ✅ | `setup.cmd`, `start-all.cmd` and per-service scripts; starting the backend also starts the AI service |
| End-to-end acceptance | ✅ | `verify-all.cmd` — 12 required checks plus optional `--write` and `--predict` |
| Backup and restore | ✅ | Timestamped ZIPs with SHA-256 manifest; staged and in-place restore |
| Reverse-proxy templates | ✅ | Nginx, Caddy and systemd units under `deploy/` (configs, not executed here) |
| Docker Compose stack | 🟡 | `docker-compose.yml` authored; Docker is not installed on this host |
| Backend tests | ✅ | 55 passing (including live inventory chat, storage guide and image upload) |
| AI service tests | ✅ | 7 passing |
| Frontend checks | ✅ | `tsc --noEmit` and production `vite build` pass |
| Physical ESP32 firmware | 🟡 | Reference firmware and provisioning contract documented in `docs/HARDWARE.md` |

### Coming soon

The project deliberately separates what is verified from what is planned. Nothing below is claimed as complete:

| Item | Current state | Target |
|---|---|---|
| Docker Compose one-command stack | `docker-compose.yml` and two Dockerfiles authored; runtime not executed here | Compose stack with PostgreSQL, backend, AI and static frontend |
| HTTPS reverse-proxy deployment | Ready-to-use Nginx and Caddy examples; TLS not provisioned here | Production TLS, HSTS and hardening |
| Full-length AI benchmark | Completed: 2,914 deduplicated images, 128 px MobileNetV2, seed 42 | Multi-seed mean ± standard deviation |
| Physical ESP32 validation | Complete reference firmware and provisioning contract | Bench-tested unit with offline buffering, watchdog and TLS |
| Frontend automated tests | `tsc --noEmit`, production build and a manual smoke path | Component tests plus a Playwright end-to-end flow |
| List pagination | Plain arrays with client-side filtering | DRF pagination and UI paging |
| Rate limiting | None at the application layer | DRF/proxy rate limits on login, registration and expensive endpoints |
| Cookie-based sessions | JWT in `localStorage` | httpOnly cookies with CSRF protection |
| Sensor-linked assistant answers | Inventory and storage questions are live; sensor readings are still separate | Answers that also interpret live sensor readings |
| Fleet operations | Manual key rotation and re-flash; backup/restore runbook now available | OTA updates and provisioning records |

---

## Architecture

```
┌──────────────────────────┐        JSON / JWT        ┌────────────────────────────┐
│ React 18 + TypeScript    │ ───────────────────────▶ │ Django 5 + DRF             │
│ Vite dev server :5173    │                          │ Gunicorn in production     │
│ FreshGuard dashboard     │                          │ 127.0.0.1:8000             │
└────────────┬─────────────┘                          │ PostgreSQL :5433 (local)   │
             │                                        └──────────────┬─────────────┘
             │ public REST (health, metrics, predict)                │ ORM
             ▼                                                       ▼
┌──────────────────────────┐                          ┌────────────────────────────┐
│ FastAPI + TensorFlow     │                          │ ESP32 smart fridges        │
│ 127.0.0.1:8001           │                          │ X-Device-API-Key           │
│ champion + reports       │                          │ POST /api/sensors/         │
└──────────────────────────┘                          └────────────────────────────┘
```

**Request flows**

- The dashboard authenticates against Django, stores the JWT pair in `localStorage`,
  and automatically refreshes an expired access token once per failed request.
- Device telemetry is authenticated by a per-device key. The backend pins the write to
  the device that owns the key, so a compromised key cannot write into another fridge.
- The AI service is deliberately decoupled. If it is offline, the dashboard still works;
  only prediction and benchmark panels show a service-unavailable state.
- The chatbot answers from curated topic guides (temperature, leftovers, power cuts,
  defrosting, vegetables, cleaning, spoilage) and only queries Wikipedia when the
  question names a recognised food. If Wikipedia or translation is unavailable, the
  guide still answers, so the assistant never returns a raw error.

---

## Repository layout

```
full project/
├── setup.cmd                   one-time dependency + database setup
├── manage.py                   root shim: `python manage.py ...` works from here too
├── start-backend.cmd           Django API launcher (CMD)
├── start-ai.cmd                FastAPI/TensorFlow launcher (CMD)
├── start-frontend.cmd          Vite dashboard launcher (CMD)
├── start-all.cmd               open all three services in separate windows
├── continue_training.cmd       safe fine-tune on newly added images (36 classes)
├── verify-all.cmd              end-to-end acceptance checks (CMD)
├── backup.cmd                  timestamped, checksum-verified backup (CMD)
├── restore.cmd                 staged or in-place restore (CMD)
├── docker-compose.yml          PostgreSQL + backend + AI + frontend proxy
├── scripts/
│   ├── acceptance.py           stdlib-only end-to-end checker
│   ├── backup.py               pg_dump/SQLite snapshot, model and report archive
│   └── restore.py              checksum-verified staged/in-place restore
├── deploy/
│   ├── nginx/freshguard.conf    single-host Nginx reverse proxy
│   ├── caddy/Caddyfile         single-host Caddy reverse proxy
│   └── systemd/*.service       Gunicorn and Uvicorn units
├── backend/                    Django REST API
│   ├── config/                 settings, URLs, WSGI/ASGI
│   ├── users/                  custom user, roles, JWT views
│   ├── devices/                fridges, device-key authentication
│   ├── core/                   inventory, telemetry, chat, analytics
│   │   └── management/commands/seed_demo.py
│   ├── dataset/                bundled pre-split food-image dataset
│   ├── tests/                  36 API tests
│   ├── Dockerfile
│   └── entrypoint.sh
├── ai_service/                 TensorFlow benchmark + FastAPI inference
│   ├── train.py                five-model benchmark and report generator
│   ├── continue_training.py    safe fine-tune + no-forgetting guard
│   ├── api.py                  /health, /predict, /metrics, /results
│   ├── models/                 champion model, class names, metadata
│   ├── results/                JSON, Markdown, 300-DPI PNGs, numeric CSVs
│   ├── tests/                  7 service tests
│   └── Dockerfile
├── frontend/                   React 18 + TypeScript + Vite dashboard
│   ├── src/api/client.ts       typed API client with token refresh
│   ├── src/auth/               session context and route guards
│   ├── src/components/         layout, UI primitives, toasts, icons
│   ├── src/pages/              ten application pages
│   ├── src/styles.css          complete design system, no UI library
│   └── README.md
├── docs/
│   ├── API.md                  endpoint contracts and examples
│   ├── AI.md                   benchmark methodology and results
│   ├── HARDWARE.md             ESP32 reference build and provisioning
│   ├── DEPLOYMENT.md           deployment shapes, proxy and Compose
│   └── OPERATIONS.md           checks, backup, restore, incident runbooks
└── README.md
```

---

## Quick start

### Prerequisites

| Tool | Version used | Check |
|---|---|---|
| Python | 3.12.x | `python --version` |
| Pipenv | 2026.11.0 | `python -m pipenv --version` |
| Node.js | 18+ (20 LTS recommended) | `node --version` |
| npm | 9+ | `npm --version` |
| Git | any recent | `git --version` |

**Windows note:** on this machine `pipenv` is not on `PATH`. Every command below therefore
uses `python -m pipenv`, which is equivalent and works from PowerShell, CMD and CI.
On Linux/macOS you may replace it with `pipenv`.

If `pipenv` is not on `PATH` in a Command Prompt, the repository also ships
`pipenv.cmd` inside `backend\` and `ai_service\`, so `pipenv shell`, `pipenv sync --dev`
and `pipenv run ...` work from those folders without installing anything globally.

No `.env` file is loaded anywhere. Configuration is read from environment variables
(or uses safe local defaults), which keeps deployment explicit and avoids hidden state.

### Windows CMD launchers (recommended on Windows)

The repository ships `.cmd` launchers that work from **Command Prompt (`cmd.exe`)**, double-click, or PowerShell. They resolve their own folder, so they can be started from anywhere and do not depend on `pipenv` being on `PATH`.

| Script | What it does |
|---|---|
| `setup.cmd` | First-time install: backend + AI virtualenvs, migrations, demo seed, `npm install` |
| `start-backend.cmd` | Clears stale listeners, ensures the backend venv exists, applies migrations, starts Django on `127.0.0.1:8000` and auto-starts AI on `8001` |
| `start-ai.cmd` | Optional manual AI start: clears port `8001`, sets the CPU-safe TensorFlow variables, starts FastAPI |
| `start-frontend.cmd` | Installs `node_modules` if missing, starts Vite on `127.0.0.1:5173` |
| `start-all.cmd` | Opens backend+AI and frontend in two console windows, waits until both are healthy, then reports READY or a clear warning |
| `train-full.cmd` | Backs up the current champion, prepares a resized dataset copy, then retrains a compact MobileNetV2 on every deduplicated image (memory-safe for low-RAM hosts) |
| `continue_training.cmd` | Stops all three services, fine-tunes the existing champion on new images replayed with the originals (36 classes unchanged), applies a no-forgetting guard, then restarts the stack. `--skip-prepare` reuses images prepared by an earlier run |
| `verify-all.cmd` | End-to-end acceptance checks against the running stack |
| `backup.cmd` | Timestamped, SHA-256-verified backup of database, models and reports |
| `restore.cmd` | Staged extraction or in-place restore with safety backup |
| `backend\run.cmd` | Shortcut that calls `start-backend.cmd` |
| `ai_service\run.cmd` | Shortcut that calls `start-ai.cmd` |
| `frontend\run.cmd` | Shortcut that calls `start-frontend.cmd` |

**Manual commands from the project root:** use `start-backend.cmd` (or `python manage.py ...`). The real Django script is `backend\manage.py`; the root `manage.py` shim redirects to it and prints where it is running. Do **not** type `cd backend` followed by `python manage.py runserver` if the `cd` fails — the shim removes that whole class of working-directory error.

Typical first run:

```bat
cd /d "C:\Users\Mark\Desktop\full project"
setup.cmd
start-all.cmd
```

After the first setup, only `start-all.cmd` is needed. It waits for Django and the AI health endpoint before printing READY, so a slow start is visible instead of silent. The backend runs a **supervisor** for the AI service: if `api.py` exits or stops answering `/health`, it is restarted automatically with bounded backoff (3s up to 60s). The backend window logs `[FreshGuard][AI] STARTING ... READY ... EXITED ... RESTARTING`. Stopping the backend stops the supervisor and its AI child. Running `start-ai.cmd` manually is fine — the supervisor detects the existing healthy service and will not spawn a duplicate.

If a port is already in use by an unrelated program, run `netstat -ano | findstr :8000` (or `:8001` / `:5173`), stop that process, and retry.

> The launchers assume `python` and `npm` are on `PATH`. They print a clear error with installation guidance if either is missing.

### 1. Backend — Django API

```powershell
cd "C:\Users\Mark\Desktop\full project\backend"

# Create the virtualenv and install pinned dependencies
python -m pipenv sync --dev

# Apply migrations to the local PostgreSQL database (smart_fridge on port 5433)
python -m pipenv run python manage.py migrate

# Optional: create an extra administrator
python -m pipenv run python manage.py createsuperuser

# Load demo users, fridges, food and telemetry (safe to run repeatedly)
python -m pipenv run python manage.py seed_demo

# Start the API
python -m pipenv run python manage.py runserver 127.0.0.1:8000
```

Verify: <http://127.0.0.1:8000/> returns the service discovery document, and
<http://127.0.0.1:8000/admin/> serves the Django admin.

### 2. AI service — FastAPI + TensorFlow

```powershell
cd "C:\Users\Mark\Desktop\full project\ai_service"

python -m pipenv sync --dev

# Keep TensorFlow inside the CPU/memory budget of a small machine
$env:TF_ENABLE_ONEDNN_OPTS = "0"
$env:TF_NUM_INTRAOP_THREADS = "1"
$env:TF_NUM_INTEROP_THREADS = "1"
$env:OMP_NUM_THREADS = "1"

python -m pipenv run python api.py
```

Verify: <http://127.0.0.1:8001/health> and <http://127.0.0.1:8001/docs>.

`api.py` binds `0.0.0.0:8001`. TensorFlow and NumPy are imported lazily, so `/health`,
`/metrics` and `/results/` start and serve without loading the model; the first `/predict`
pays the TensorFlow load cost. If the model artefacts are missing, `/health` reports
`degraded` and `/predict` returns HTTP 503 with a clear message. Rebuild them with
`train.py` (see [docs/AI.md](docs/AI.md)). On a host with little free memory, `/predict`
returns 503 with memory guidance while the read-only endpoints stay up. The first
prediction after a restart takes about 1–2 minutes on the reference 2-core CPU; later
predictions are fast because the model stays cached.

### 3. Frontend — React dashboard

```powershell
cd "C:\Users\Mark\Desktop\full project\frontend"

npm install
npm run dev
```

Open <http://127.0.0.1:5173> and sign in with a demo account.

Production build:

```powershell
npm run build      # runs tsc --noEmit, then vite build
npm run preview    # serves dist/ on http://127.0.0.1:4173
```

To point the dashboard at another host, set the compile-time variables before `npm run dev`
or `npm run build` (no `.env` file is used):

```powershell
$env:VITE_API_BASE_URL = "http://192.168.1.20:8000"
$env:VITE_AI_BASE_URL  = "http://192.168.1.20:8001"
npm run dev
```

The remote Django host must then allow the dashboard origin through
`CORS_ALLOWED_ORIGINS`, and `DJANGO_ALLOWED_HOSTS` must include the backend hostname.

### Run all three services

| Terminal | Directory | Command | URL |
|---|---|---|---|
| 1 | `backend` | `python -m pipenv run python manage.py runserver 127.0.0.1:8000` | <http://127.0.0.1:8000> |
| 2 | `ai_service` | `python -m pipenv run python api.py` | <http://127.0.0.1:8001> |
| 3 | `frontend` | `npm run dev` | <http://127.0.0.1:5173> |

---

## Demo accounts

`seed_demo` is idempotent: it upserts the accounts, resets their passwords to the values
below, refreshes the demo inventory expiry dates, and only creates telemetry when a demo
fridge has no readings yet.

| Role | Username | Email | Password | Scope |
|---|---|---|---|---|
| System owner (`ADMIN`) | `admin` | `admin@freshguard.local` | `Admin12345!` | Whole fleet, all users, Django admin |
| Customer (`CUSTOMER`) | `demo` | `demo@freshguard.local` | `Demo12345!` | Own fridges and inventory only |

Seeded data:

- 3 fridges: `FRIDGE-001` (Kitchen), `FRIDGE-002` (Garage freezer), `FRIDGE-003` (Office)
- 14 food items across fresh, expiring and expired states
- 54 sensor readings (18 per fridge) with realistic drift

> Change both passwords before exposing the system beyond localhost.

Seed options:

```powershell
python -m pipenv run python manage.py seed_demo             # full demo
python -m pipenv run python manage.py seed_demo --no-sensors
```

---

## Using the assistant

Every authenticated page shows a **Ask FreshGuard** launcher in the bottom-right corner.
It opens the same conversation that the full **Food assistant** page uses, so a question
asked in the widget appears on the page and vice versa.

| Capability | Behaviour |
|---|---|
| Where it appears | Dashboard, inventory, devices, sensors, analytics, assistant, AI insights and admin pages |
| Language | English only; no language selector is shown |
| Answers | Curated topic guides for temperature, leftovers, power cuts, defrosting, vegetables, cleaning and spoilage |
| Named foods | A recognised food adds its shelf-life guide plus a Wikipedia summary; unrelated questions never fetch an unrelated article |
| Offline behaviour | If Wikipedia is unavailable, the built-in English guide still answers |
| Convenience | Unread badge, suggested prompts, copy answer, retry after an error, `Escape` to close, focus restoration, mobile bottom sheet |
| Transparency | The topbar **Status** pill opens a panel listing the nine features that work now and the ten planned items |

> The assistant gives general food-storage guidance, not medical advice. Conversations are
> stored per account and are private to that user.

---

## AI benchmark results

The committed benchmark is a **full-dataset CPU run** on the deduplicated images. It uses
all 2,914 unique images with a fresh stratified 70/15/15 split
(2,036 train / 439 validation / 439 test), so every one of the 36 classes has non-zero
recall, precision and F1.

Configuration: 36 classes, image size 128 px, MobileNetV2 with cached ImageNet weights,
batch size 2, seed 42. Champion selection rule: **highest test macro-F1, then accuracy**.

| Rank | Model | Parameters | Test accuracy | Test macro precision | Test macro recall | Test macro-F1 | Test macro ROC-AUC |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | **MobileNetV2** (champion) | 2,600,292 | 0.6970 | 0.7040 | 0.6973 | **0.6814** | 0.9655 |

`python scripts\verify_recognition.py` confirms **36 of 36 classes are recognised**.

Upload decisions are calibrated to this exact model rather than a guessed cutoff. Measured
over 357 held-out images with two unreadable files excluded, top-1 confidence ranged
0.237–1.000 (median 1.000; correct predictions median 1.000 vs 0.868 for wrong ones), so
the old 0.55 cutoff was meaningless for the previous smoke model and the very low old
thresholds would have labelled every clear photo as certain. `/predict` now always returns
the top class name and uses `known` (≥0.95 with a ≥0.20 margin: 93.1% accurate over 73.1%
of images), `best_match` (≥0.50 with a ≥0.01 margin), or `unknown` (below that). This is
confidence calibration, not true open-set detection — confirm visually before use. A
tighter `≥0.98 / ≥0.10` rule would reach 94.2% but cover only 68.1%; the shipped thresholds
keep the wider coverage. Details and the full threshold sweep are in
[docs/AI.md](docs/AI.md#61-prediction-calibration-why-uploads-no-longer-say-unknown-for-everything).

Every upload response also includes `all_predictions`: every trained class ranked from
highest to lowest confidence, so the AI Insights screen shows the entire trained dataset
behind each decision, not only the top five. `top_predictions` remains the compact summary.

When you add more photos for foods the model already knows, run `continue_training.cmd`.
It keeps the exact 36 labels, merges matching new images with the originals (replay),
fine-tunes the current champion with a frozen backbone, and promotes the result only if no
class recall drops by more than 0.15 and macro-F1/accuracy stay within 0.02. Old champions
are backed up under `ai_service/models/backup_pre_continue_<timestamp>/`. See
[docs/AI.md](docs/AI.md#continuing-training-after-adding-images-to-existing-classes).

Every number above is also exported as data:

| File | Contents |
|---|---|
| [`ai_service/results/model_comparison.csv`](ai_service/results/model_comparison.csv) | All models × all metrics for train/validation/test |
| [`ai_service/results/per_class_metrics.csv`](ai_service/results/per_class_metrics.csv) | Champion precision, recall, F1 and support per class |
| [`ai_service/results/confusion_matrix.csv`](ai_service/results/confusion_matrix.csv) | Champion confusion matrix for the benchmark classes |
| [`ai_service/results/benchmark_report.json`](ai_service/results/benchmark_report.json) | Machine-readable full report |
| [`ai_service/results/benchmark_report.md`](ai_service/results/benchmark_report.md) | Human-readable summary |

Charts (300 DPI): `model_comparison.png`, `training_history.png`,
`confusion_matrix.png`, `roc_auc_curves.png`.

The AI Insights page renders the same tables and downloads from the live service, and
`GET /metrics` exposes absolute URLs derived from the request base URL.

Full training and tuning instructions are in [docs/AI.md](docs/AI.md).

---

## API at a glance

Primary base URL: `http://127.0.0.1:8000`.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `POST` | `/api/auth/register/` | Public | Register a customer |
| `POST` | `/api/auth/login/` | Public | Obtain access + refresh + user profile |
| `POST` | `/api/auth/password-reset/` | Public (DEBUG only) | Local demo password reset from the login page |
| `POST` | `/api/auth/token/refresh/` | Refresh token | Rotate the access token |
| `GET` | `/api/auth/me/` | JWT | Current profile |
| `GET` | `/api/auth/users/` | Admin JWT | User directory |
| `GET/POST` | `/api/devices/` | JWT | List or register fridges |
| `GET/PATCH/DELETE` | `/api/devices/{id}/` | JWT | Read, update or delete a fridge |
| `POST` | `/api/devices/{id}/rotate-key/` | JWT | Issue a new hardware key |
| `GET` | `/api/devices/summary/` | Admin JWT | Fleet online/offline counts |
| `GET/POST` | `/api/food/` | JWT | Inventory list and create (POST accepts multipart with an `image`) |
| `GET` | `/api/food/storage-guide/?food=<name>` | JWT | Suggested category, storage location and expiry for a trained food |
| `GET/PATCH/DELETE` | `/api/food/{id}/` | JWT | Inventory item operations |
| `GET/POST` | `/api/sensors/` | JWT or device key | Telemetry list and write |
| `GET` | `/api/sensors/latest/` | JWT or device key | Newest reading (or `null`) |
| `GET/POST` | `/api/chat/` | JWT | Chat history and assistant questions |
| `GET` | `/api/analytics/summary/` | JWT | Role-scoped KPIs |

AI service base URL: `http://127.0.0.1:8001`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Artefact readiness and champion name |
| `POST` | `/predict` | Multipart image classification (all trained classes ranked, plus compact top five) |
| `GET` | `/metrics` | Benchmark report, metadata, chart and CSV URLs |
| `GET` | `/results/{file}` | Static PNG, CSV, JSON and Markdown reports |
| `GET` | `/docs` | Interactive OpenAPI documentation |

Full request and response contracts, filters, validation limits and error shapes are in
[docs/API.md](docs/API.md).

---

## Hardware adaptation

The implementation was adapted to the available environment rather than assuming a
server or GPU:

| Constraint | Adaptation |
|---|---|
| CPU-only, no CUDA | TensorFlow CPU build; transfer learning with frozen bases; one worker |
| 2 vCPU | `TF_NUM_INTRAOP_THREADS=1`, `TF_NUM_INTEROP_THREADS=1`, `OMP_NUM_THREADS=1` |
| 8 GB RAM | Batch size 2, 128 px inputs, full deduplicated dataset, single uvicorn process, lazy TensorFlow import so health/metrics survive memory pressure |
| No remote database server | Local PostgreSQL on `127.0.0.1:5433`; SQLite remains an explicit fallback |
| Small screen/device fleet | Server-side filtering and ordering; client-side search for already-loaded lists |
| Unreliable internet | Chatbot falls back to a curated guide; AI service is independently restartable |
| ESP32 flash/RAM | Compact JSON payload; a single key header; no TLS client certificate requirement locally |
| Low disk budget | Four PNGs, three CSVs, JSON/Markdown reports; no duplicate exports |

**Reference hardware for a physical fridge**

- ESP32 DevKit v1 (or equivalent with Wi-Fi)
- DHT22 temperature/humidity sensor (or DS18B20 for temperature-only builds)
- MQ-135 analog air-quality sensor (optional; omit `air_quality` if absent)
- 5 V / 2 A power supply, level-safe wiring, enclosure
- Wi-Fi network reachable by the Django host

Wiring, a complete Arduino reference sketch, provisioning steps, key rotation, offline
buffering, calibration and production TLS guidance are in [docs/HARDWARE.md](docs/HARDWARE.md).

---

## Configuration reference

### Django

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | insecure local value | **Must** be set in production |
| `DJANGO_DEBUG` | `true` | Set `false` in production |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,0.0.0.0,backend` | Comma-separated hosts |
| `DB_ENGINE` | `sqlite` | `postgres` selects PostgreSQL instead |
| `POSTGRES_DB` / `_USER` / `_PASSWORD` / `_HOST` / `_PORT` | `smart_fridge` / `smart_fridge` / `Michel@12` / `127.0.0.1` / `5433` | Local PostgreSQL connection; Compose overrides host/port |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Allowed dashboard origins |
| `CORS_ALLOW_ALL_ORIGINS` | `false` | Development escape hatch only |
| `JWT_ACCESS_MINUTES` | `60` | Access-token lifetime |
| `JWT_REFRESH_DAYS` | `1` | Refresh-token lifetime |
| `DJANGO_LOG_LEVEL` | `INFO` | Root/Django log level |
| `CHATBOT_LOG_LEVEL` | `INFO` | Chatbot log level |

### AI service

| Variable | Default | Purpose |
|---|---|---|
| `AI_MODEL_DIR` | `ai_service/models` | Champion artefacts |
| `AI_RESULTS_DIR` | `ai_service/results` | Reports and CSVs |
| `DATASET_DIR` | `../backend/dataset` | Training dataset for `train.py` |
| `LOG_LEVEL` | `INFO` | Service log level |
| `TF_ENABLE_ONEDNN_OPTS` | unset | Set `0` on constrained CPUs |
| `TF_NUM_INTRAOP_THREADS` | unset | Set `1` on 2-core machines |
| `TF_NUM_INTEROP_THREADS` | unset | Set `1` on 2-core machines |
| `OMP_NUM_THREADS` | unset | Set `1` to avoid thread oversubscription |

### Frontend

| Variable | Default | Notes |
|---|---|---|
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Baked in at build time |
| `VITE_AI_BASE_URL` | `/ai` in dev, `http://127.0.0.1:8001` in a build | Vite proxies `/ai` to 8001; leaving it unset is safest. An empty value is kept in production builds because nginx/Caddy proxy `/health` by path |

---

## Tests

### Backend

```powershell
cd backend
.\pipenv.cmd run pytest tests\test_api.py -q
# 55 passed
```

The suite covers registration/login, role isolation, device ownership, food validation,
freshness filters, telemetry authentication (JWT and device key), chat persistence,
curated assistant routing (temperature, leftovers, power cuts, spoilage, unrelated
questions), analytics scoping, admin-only endpoints, key rotation, the storage guide and
multipart image-backed inventory creation.

### AI service

```powershell
cd ai_service
$py = "C:\Users\Mark\.virtualenvs\ai_service-m7HO-kvj\Scripts\python.exe"
& $py -m pytest -q
# 7 passed
```

The suite covers health readiness, metrics shape, chart/table URLs, CSV MIME types,
prediction input validation and static report serving.

### Frontend

```powershell
cd frontend
npm run typecheck
npm run build
```

Verified output: 60 modules transformed; CSS 54.98 kB (11.09 kB gzip); JS 277.82 kB
(83.35 kB gzip). The browser smoke path also confirms the launcher and status panel on
all eight authenticated routes with zero console errors.

### End to end

```bat
verify-all.cmd
```

The script is standard-library Python and talks to the running stack. It checks the API
discovery document, login, profile, device fleet, inventory, telemetry, analytics, chat
history, AI health and benchmark artefacts, and the frontend shell. It is read-only by
default.

```bat
verify-all.cmd --write      :: also creates and deletes one food item and asks one question
verify-all.cmd --predict    :: also loads TensorFlow and classifies a generated PNG
verify-all.cmd --json       :: machine-readable output
```

Verified on this host: `11 passed, 0 failed, 3 skipped` without flags and
`13 passed, 0 failed, 1 skipped` with `--write`.

---

## Docker

Both Python layers ship production Dockerfiles. The frontend is a static bundle and can
be served by any web server or CDN. A complete Compose stack is provided in
`docker-compose.yml`.

```powershell
# Backend image (defaults to PostgreSQL; set DB_ENGINE=sqlite for the file-based database)
docker build -t freshguard-backend ./backend
docker run --rm -p 8000:8000 `
  -e DJANGO_DEBUG=false `
  -e DJANGO_SECRET_KEY="replace-with-a-long-random-value" `
  -e DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1" `
  freshguard-backend

# AI image (artefacts must exist before building because they are copied into the image)
docker build -t freshguard-ai ./ai_service
docker run --rm -p 8001:8001 freshguard-ai

# Frontend static build
cd frontend
npm ci
npm run build
# deploy dist/ behind Nginx/Caddy and set the two VITE_* variables at build time
```

The backend container runs migrations and `collectstatic` on start via `entrypoint.sh`.
The image already defaults to PostgreSQL; set the `POSTGRES_*` variables for your
database service. `psycopg[binary]` is already in the requirements.

The Compose stack uses PostgreSQL and a same-origin Nginx proxy on port `8080`:

```powershell
$env:DJANGO_SECRET_KEY = "replace-with-a-long-random-value"
$env:POSTGRES_PASSWORD = "replace-with-a-strong-database-password"
docker compose config
docker compose up --build -d
docker compose exec backend python manage.py seed_demo
```

> Docker is **not installed** on the development host used for this repository, so the
> Compose stack and the reverse-proxy templates are authored but unverified here. Run
> `docker compose config` before `up`. Full instructions are in
> [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `pipenv` is not recognized | Scripts directory not on `PATH` | Use `python -m pipenv ...` (documented everywhere) |
| `cd backend` prints `The system cannot find the path specified.` then `python: can't open file ...\manage.py` | A manual two-step command was used and the working directory ended up wrong | Skip `cd` entirely: run `start-backend.cmd` from the project root, or `python manage.py runserver 127.0.0.1:8000` (the root `manage.py` shim prints exactly which backend folder it used) |
| Vite prints `http proxy error: /health ... ECONNREFUSED 127.0.0.1:8001` | The frontend dev server is running while the AI service is stopped or still loading | Expected during startup/training. The `/ai` proxy now answers `/health` with `status: degraded` and one short warning instead of a stack trace. Start `start-all.cmd`; the status light turns green once AI answers |
| `No virtualenv has been created` | Pipenv environment removed or never created | `python -m pipenv sync --dev` |
| Login returns 401 | Wrong identifier/password, or user inactive | Use `admin` / `admin@freshguard.local`; check `is_active` |
| CORS error in the browser | Origin mismatch (`localhost` vs `127.0.0.1`) or missing remote origin | Add the exact origin to `CORS_ALLOWED_ORIGINS` and restart Django |
| Dashboard says API unreachable | Django not running or wrong port | Start on `127.0.0.1:8000`; check `VITE_API_BASE_URL` |
| AI panel says service unavailable | AI service is still starting or was stopped | Restart with `start-backend.cmd`; it auto-starts AI on 8001. The page retries with backoff and the status light rechecks every 60 seconds |
| Django log shows repeated `GET /health ... 404` | A browser tab is sending the AI health check to Django on port 8000, usually because `VITE_AI_BASE_URL` was set to the Django URL | Leave `VITE_AI_BASE_URL` unset: dev now uses the `/ai` Vite proxy to 8001, and an accidental Django URL is rejected with a clear message |
| `api.py` says port 8001 is already in use | An older FreshGuard AI process is still listening | `api.py` now stops its own stale process and restarts; `start-ai.cmd` also clears the port first |
| `/predict` says the model cannot start because of low memory | TensorFlow cannot allocate its ~1–1.5 GB commit charge | Close other applications or raise the Windows page file, then press **Identify food** again; `/health` and `/metrics` keep working |
| `/predict` returns 503 | Model artefacts missing, or TensorFlow cannot load | Run `train.py`; on a busy 8 GB host free memory or raise the page file — `/health` and `/metrics` keep working |
| `/metrics` returns 503 | `benchmark_report.json` missing | Run the benchmark, then reload |
| CSV downloads as Excel | Windows registry MIME mapping | Fixed in `api.py` via `mimetypes.add_type("text/csv", ".csv")`; restart the service |
| TensorFlow killed / system slow | Too many threads or batch too large | Set the four memory env vars above; the full retrain uses batch size 2 at 128 px |
| PostgreSQL connection refused | Local service stopped or wrong port | Start `postgresql-x64-18`; this host listens on `5433`, not `5432` |
| `permission denied for relation` | Wrong database role | Use `smart_fridge` / `Michel@12`, or grant privileges to your own role |
| Port already in use | Previous process still running | `Get-NetTCPConnection -LocalPort 8000,8001,5173` then stop the PID |
| Demo data duplicated | Expected? | `seed_demo` is idempotent by UID/name; telemetry is not regenerated when present |
| `seed_demo` non-ASCII output garbled | PowerShell console encoding | `$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()` |

---

## Security notes

- The default `DJANGO_SECRET_KEY` is **development only**. Set a long random value in production.
- Demo passwords are public by design. Change them before any non-local deployment.
- JWTs are stored in `localStorage`. This is simple and works for a LAN dashboard, but a
  production deployment with untrusted third-party scripts should move to httpOnly cookies
  plus CSRF protection.
- Device API keys are returned to the owning user for firmware provisioning. Treat them as
  secrets: rotate immediately if leaked, and never commit real keys.
- The AI service is unauthenticated and allows all CORS origins because it exposes no
  private data and runs separately. Restrict it at the reverse proxy if it is exposed.
- Run behind HTTPS in production, set `DJANGO_DEBUG=false`, enable HSTS, and keep
  `SECURE_SSL_REDIRECT`/secure-cookie switches aligned with the TLS terminator.
- Backups: `backup.cmd` exports the active database (PostgreSQL via `pg_dump`, SQLite via
  the online backup API) together with models, reports and uploads. Keep the archive and
  its SHA-256 manifest somewhere safe; the model and reports can be regenerated.

---

## Documentation

| Document | Contents |
|---|---|
| [docs/API.md](docs/API.md) | Every endpoint, payload, filter, validation rule and error shape |
| [docs/AI.md](docs/AI.md) | Dataset, benchmark methodology, metrics, CSVs, retraining and CPU tuning |
| [docs/HARDWARE.md](docs/HARDWARE.md) | Reference ESP32 build, wiring, firmware, provisioning and field operations |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Deployment shapes, reverse proxy, Compose, systemd and HTTPS hardening |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Checks, backup/restore, upgrades and incident runbooks |
| [frontend/README.md](frontend/README.md) | Frontend architecture, routes, scripts and deployment |

---

## Roadmap

- **Phase 1 — Backend:** complete (auth, devices, inventory, telemetry, chat, analytics).
- **Phase 2 — AI service:** complete (five-model benchmark, artefacts, CSV exports, FastAPI).
- **Phase 3 — Frontend:** complete (all pages, design system, build verified, floating
  assistant on every authenticated page, in-app available/coming-soon status panel).
- **Phase 4 — Integration and docs:** complete. Added end-to-end acceptance (`verify-all.cmd`),
  backup/restore tooling (`backup.cmd`, `restore.cmd`), Docker Compose, Nginx/Caddy/systemd
  deployment templates, `docs/DEPLOYMENT.md` and `docs/OPERATIONS.md`. Docker and proxy
  templates are configs only on this Windows host; ESP32 physical validation remains open.
