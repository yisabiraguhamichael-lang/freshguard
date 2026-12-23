# Deployment guide

FreshGuard is three services plus a database:

| Service | Technology | Local port | Public path behind the reference proxy |
|---|---|---|---|
| Dashboard | React 18 static bundle (Vite) | `5173` dev / `4173` preview | `/` |
| API | Django 5 + DRF, Gunicorn in production | `8000` | `/api/`, `/admin/`, `/static/` |
| AI service | FastAPI + TensorFlow | `8001` | `/health`, `/metrics`, `/predict`, `/results/` |
| Database | PostgreSQL locally and in Compose | `5433` host / `5432` Compose | not exposed |

> **Honest status.** The Windows CMD deployment is executed and verified in this
> workspace. The Nginx, Caddy, systemd and Docker Compose assets in this repository are
> reviewed templates, but they were **not executed here** because this machine has neither
> Docker nor a Linux host. Treat them as a starting point, run the validation commands in
> each section, and keep `DJANGO_DEBUG=false` in any shared environment.

---

## Contents

1. [Deployment shapes](#deployment-shapes)
2. [Configuration model](#configuration-model)
3. [Windows CMD (verified)](#windows-cmd-verified)
4. [Single Linux host with Nginx](#single-linux-host-with-nginx)
5. [Single Linux host with Caddy](#single-linux-host-with-caddy)
6. [systemd units](#systemd-units)
7. [Docker Compose](#docker-compose)
8. [HTTPS and hardening](#https-and-hardening)
9. [Post-deployment verification](#post-deployment-verification)
10. [Known gaps](#known-gaps)

---

## Deployment shapes

| Shape | Best for | Status in this workspace |
|---|---|---|
| Three CMD windows on Windows | Demo, coursework, development | **Verified** |
| One Linux host, Nginx or Caddy in front | Small LAN or single public host | Configs authored, not executed here |
| Docker Compose | Reproducible demo/staging stack with PostgreSQL | Config authored, not executed here |
| systemd + reverse proxy | Long-running Linux install | Units authored, not executed here |

The application does not require a particular shape. Every service reads its
configuration from environment variables and has a safe local default, so you can move
from CMD to a proxy or container without code changes.

---

## Configuration model

There is **no `.env` file** in this project. Configuration comes from the shell, the
container environment, or the systemd `Environment=` lines.

### Django

| Variable | Local default | Production guidance |
|---|---|---|
| `DJANGO_SECRET_KEY` | insecure development value | **Required.** Long random value, unique per deployment |
| `DJANGO_DEBUG` | `true` | **`false`** |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,0.0.0.0,backend` | Add the public hostname; remove `0.0.0.0` |
| `DB_ENGINE` | `sqlite` | Set `postgres` for a PostgreSQL deployment |
| `POSTGRES_DB` / `_USER` / `_PASSWORD` / `_HOST` / `_PORT` | `smart_fridge` / `smart_fridge` / `Michel@12` / `127.0.0.1` / `5433` | Set all five for your own server; never reuse the sample password |
| `POSTGRES_CONN_MAX_AGE` | `60` | Keep a pool only if the database supports it |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Add the dashboard origin exactly; omit when same-origin |
| `CSRF_TRUSTED_ORIGINS` | localhost/127.0.0.1 on 5173 and 8000 | Add `https://<dashboard-host>` |
| `JWT_ACCESS_MINUTES` | `60` | Shorter on a public host |
| `JWT_REFRESH_DAYS` | `1` | Keep short until refresh-token revocation is added |
| `DJANGO_SECURE_SSL_REDIRECT` | `false` | `true` only when TLS is terminated correctly |
| `DJANGO_SESSION_COOKIE_SECURE` | `true` when `DEBUG=false` | Keep `true` behind HTTPS |
| `DJANGO_CSRF_COOKIE_SECURE` | `true` when `DEBUG=false` | Keep `true` behind HTTPS |
| `DJANGO_HSTS_SECONDS` | `0` | `31536000` after HTTPS is proven |
| `DJANGO_LOG_LEVEL` | `INFO` | `INFO`; `DEBUG` only while diagnosing |

### AI service

| Variable | Default | Notes |
|---|---|---|
| `AI_MODEL_DIR` | `ai_service/models` | Champion `.keras`, class names, metadata |
| `AI_RESULTS_DIR` | `ai_service/results` | Reports, charts, CSVs |
| `LOG_LEVEL` | `INFO` | Uvicorn/FastAPI log level |
| `TF_ENABLE_ONEDNN_OPTS` | unset | `0` on constrained CPUs |
| `TF_NUM_INTRAOP_THREADS` | unset | `1` on a 2-core host |
| `TF_NUM_INTEROP_THREADS` | unset | `1` on a 2-core host |
| `OMP_NUM_THREADS` | unset | `1` to avoid thread oversubscription |

### Frontend build

`VITE_API_BASE_URL` and `VITE_AI_BASE_URL` are compile-time values. Leave both **empty**
for a same-origin reverse proxy. Set them to absolute URLs only when the browser talks to
the Python services directly.

---

## Windows CMD (verified)

This is the reference developer and demo deployment.

### One-time setup

```bat
cd /d "C:\Users\Mark\Desktop\full project"
setup.cmd
```

`setup.cmd` creates both Pipenv virtualenvs, applies migrations, seeds demo data and runs
`npm install`.

### Start

```bat
start-all.cmd
```

This opens three windows:

| Window | URL | Notes |
|---|---|---|
| FreshGuard Backend | <http://127.0.0.1:8000> | Discovery JSON at `/`, admin at `/admin/` |
| FreshGuard AI Service | <http://127.0.0.1:8001/health> | TensorFlow loads on first `/predict` |
| FreshGuard Frontend | <http://127.0.0.1:5173> | Dashboard |

`start-all.cmd` needs an interactive console. It cannot be driven through redirected
input; start each `start-*.cmd` directly in automation instead.

### Verify

```bat
verify-all.cmd
```

Expected on the seeded demo:

```
Summary: 11 passed, 0 failed, 3 skipped
```

The three skips are the optional write and prediction checks. Add them explicitly:

```bat
verify-all.cmd --write      :: creates/deletes one probe item and asks one question
verify-all.cmd --predict    :: loads TensorFlow and classifies a generated PNG
verify-all.cmd --json       :: machine-readable result for CI
```

### Stop

Close each service window, or press `Ctrl+C` in it. If a port stays bound:

```bat
netstat -ano | findstr :8000
taskkill /PID <pid> /F
```

---

## Single Linux host with Nginx

Assumed layout:

```
/opt/freshguard/                 repository + virtualenvs
/opt/freshguard/backend/staticfiles/
/var/www/freshguard/dist/        React production build
```

### 1. Install the services

```bash
sudo useradd --system --home /opt/freshguard --shell /usr/sbin/nologin freshguard
sudo mkdir -p /opt/freshguard /var/www/freshguard
sudo chown -R freshguard:freshguard /opt/freshguard /var/www/freshguard
# copy the repository into /opt/freshguard

cd /opt/freshguard/backend
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export DJANGO_SECRET_KEY='replace-with-a-long-random-value'
export DJANGO_DEBUG=false
export DJANGO_ALLOWED_HOSTS=freshguard.example.com
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py seed_demo          # optional demo data
deactivate

cd /opt/freshguard/ai_service
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
deactivate
```

### 2. Build the dashboard

Build with **empty** `VITE_*` values so the browser uses the proxy:

```bash
cd /opt/freshguard/frontend
npm ci
VITE_API_BASE_URL= VITE_AI_BASE_URL= npm run build
sudo rsync -a --delete dist/ /var/www/freshguard/dist/
```

### 3. Enable Nginx

```bash
sudo cp deploy/nginx/freshguard.conf /etc/nginx/conf.d/freshguard.conf
sudo nginx -t
sudo systemctl reload nginx
```

Open <http://server:8080>. The proxy routes `/api/`, `/admin/` and `/static/` to Django
and the four AI paths to FastAPI. `proxy_set_header Host` and `X-Forwarded-Proto` are
required: FastAPI builds absolute chart/table URLs from the request, and Django uses the
host for admin links and CSRF.

### 4. Check

```bash
curl -fsS http://127.0.0.1:8000/ >/dev/null && echo "api ok"
curl -fsS http://127.0.0.1:8001/health >/dev/null && echo "ai ok"
curl -fsS http://127.0.0.1:8080/ >/dev/null && echo "frontend ok"
```

Then run the acceptance script from any machine that can reach the proxy:

```bash
python scripts/acceptance.py \
  --api http://server:8080 \
  --ai http://server:8080 \
  --frontend http://server:8080
```

Both services share one origin through the proxy, so the same base URL is used three
times. On Windows, call it with `python scripts\acceptance.py` instead.

---

## Single Linux host with Caddy

Caddy is simpler when you want automatic HTTPS. The example listens on `:8080` for local
testing; change the site address to your DNS name to enable certificates automatically.

```bash
sudo caddy validate --config deploy/caddy/Caddyfile
sudo caddy run --config deploy/caddy/Caddyfile
```

For a service-managed install, copy the same site block into `/etc/caddy/Caddyfile` and
run `sudo systemctl reload caddy`.

Caddy serves `/static/` from `/opt/freshguard/backend/staticfiles` and proxies the same
paths as the Nginx example. The header block removes the `Server` banner and adds
`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and `Permissions-Policy`.

---

## systemd units

The repository ships two units:

| Unit | Process | Bind |
|---|---|---|
| `deploy/systemd/freshguard-backend.service` | Gunicorn `config.wsgi` | `127.0.0.1:8000` |
| `deploy/systemd/freshguard-ai.service` | Uvicorn `api:app` | `127.0.0.1:8001` |

Install and start:

```bash
sudo cp deploy/systemd/freshguard-*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now freshguard-backend freshguard-ai
sudo systemctl status freshguard-backend freshguard-ai --no-pager
```

Before enabling, edit both files:

- `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, database variables.
- `DJANGO_SESSION_COOKIE_SECURE` / `DJANGO_CSRF_COOKIE_SECURE` and HSTS once HTTPS works.
- Paths if the repository is not at `/opt/freshguard`.

The frontend is static and intentionally has **no unit**: serve `dist/` with Nginx or
Caddy. Running `vite preview` as a production server is not recommended.

Logs:

```bash
sudo journalctl -u freshguard-backend -f
sudo journalctl -u freshguard-ai -f
```

Both units use `ProtectSystem=full`, `PrivateTmp=true`, `NoNewPrivileges=true` and
`ReadWritePaths` limited to the service directory. Reload after editing:

```bash
sudo systemctl daemon-reload
sudo systemctl restart freshguard-backend freshguard-ai
```

---

## Docker Compose

> **Unverified here.** `docker` is not installed on the development machine, so this file
> has not been built or started. Run `docker compose config` first; it catches syntax and
> missing-variable errors without starting anything.

`docker-compose.yml` defines PostgreSQL 16, the Django API, the AI service and the static
frontend behind Nginx on one origin.

### 1. Provide secrets in the shell (no `.env`)

**cmd.exe**

```bat
set DJANGO_SECRET_KEY=replace-with-a-long-random-value
set POSTGRES_PASSWORD=replace-with-a-strong-database-password
docker compose config
```

**PowerShell**

```powershell
$env:DJANGO_SECRET_KEY = "replace-with-a-long-random-value"
$env:POSTGRES_PASSWORD = "replace-with-a-strong-database-password"
docker compose config
```

**bash**

```bash
export DJANGO_SECRET_KEY='replace-with-a-long-random-value'
export POSTGRES_PASSWORD='replace-with-a-strong-database-password'
docker compose config
```

The Compose file uses `${VAR:?message}` for those two values, so a missing secret fails
fast instead of silently using a weak default.

### 2. Build and start

```bash
docker compose up --build -d
docker compose ps
```

Open <http://localhost:8080>. The first build downloads Node, Python, PostgreSQL and
TensorFlow layers and can take a long time on a slow connection.

### 3. Seed demo accounts (optional)

```bash
docker compose exec backend python manage.py seed_demo
```

### 4. What is exposed

| Port | Binding | Purpose |
|---|---|---|
| `8080` | all interfaces | Dashboard + proxy; the only public entrypoint |
| `8000` | `127.0.0.1` | Django convenience access from the host |
| `8001` | `127.0.0.1` | FastAPI docs/metrics convenience access |
| `5432` | not published | PostgreSQL stays on the internal network |

Remove the `ports` entries for `backend` and `ai` if you do not need host access.

### 5. Operations

```bash
docker compose logs -f backend ai frontend
docker compose restart backend
docker compose down            # keeps named volumes
docker compose down -v         # deletes PostgreSQL data and static volume
```

### 6. Backups inside Compose

The Windows `backup.cmd` tool now exports the local PostgreSQL database with `pg_dump`.
For the Compose container, dump from inside the database service and copy the AI artefacts:

```bash
docker compose exec -T db pg_dump -U smart_fridge smart_fridge > freshguard-db.sql
docker compose cp ai:/app/models ./backups/models
docker compose cp ai:/app/results ./backups/results
```

Restore with `psql` and `docker compose cp` in the opposite direction. This path is
documented but unverified in this workspace.

### 7. Compose limitations

- The AI image bakes in `models/` and `results/`; rebuild after retraining.
- One Uvicorn worker is intentional. TensorFlow does not need more on a small host and
  each worker multiplies memory.
- The bundled Nginx terminates plain HTTP. Put a TLS proxy in front, or add certificates
  and a 443 server block, before exposing it beyond localhost.
- Cookie-security switches are set to `false` in Compose because the demo is HTTP. Enable
  them as soon as TLS is in place.

---

## HTTPS and hardening

1. **Terminate TLS at the proxy**, not in Django or Uvicorn. Forward `Host` and
   `X-Forwarded-Proto`.
2. Set in Django:
   ```text
   DJANGO_DEBUG=false
   DJANGO_ALLOWED_HOSTS=freshguard.example.com
   CSRF_TRUSTED_ORIGINS=https://freshguard.example.com
   DJANGO_SECURE_SSL_REDIRECT=true
   DJANGO_SESSION_COOKIE_SECURE=true
   DJANGO_CSRF_COOKIE_SECURE=true
   DJANGO_HSTS_SECONDS=31536000
   ```
   Add HSTS only after HTTPS is proven; it is hard to walk back.
3. Change both demo passwords or delete the demo accounts.
4. Rotate the `DJANGO_SECRET_KEY` away from the development default.
5. Restrict the AI service at the proxy to the four public paths; do not expose `/docs`
   or the raw `:8001` port on a public host.
6. Keep `CORS_ALLOWED_ORIGINS` minimal. With the bundled same-origin proxy it can be
   empty.
7. Protect the `backups/` directory: archives contain the database, which includes
   password hashes and device API keys.
8. Enable host firewall rules for `80`/`443` only. Keep `8000`, `8001`, `5433` (local
   PostgreSQL) and `5432` (Compose) on loopback or the private network.
9. Review `docs/OPERATIONS.md` for the backup, restore and incident checklists.

---

## Post-deployment verification

Run these in order after any deployment change:

| Check | Command / URL | Expected |
|---|---|---|
| API discovery | `curl -fsS http://host:8080/` (proxied `/` is the SPA; use `:8000` or `/api/`) | JSON service document on `:8000` |
| Admin login | `http://host:8080/admin/` | Login page renders with CSS |
| API login | `POST /api/auth/login/` | `access`, `refresh`, `user` |
| AI health | `http://host:8080/health` | `{"status":"ok",...}` |
| AI artifacts | `http://host:8080/metrics` | 4 charts and 3 CSV URLs |
| Dashboard | `http://host:8080/` | Login page, no console errors |
| End-to-end | `verify-all.cmd` or `python scripts/acceptance.py --api ...` | 11 passed, 0 failed |
| Backup | `backup.cmd` | timestamped archive, checksums verified |
| Restore rehearsal | `restore.cmd` | staged extraction, checksums match |

The acceptance script is read-only by default. Use `--write` and `--predict` for a full
mutation and TensorFlow check.

---

## Known gaps

| Gap | Impact | Mitigation |
|---|---|---|
| Docker assets not executed here | Compose/API wiring could need small fixes | `docker compose config`, then `up --build` on a Docker host |
| Nginx/Caddy/systemd not executed here | Paths and permissions may need adjustment | `nginx -t` / `caddy validate` / `systemctl status` |
| No HTTPS certificate automation in the repo | Manual Certbot or Caddy DNS step | Follow the comments in the proxy examples |
| Single-host only | No horizontal scaling, shared cache or queue | Fine for the reference fleet; add a gateway and shared DB before scaling |
| Local PostgreSQL service must be running | API migrations fail if `postgresql-x64-18` is stopped | Start the service; keep `DB_ENGINE=sqlite` only as an emergency fallback |
| AI artifact size | Image rebuilds are large | Mount `models/` and `results/` as volumes if you retrain often |
