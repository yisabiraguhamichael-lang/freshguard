# FreshGuard Frontend

React 18 + TypeScript + Vite dashboard for the FreshGuard Smart Food Storage System.
It talks to the Django API on `:8000` for authentication, devices, inventory, telemetry,
analytics and the assistant, and to the FastAPI service on `:8001` for image
classification and AI benchmark insights.

The frontend is deliberately dependency-light: **no UI kit, no chart library, no state
library**. Everything is one design system in `src/styles.css`, plain `fetch`, and React
context. That keeps the production bundle small and the runtime usable on the reference
2-core / 8 GB machine.

---

## Contents

1. [Quick start](#quick-start)
2. [Scripts](#scripts)
3. [Configuration](#configuration)
4. [Routes](#routes)
5. [Project structure](#project-structure)
6. [Authentication flow](#authentication-flow)
7. [API client behaviour](#api-client-behaviour)
8. [Pages](#pages)
9. [Design system and accessibility](#design-system-and-accessibility)
10. [Performance](#performance)
11. [Deployment](#deployment)
12. [Troubleshooting](#troubleshooting)
13. [Limitations](#limitations)

---

## Quick start

Start the two Python services first (see the [root README](../README.md)):

| Service | Directory | Command | URL |
|---|---|---|---|
| Django API | `backend` | `python -m pipenv run python manage.py runserver 127.0.0.1:8000` | <http://127.0.0.1:8000> |
| AI service | `ai_service` | `python -m pipenv run python api.py` | <http://127.0.0.1:8001> |
| Frontend | `frontend` | `npm run dev` | <http://127.0.0.1:5173> |

On Windows, `start-all.cmd` in the repository root launches all three for you and waits
until Django and the AI health endpoint are ready. Then:

```powershell
cd "C:\Users\Mark\Desktop\full project\frontend"
npm install
npm run dev
```

Windows shortcut: `start-frontend.cmd` in the repository root (or `run.cmd` inside
`frontend\`) performs the same steps from `cmd.exe`, installing dependencies when
`node_modules` is missing.

Open <http://127.0.0.1:5173> and sign in:

| Role | Username | Password |
|---|---|---|
| Administrator | `admin` | `Admin12345!` |
| Customer | `demo` | `Demo12345!` |

The backend must allow the dashboard origin (it does by default for
`http://127.0.0.1:5173` and `http://localhost:5173`).

### Prerequisites

- Node.js 18+ (20 LTS recommended)
- npm 9+
- The Django API reachable — the dashboard cannot log in without it
- Optional: the AI service for the **AI Insights** page; without it, every other page
  still works and the AI page shows a clearly labelled unavailable state

---

## Scripts

Defined in `package.json`:

| Script | Command | Purpose |
|---|---|---|
| `npm start` | `vite` | Alias for `npm run dev` |
| `npm run dev` | `vite` | Development server with hot module replacement on `127.0.0.1:5173` |
| `npm run build` | `tsc --noEmit && vite build` | Type-check, then emit a production bundle to `dist/` |
| `npm run preview` | `vite preview` | Serve the built bundle on `127.0.0.1:4173` |
| `npm run typecheck` | `tsc --noEmit --pretty` | Types only, no output |

`npm run build` is the gate: it fails on any TypeScript error before bundling.

Verified on this machine:

| Artefact | Size | Gzip |
|---|---:|---:|
| `dist/assets/index-*.css` | 54.98 kB | 11.09 kB |
| `dist/assets/index-*.js` | 277.82 kB | 83.35 kB |
| Modules transformed | 60 | — |

The dev server is pinned with `strictPort: true` and `host: "127.0.0.1"` because Django's
default CORS allow-list contains exactly `localhost:5173` and `127.0.0.1:5173`. If you
change the port, update `CORS_ALLOWED_ORIGINS` too.

---

## Configuration

There is **no `.env` file** anywhere in this project. Vite exposes variables prefixed with
`VITE_` at compile time from the shell environment.

`src/config.ts`:

```ts
const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
// Dev uses Vite's /ai proxy; production builds fall back to :8001.
const aiBaseUrl = (import.meta.env.VITE_AI_BASE_URL ?? (import.meta.env.DEV ? "/ai" : "http://127.0.0.1:8001")).replace(/\/+$/, "");
```

| Variable | Default | Notes |
|---|---|---|
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Django API root, no trailing slash needed |
| `VITE_AI_BASE_URL` | `/ai` in dev, `http://127.0.0.1:8001` in a production build | In dev leave it **unset**: `/ai` is proxied to 8001 so health checks cannot land on Django. The client also rejects an accidental Django URL and falls back to the proxy. |

Because the values are **baked in at build time**, changing them requires a rebuild (or a
dev-server restart):

```powershell
$env:VITE_API_BASE_URL = "http://192.168.1.20:8000"
# Set this only when the AI service is not reachable via the same-origin /ai proxy:
$env:VITE_AI_BASE_URL  = "http://192.168.1.20:8001"
npm run build
```

For a LAN deployment you must also:

- add the dashboard origin to `CORS_ALLOWED_ORIGINS` on Django,
- add the backend hostname/IP to `DJANGO_ALLOWED_HOSTS`,
- bind Django to `0.0.0.0:8000` instead of `127.0.0.1`.

Trailing slashes are stripped defensively, so both `http://host:8000` and
`http://host:8000/` work.

---

## Routes

`src/App.tsx` defines the route table. Public routes render standalone; everything else is
wrapped in `ProtectedRoute` → `AppLayout`.

| Path | Component | Access | Purpose |
|---|---|---|---|
| `/login` | `LoginPage` | Public | Username-or-email sign-in |
| `/register` | `RegisterPage` | Public | Create a `CUSTOMER` account |
| `/reset-password` | `ResetPasswordPage` | Public | Demo-only self-service password reset (requires `DEBUG=True`) |
| `/` | `DashboardPage` | Authenticated | KPIs, expiring items, device health |
| `/inventory` | `InventoryPage` | Authenticated | Food CRUD, filters, expiry states |
| `/devices` | `DevicesPage` | Authenticated | Fridge registry, key rotation |
| `/sensors` | `SensorsPage` | Authenticated | Telemetry history, manual reading, 30 s polling |
| `/analytics` | `AnalyticsPage` | Authenticated | Role-scoped charts and breakdowns |
| `/assistant` | `ChatPage` | Authenticated | Full English-only assistant page; the floating widget opens the same conversation |
| `/ai-insights` | `AIInsightsPage` | Authenticated | Model health, benchmark tables, image upload |
| `/admin/users` | `AdminUsersPage` | **Admin only** | User directory |
| `*` | `NotFoundPage` | Authenticated | In-app 404 with a route back |

Guards:

- `ProtectedRoute` shows a full-page loader while the session is being verified, redirects
  to `/login` with the attempted path in router state when unauthenticated, and keeps the
  user on the page after a successful login.
- `AdminOnly` redirects non-admins to `/` without leaking the admin page.

---

## Project structure

```
frontend/
├── index.html                 HTML shell, theme colour, favicon link
├── vite.config.ts             port 5173, 127.0.0.1, strictPort, dist output
├── tsconfig.json              strict, noUnusedLocals/Parameters, ES2022
├── public/
│   └── favicon.svg
└── src/
    ├── main.tsx               React root, global styles
    ├── App.tsx                route table and providers
    ├── config.ts              compile-time API/AI base URLs
    ├── types.ts               shared API types mirroring DRF serializers
    ├── styles.css             full design system (tokens, layout, components)
    ├── vite-env.d.ts          Vite client typings
    ├── api/
    │   └── client.ts          typed fetch wrapper, JWT refresh, error normalisation
    ├── auth/
    │   ├── AuthContext.tsx    session state, login/register/logout, bootstrap
    │   └── ProtectedRoute.tsx route guards
    ├── chat/
    │   └── options.ts         shared languages, suggestions, greetings, persisted language
    ├── components/
    │   ├── AppLayout.tsx      sidebar, header, mobile navigation, widget mount
    │   ├── ChatWidget.tsx     floating assistant on every authenticated page
    │   ├── ProductStatus.tsx  topbar status pill with available/coming-soon panel
    │   ├── Icon.tsx           inline SVG icon set
    │   ├── ServiceStatus.tsx  backend/AI reachability indicator
    │   ├── ToastProvider.tsx  accessible transient notifications
    │   └── ui.tsx             Button, Card, Badge, Field, Modal, EmptyState, loader
    ├── hooks/
    │   └── useAsync.ts        loader state, refresh, error capture
    ├── pages/                 eleven application pages
    └── utils/
        ├── clipboard.ts       copy with fallback for non-secure contexts
        └── format.ts          dates, counts, freshness labels
```

---

## Authentication flow

1. **Login.** `api.auth.login(identifier, password)` posts to `/api/auth/login/`. The
   backend accepts a username **or** an email in the `username` field and returns
   `{ access, refresh, user }`.
2. **Storage.** Tokens and the user profile are written to `localStorage` under
   `freshguard.access`, `freshguard.refresh`, `freshguard.user`. A `freshguard:auth`
   custom event is dispatched so other tabs/components can react.
3. **Bootstrap.** On reload `AuthContext` calls `GET /api/auth/me/`. A `401` clears the
   session and returns the user to `/login`; a success refreshes the cached profile.
4. **Refresh.** On any `401`, the client refreshes once with `/api/auth/token/refresh/`.
   Rotation is enabled, so the new refresh token replaces the stored one. Concurrent
   failures share the same in-flight refresh promise rather than stampeding the endpoint.
   If refresh also fails, the session is cleared and the auth event fires.
5. **Register.** `POST /api/auth/register/` creates a `CUSTOMER`, then the app logs in
   automatically with the same credentials.
6. **Logout.** Clears all three keys and emits the auth event; route guards react
   immediately.

`AuthContext` exposes `{ user, initializing, login, register, logout, refreshUser }`.
`ProtectedRoute` renders a loader while `initializing` is true, so a hard refresh never
flashes the login page for an authenticated user.

### Security trade-off

JWTs in `localStorage` are simple and survive reloads, which suits a LAN dashboard. They
are readable by any script on the origin, so a deployment with third-party scripts should
move to httpOnly cookies with CSRF protection. The backend already supports the token
endpoints needed for either model.

---

## API client behaviour

`src/api/client.ts` is the single network boundary. Pages never call `fetch` directly.

- **Base URLs** come from `config.ts`; paths are relative (`/api/food/`).
- **Auth header** `Authorization: Bearer <access>` is attached to Django calls only.
- **AI calls** (`/health`, `/metrics`, `/predict`) are unauthenticated and target
  `VITE_AI_BASE_URL` (`/ai` in dev). Health polling uses a short backoff and stops after
  repeated failures, then retries on an interval, so a stopped AI service never floods
  the backend with 404s.
- **Errors.** DRF field errors (`{"field": ["msg"]}`) and `{"detail": "..."}` responses
  are flattened into one readable message by `ApiError`; pages surface it as an inline
  banner or toast instead of `[object Object]`.
- **Uploads.** `api.ai.predict(file)` sends `multipart/form-data` with the field name
  `file` and does not set `Content-Type` manually, so the browser supplies the boundary.
- **Image to inventory.** `api.food.storageGuide(name)` requests the suggested category,
  location and expiry; `api.food.createWithImage(payload, file)` posts the same payload as
  multipart with the photo in the `image` part. The saved item's `image_url` is rendered as
  a thumbnail in the inventory table.
- **Typed surface.** `api.auth`, `api.devices`, `api.food`, `api.sensors`, `api.chat`,
  `api.analytics`, `api.ai` each mirror the serializer contracts in `src/types.ts`. The
  prediction type carries both `top_predictions` (five) and `all_predictions` (all 36).

`useAsync(loader, deps)` centralises loading/error/data state. It ignores results from a
stale render, exposes `reload()`, and keeps previously loaded data visible during a
refresh instead of blanking the screen.

---

## Pages

| Page | What it does |
|---|---|
| **Login** | Username/email + password, inline validation, demo-account hint, "Forgot password?" link to the local reset page, redirect back to the attempted route |
| **Register** | Customer sign-up with password confirmation; logs in on success |
| **Reset password** | Local-demo reset by username/email and a new password (requires `DEBUG=True`); production needs tokenised email reset |
| **Dashboard** | KPI cards (devices online, fresh/expiring/expired items), expiry watchlist, quick actions |
| **Inventory** | Table + create/edit/delete modal, filters for device, category, storage location and freshness, search, expiry badges |
| **Devices** | Register/edit/delete fridges, online indicator, copyable device UID, API-key rotation with confirmation |
| **Sensors** | Per-device reading history, manual reading entry, 30-second polling while mounted, temperature/humidity/air-quality display |
| **Analytics** | Role-scoped totals, freshness mix, category and storage breakdowns rendered with CSS — no chart library |
| **Assistant** | Chat history, English-only answers (`en`), live inventory questions plus curated guides, optimistic pending bubble, graceful fallback when the backend degrades |
| **Floating widget** | On every authenticated page: launcher, unread badge, shared history, suggested prompts, copy answer, retry, focus handling, mobile bottom sheet |
| **Status panel** | Topbar **Status** pill: features working now and planned items, each with a one-line explanation |
| **AI Insights** | Service health, champion model, benchmark comparison table, chart links, CSV download cards, drag-and-drop image prediction with all 36 classes ranked (`Show top 5` / `Show all 36`), a storage/expiry suggestion panel and a **Save with photo** action |
| **Admin Users** | Admin-only directory with search/order, role and status badges |
| **404** | Friendly not-found state with a link back to the dashboard |

Admins see all devices and inventory; customers only ever see their own — enforced by the
backend, with the UI simply rendering what the API returns.

### Floating assistant

`ChatWidget` is mounted once in `AppLayout`, so the launcher is available on every
authenticated route, including `/assistant` itself. Both surfaces call the same endpoints
(`GET/POST /api/chat/`), so a question asked in one appears in the other.

- **History refresh.** The panel reloads `/api/chat/` every time it opens and merges the
  response by message id, so the widget never shows a stale conversation.
- **Optimistic send.** The user's question and a typing indicator appear immediately; on
  success the reply replaces the pending exchange and the draft is cleared.
- **Language.** English only (`en`). Both surfaces use the same default language and no
  language selector is shown.
- **Resilience.** Load and send failures render inline alerts with a retry action; the
  draft is preserved when a send fails.
- **Accessibility.** The panel is a labelled `role="dialog"` with an ARIA live log, the
  launcher exposes `aria-expanded`/`aria-controls`, focus moves to the composer on open,
  `Escape` closes the panel, outside clicks dismiss it, and focus returns to the launcher.
- **Announcement.** A one-time unread badge (`freshguard.chatWidget.seen`) draws attention
  on a first visit without nagging returning users.

Questions about the signed-in user's own inventory (fruits, categories, expiring items)
are answered from the live Django ORM and scoped by ownership. Sensor-reading
interpretation is still planned and is labelled as such in the in-app status panel.

---

## Design system and accessibility

Everything is hand-written CSS with custom properties in `src/styles.css`:

- **Tokens** for colour, spacing, radius, shadow and typography.
- **Layout** — fixed sidebar on desktop, collapsible drawer on mobile, sticky header.
- **Components** — cards, stat tiles, tables with horizontal scroll, badges, buttons,
  form fields, modals, empty states, loaders, toasts.
- **Floating assistant** — rounded bottom-right launcher with an unread badge, a 396 px
  panel on desktop, and a full-width bottom sheet under 560 px. It closes on `Escape` or
  an outside click, returns focus to the launcher, and respects `prefers-reduced-motion`.
- **Status panel** — the topbar pill opens a modal with a live/soon summary and two
  explicit lists; the body scroll locks while it is open.
- **Theming** — light palette with a teal `#0f766e` primary; `prefers-reduced-motion`
  disables non-essential animation.
- **Responsive** — single-column stacking under ~900 px, tables scroll rather than break.

Accessibility practices used:

- Semantic landmarks (`header`, `nav`, `main`) and one `h1` per page.
- Every form control has a `<label>`; errors are associated with their field.
- Modals trap focus, close on `Escape`, and restore focus on dismissal.
- Icon-only buttons carry `aria-label`; decorative icons are `aria-hidden`.
- Toasts are announced through an ARIA live region and auto-dismiss.
- Status is never conveyed by colour alone — badges include text.
- Visible focus outlines are preserved; contrast targets WCAG AA for body text.

---

## Performance

The machine budget is 2 vCPU / 8 GB, so the frontend avoids expensive work:

- No UI, chart, icon or state-management packages — 60 modules total.
- CSS-only charts and progress bars.
- Lists are loaded once per page and filtered in memory; the API is not polled except for
  the Sensors page (30 s) and explicit refreshes.
- `useAsync` keeps prior data during refresh to avoid layout thrash.
- No source maps in production, no runtime CSS-in-JS, no web fonts.
- The AI page lazy-loads nothing heavy: charts are served as PNG links by FastAPI, not
  rendered in the browser.

---

## Deployment

### Static build behind a web server

```powershell
cd frontend
$env:VITE_API_BASE_URL = "https://api.example.com"
$env:VITE_AI_BASE_URL  = "https://ai.example.com"
npm ci
npm run build
```

Upload `dist/` to Nginx, Caddy, IIS, GitHub Pages or any static host. The app uses
`BrowserRouter`, so the server must rewrite unknown paths to `index.html`:

**Nginx**

```nginx
server {
    listen 80;
    server_name dashboard.example.com;
    root /var/www/freshguard;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    location ~* \.(js|css|svg|png|woff2)$ {
        expires 1y;
        add_header Cache-Control "public, immutable";
    }
}
```

**Caddy**

```caddy
dashboard.example.com {
    root * /var/www/freshguard
    try_files {path} /index.html
    file_server
}
```

### Checklist

- [ ] `VITE_*` variables point at the public backend/AI URLs **before** building.
- [ ] Django `CORS_ALLOWED_ORIGINS` includes the dashboard origin exactly (scheme + host + port).
- [ ] Django `DJANGO_ALLOWED_HOSTS` includes the API hostname.
- [ ] `DJANGO_DEBUG=false` and a strong `DJANGO_SECRET_KEY` are set.
- [ ] HTTPS is terminated in front of both Django and the AI service.
- [ ] The AI service is restricted at the proxy if the host is public.
- [ ] SPA fallback rewrite is configured.
- [ ] Demo passwords are changed.

### Same-origin reverse proxy

If you serve the dashboard and API from one hostname, leave `VITE_API_BASE_URL` unset and
proxy the API paths, or set it to the public origin. A minimal split:

```nginx
location /api/ { proxy_pass http://127.0.0.1:8000; }
location /ai/  { proxy_pass http://127.0.0.1:8001/; }
```

If you change API paths, update `config.ts` and rebuild. The AI service derives
chart/table URLs from the request base URL, so it works correctly behind a proxy that
forwards `Host`.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Login says "Failed to fetch" / API unreachable | Django not running or wrong port | Start `runserver 127.0.0.1:8000`; check `VITE_API_BASE_URL` |
| Browser console shows a CORS error | Origin not allowed | Add the exact origin to `CORS_ALLOWED_ORIGINS` and restart Django |
| Login returns 401 | Wrong username/email or password, or inactive account | Use the demo accounts; check `is_active` in Django admin |
| Redirected to `/login` on every reload | Backend unreachable during `/api/auth/me/` | Start Django; stale tokens are cleared automatically |
| `npm run dev` exits with "Port 5173 is already in use" | Another Vite process is running | `Get-NetTCPConnection -LocalPort 5173` and stop the PID, or change the port and CORS together |
| Blank page after deploying to a static host | Missing SPA fallback | Add the `try_files`/rewrite rule |
| `/ai-insights` says the AI service is unavailable | FastAPI not running | Start `python -m pipenv run python api.py` on 8001 |
| Prediction returns 503 | Model artefacts missing | Run `train.py`; check `AI_MODEL_DIR` |
| CSV opens as a spreadsheet | Windows MIME registry | Already fixed in `api.py`; restart the AI service |
| Changes to `VITE_*` do nothing | Values are compile-time | Restart `npm run dev` or rebuild |
| Type errors on build | Strict TS (`noUnusedLocals`, `noUnusedParameters`) | Fix the reported symbol; do not disable the flags |
| `Cannot find module` after pulling | Dependencies out of date | `npm ci` |

---

## Limitations

- No offline/PWA caching: the dashboard needs both services reachable.
- No client-side pagination; lists load in full. Fine for the reference fleet, but add
  server pagination before scaling to thousands of rows.
- The session lives in `localStorage`; see the security trade-off above.
- No automated component/E2E test runner is included. Verification is `tsc --noEmit`,
  `vite build`, and the manual smoke path (login → inventory → devices → sensors →
  analytics → assistant → AI insights → admin, checking the floating launcher and status
  panel on each route with the console open).
- The assistant reads live inventory names/categories/expiry but does not interpret live
  sensor readings; that integration is listed as planned in the in-app status panel.
- The AI page is a thin, honest client: it reports the full 36-class benchmark as-is,
  shows all ranked classes for every upload, and labels weak results as `best_match` or
  `unknown` rather than presenting them as safety decisions.
