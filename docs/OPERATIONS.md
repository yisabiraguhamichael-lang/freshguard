# Operations runbook

This is the day-to-day guide for running FreshGuard: checks, backups, restores,
upgrades and incident handling. It assumes the Windows CMD deployment unless a section
says otherwise. Commands that were executed in this workspace are marked **verified**.

---

## Contents

1. [Service map](#service-map)
2. [Start, stop and status](#start-stop-and-status)
3. [Routine checks](#routine-checks)
4. [Backups](#backups)
5. [Restore](#restore)
6. [Upgrade procedure](#upgrade-procedure)
7. [Incident runbooks](#incident-runbooks)
8. [Security operations](#security-operations)
9. [Capacity and performance](#capacity-and-performance)
10. [Recovery targets and verification log](#recovery-targets-and-verification-log)

---

## Service map

| Component | Local URL | Process | Data |
|---|---|---|---|
| Django API | <http://127.0.0.1:8000> | `manage.py runserver` | `backend/db.sqlite3` |
| Django admin | <http://127.0.0.1:8000/admin/> | same process | users, devices, inventory |
| AI service | <http://127.0.0.1:8001> | `python api.py` / Uvicorn | `ai_service/models`, `ai_service/results` |
| Dashboard | <http://127.0.0.1:5173> | Vite dev server | browser `localStorage` |

Important paths:

```text
backend/db.sqlite3          live database (SQLite)
backend/media/              uploaded media, if enabled
backend/staticfiles/        collected admin/static assets
ai_service/models/          champion model, class names, metadata
ai_service/results/         benchmark report, charts and numeric CSVs
backups/                    backup archives and staging restores
```

---

## Start, stop and status

### Windows CMD (verified)

```bat
cd /d "C:\Users\Mark\Desktop\full project"
start-all.cmd
```

`start-all.cmd` opens one console per service. Each console runs in the foreground; closing
it or pressing `Ctrl+C` stops that service.

Status:

```bat
netstat -ano | findstr ":8000 :8001 :5173"
verify-all.cmd
```

Stop a single orphan process:

```bat
netstat -ano | findstr :8000
taskkill /PID <pid> /F
```

Do not stop the database mid-write if you can avoid it. The backup tool uses SQLite's
online backup API and is safe while the API is running; `taskkill /F` is not.

### Linux systemd

```bash
sudo systemctl status freshguard-backend freshguard-ai --no-pager
sudo systemctl restart freshguard-backend freshguard-ai
sudo journalctl -u freshguard-backend -f
```

### Docker Compose

```bash
docker compose ps
docker compose logs -f backend ai frontend
docker compose restart backend
```

---

## Routine checks

### Every start

```bat
verify-all.cmd
```

Expected: `11 passed, 0 failed, 3 skipped`. A failure names the service, endpoint and
response, so fix that layer before opening the dashboard.

### Daily

| Check | Command | Look for |
|---|---|---|
| Ports listening | `netstat -ano | findstr ":8000 :8001 :5173"` | one listener per port |
| API discovery | `curl http://127.0.0.1:8000/` | `"service": "Smart Food Storage System API"` |
| AI health | `curl http://127.0.0.1:8001/health` | `"status": "ok"` |
| Dashboard | open <http://127.0.0.1:5173> | login page, no console errors |
| Disk space | `Get-PSDrive C` | enough room for backups and logs |

### Weekly

- Run `verify-all.cmd --write` to exercise inventory create/delete and the assistant.
- Run `backup.cmd --keep 10` and keep one copy off the machine.
- Review `ai_service/results/` timestamps; regenerate only when retraining.
- Check for expiring device API keys or stale accounts in Django admin.

### Monthly

- Change or confirm operator passwords.
- Test a **staged** restore (`restore.cmd`) and compare a few record counts.
- Review logs for repeated `401`, `503`, CORS or `database is locked` messages.
- Re-run the backend and AI test suites after dependency updates.

---

## Backups

### What is captured

`backup.cmd` creates `backups/freshguard-backup-<UTC timestamp>[-label].zip` containing:

| Path | Why |
|---|---|
| `backend/db.sqlite3` | users, devices, inventory, telemetry, chat history |
| `ai_service/models/` | champion model, class names, metadata |
| `ai_service/results/` | benchmark JSON, Markdown, 300-DPI PNGs, numeric CSVs |
| `backend/media/` | uploads, only when the directory exists |

Also included:

- `freshguard-backup-manifest.json` with per-file size and SHA-256, host, timestamp,
  database integrity result and excluded paths.
- A compressed but self-describing archive that `restore.py` verifies before writing.

Not included: source code, `backend/dataset`, virtualenvs, `node_modules`, caches,
`backups/`. These are reproducible or intentionally excluded.

The database snapshot uses the SQLite **online backup API**, not a raw file copy, so the
API can keep running. The tool then runs `PRAGMA integrity_check` on the snapshot and
reopens the finished ZIP to verify it is readable.

### Commands

```bat
backup.cmd
backup.cmd --label before-upgrade
backup.cmd --out D:\FreshGuardBackups --keep 10
backup.cmd --json
```

Reference run in this workspace (**verified**):

```text
13 file(s), 19.5 MB uncompressed
archive 17.4 MB
2.9 s
```

### Policy

| Item | Recommendation |
|---|---|
| Frequency | Daily after data changes; always before an upgrade |
| Retention | Keep at least 7 daily and 4 weekly archives |
| Location | Different disk or machine from the live database |
| Encryption | Store archives in an encrypted volume or encrypted container |
| Access | Operators only; archives contain password hashes and device API keys |
| Restore test | Monthly, to a staging folder |

A simple rotation keeps the newest 10 archives in the default folder:

```bat
backup.cmd --keep 10
```

Copy the newest archive off the machine after each run. The archive is a normal ZIP, so
any file-copy tool works.

### Verify an archive without restoring

```bat
python -c "import zipfile; z=zipfile.ZipFile(r'backups\freshguard-backup-...zip'); print('bad:', z.testzip()); print(len(z.namelist()),'files')"
```

`restore.cmd` performs a stronger check: it recomputes every SHA-256 and refuses to write
anything if a single file differs from the manifest.

---

## Restore

### Safe staged restore (default)

```bat
restore.cmd
```

This takes the newest archive and extracts it to
`backups/restore-freshguard-backup-<timestamp>\`. Nothing live is changed. Inspect
`backend/db.sqlite3`, the model files and the reports, or point a temporary backend at
the staged database.

To restore a specific archive elsewhere:

```bat
restore.cmd --archive backups\freshguard-backup-20261115-131350.zip --into D:\FreshGuardRestore
```

If the staging folder is not empty, the tool refuses unless you add `--force`, which
deletes and recreates that folder.

### In-place restore

Use this only when you intend to replace live data.

1. Stop all three services (close their windows).
2. Confirm nothing is listening:

   ```bat
   netstat -ano | findstr ":8000 :8001 :5173"
   ```

3. Run:

   ```bat
   restore.cmd --archive backups\freshguard-backup-20261115-131350.zip --in-place --confirm
   ```

The tool:

- refuses to run if `8000`, `8001`, `5173` or `4173` is listening;
- takes an automatic `pre-restore` backup first (skip only with `--no-pre-backup`);
- only writes `backend/db.sqlite3`, `backend/media/`, `ai_service/models/` and
  `ai_service/results/`;
- writes each file to a temporary path, verifies its SHA-256, then atomically replaces
  the target;
- leaves source code untouched.

Add `--clean` to delete files that are not in the archive before extracting. Without it,
the restore overlays the archive and leaves extra files in place. Use `--clean` when you
want the data directories to match the backup exactly.

4. Apply migrations and start:

   ```bat
   cd backend
   python -m pipenv run python manage.py migrate
   cd ..
   start-all.cmd
   verify-all.cmd
   ```

### Emergency restore when the database is unreadable

If `backup.py` cannot snapshot the broken database, the automatic pre-restore backup
fails and the restore aborts. That is intentional. For an emergency recovery:

```bat
restore.cmd --archive <known-good>.zip --in-place --confirm --no-pre-backup
```

You lose the automatic safety copy of the broken state. Copy `backend\db.sqlite3` aside
manually first if there is any chance of forensic recovery.

### After any restore

| Check | Expected |
|---|---|
| `verify-all.cmd` | 11 passed, 0 failed |
| Login | `admin` / `Admin12345!` unless changed |
| Inventory count | matches the backup context |
| AI health | `status: ok`, champion model present |
| Downloads | `/metrics` CSV links still work |

---

## Upgrade procedure

1. Stop the services.
2. Back up:

   ```bat
   backup.cmd --label before-upgrade
   ```

3. Update dependencies:
   ```bat
   cd backend
   python -m pipenv sync --dev
   python -m pipenv run python manage.py migrate
   cd ..\ai_service
   python -m pipenv sync --dev
   cd ..\frontend
   npm ci
   ```
4. Rebuild the dashboard:
   ```bat
   npm run typecheck
   npm run build
   ```
5. Start:
   ```bat
   cd ..
   start-all.cmd
   ```
6. Verify:
   ```bat
   verify-all.cmd --write
   ```
7. If the upgrade fails, stop the services and restore the pre-upgrade archive in place.

For Docker, rebuild instead of syncing virtualenvs:

```bash
docker compose build --pull
docker compose up -d
docker compose exec backend python manage.py migrate
```

---

## Incident runbooks

### A service window closes immediately

| Layer | Look for | Fix |
|---|---|---|
| Backend | migration error, `database is locked`, port in use | fix the reported line; `netstat -ano | findstr :8000` |
| AI | `WinError 10048`, TensorFlow OOM | stop the old listener; keep one worker; free memory |
| Frontend | `Port 5173 is already in use` | stop the old Vite PID; retry |

Run each launcher in its own visible window so its error stays on screen.

### Port already in use

```bat
netstat -ano | findstr :8000
taskkill /PID <pid> /F
```

Repeat for `8001` and `5173`. Do not start a second copy "to be sure"; it will fail to
bind or split traffic unpredictably.

### Login returns 401

- The login field is `username`; the backend accepts a username **or** email.
- Demo accounts: `admin` / `Admin12345!`, `demo` / `Demo12345!`.
- Check `is_active` in Django admin.
- A restored database brings back the passwords from backup time.

### Browser shows a CORS error

The dashboard origin must match `CORS_ALLOWED_ORIGINS` exactly, including scheme, host
and port. `localhost:5173` and `127.0.0.1:5173` are different origins. Restart Django
after editing the setting.

With the same-origin proxy this should not occur, because the browser only talks to the
proxy.

### AI page says the service is unavailable

```bat
curl http://127.0.0.1:8001/health
```

- Connection refused: restart `start-backend.cmd`; it starts the AI service too. The AI Insights page retries with backoff (5s up to 80s) and the status light checks every 60s, backing off while offline.
- Port `8001` already in use: `api.py` clears its own stale process automatically; `start-ai.cmd` clears the port first.
- `status: degraded`: model artefacts are missing; run `train.py` or restore the models.
- `/metrics` 503: `benchmark_report.json` is missing; regenerate or restore results.

### Django logs `GET /health ... 404` every ~30 seconds

Django has no `/health` route, so this warning means a browser is sending the **AI**
health check to port 8000 instead of 8001. This is a frontend configuration issue,
not a missing Django feature.

- In development, leave `VITE_AI_BASE_URL` unset. `frontend/vite.config.ts` proxies
  `/ai` to `http://127.0.0.1:8001`, and `frontend/src/config.ts` defaults to that
  proxy. A value that points at the Django URL is rejected with a clear error.
- In production builds, an empty value is intentional: nginx/Caddy route `/health`
  on the same origin to 8001 (see `deploy/` configs).
- Two open dashboard tabs each poll every 60s, which can look like one request
  every ~30s. Confirm the actual Request URL in the browser Network tab: it must
  be `http://127.0.0.1:8001/health` or same-origin `/ai/health`.
- Verify the split directly: `curl http://127.0.0.1:8001/health` should be `200`,
  while `curl http://127.0.0.1:8000/health` legitimately returns `404`.

### AI service keeps going offline

`backend/manage.py` runs a supervisor thread for the AI child whenever Django starts
with `runserver`. The backend window logs each transition:

```
[FreshGuard] AI supervisor started; it restarts the service if it exits.
[FreshGuard][AI] STARTING pid=1234
[FreshGuard][AI] READY http://127.0.0.1:8001/health
[FreshGuard][AI] EXITED code=1; RESTARTING in 3s
```

- The supervisor never starts a duplicate: if a healthy AI already answers on 8001
  (for example one started with `start-ai.cmd`), it just watches that service.
- Retries use backoff from 3s up to 60s. A missing AI virtualenv is retried every 60s.
- A restart can be verified by killing the AI PID and watching the log show
  `EXITED`/`RESTARTING`, then confirming a new PID owns port 8001.
- Set `FRESHGUARD_AI_AUTOSTART=0` to disable supervision entirely (for external
  process managers such as systemd or Docker, which provide their own restart).
- Stopping the backend stops the supervisor and the AI child it owns.

### `/predict` returns 503 under memory pressure

TensorFlow could not load the champion model. `/health`, `/metrics` and `/results/`
continue to work because TensorFlow is imported lazily. Recover by:

1. Closing other memory-heavy applications.
2. Keeping the four TensorFlow thread variables at `1`.
3. Ensuring the page file is large enough on Windows.
4. Retrying `/predict`; the first success caches the model.

This is a capacity limitation, not a code failure.

### `database is locked`

- Two API processes are running, or a long transaction is open.
- Stop every extra `runserver`.
- SQLite waits 20 seconds before failing; a backup can briefly hold a read lock.
- Move to PostgreSQL for concurrent writers.

### Disk full

1. Prune old archives manually or use `backup.cmd --keep N`.
2. Clear `__pycache__`, `frontend/dist` and old staging folders.
3. Do not delete `backend/db.sqlite3` or `ai_service/models/` to reclaim space.
4. Move `backups/` to another disk (`backup.cmd --out D:\...`).

### Device API key leaked

1. Sign in as an admin.
2. Open **Devices**, select the fridge, rotate the key.
3. Re-flash or reconfigure the device with the new key.
4. Check recent telemetry for writes you do not recognise.

### Accidental inventory deletion

Restore to a staging folder, read the deleted row from the staged SQLite database, and
re-enter it through the UI. Prefer a targeted recovery over an in-place restore: an
in-place restore also reverts every change made after the backup.

---

## Security operations

- Rotate `DJANGO_SECRET_KEY` with a planned restart; all existing JWTs become invalid.
- Change demo passwords before any shared deployment.
- Keep device API keys out of screenshots, tickets and chat.
- Treat `backups/` as sensitive: it contains password hashes and device keys.
- Keep `DJANGO_DEBUG=false` outside local development; debug pages can expose settings.
- Use HTTPS before sending credentials over a network.
- Restrict the AI service to the four public paths at the proxy.
- Review admin accounts quarterly.

---

## Capacity and performance

Reference machine: 2 vCPU, 8 GB RAM, CPU-only Windows.

| Component | Typical behaviour |
|---|---|
| Django | starts in seconds; SQLite is enough for a demo fleet |
| AI startup | `/health` and `/metrics` are fast because TensorFlow is lazy |
| First `/predict` | 1–2 minutes on 2 cores; later predictions reuse the model |
| Frontend dev | Vite serves 60 modules; production bundle is about 278 kB JS |
| Backup | about 3 seconds for 19.5 MB of data on the reference machine |

Scaling notes:

- Move to PostgreSQL before adding concurrent writers or a second API instance.
- Keep one Uvicorn worker unless the host has spare RAM; each worker loads TensorFlow.
- Serve `dist/` from Nginx/Caddy, not `vite preview`, in production.
- Add pagination and proxy rate limits before exposing the app to the internet.

---

## Recovery targets and verification log

Suggested targets for the reference single-host deployment:

| Metric | Target |
|---|---|
| RPO (maximum data loss) | 24 hours with daily backups; better with a pre-change backup |
| RTO (time to restore) | under 15 minutes for a staged or in-place restore on the reference machine |
| Backup verification | every archive checksum-verified; monthly restore rehearsal |
| Acceptance | `verify-all.cmd` after every start, upgrade and restore |

Record each operational change:

| Date | Change | Backup archive | Verification | Operator |
|---|---|---|---|---|
| 2026-11-15 | Phase 4 deployment assets added | `freshguard-backup-20261115-131350.zip` | 11 passed, staged restore OK | — |

This table is a template; append rows as the installation evolves.

---

## Related documents

- [DEPLOYMENT.md](DEPLOYMENT.md) — deployment shapes, proxy configs, Compose, hardening.
- [API.md](API.md) — endpoint contracts.
- [AI.md](AI.md) — benchmark methodology and retraining.
- [HARDWARE.md](HARDWARE.md) — ESP32 provisioning and key rotation.
- [../README.md](../README.md) — overview and quick start.
                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               