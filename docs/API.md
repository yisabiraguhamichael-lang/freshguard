# API Reference

Complete contract for the FreshGuard Django REST API and the FastAPI inference service.

- **Django API:** `http://127.0.0.1:8000`
- **AI service:** `http://127.0.0.1:8001`
- **OpenAPI UI (AI):** `http://127.0.0.1:8001/docs`
- **Django admin:** `http://127.0.0.1:8000/admin/`

All timestamps are UTC ISO 8601 (`YYYY-MM-DDTHH:MM:SSZ`). Dates are `YYYY-MM-DD`.
Request and response bodies are JSON unless stated otherwise.

---

## 1. Authentication and roles

### Roles

| Role | Determination | Visibility |
|---|---|---|
| `ADMIN` | `role == "ADMIN"` **or** `is_staff` **or** `is_superuser` | Whole fleet, all users, admin-only endpoints |
| `CUSTOMER` | Any other authenticated active user | Only devices/food/telemetry they own |

Public registration always creates `CUSTOMER`. Create administrators with
`createsuperuser` or the Django admin site.

All Django endpoints except `register/` and `login/` require a bearer access token:

```http
Authorization: Bearer <access-token>
```

The sensor-write endpoint additionally accepts a device key:

```http
X-Device-API-Key: <device-api-key>
```

### Shared user object

```json
{
  "id": 2,
  "username": "demo",
  "email": "demo@freshguard.local",
  "first_name": "Jean",
  "last_name": "Mugisha",
  "display_name": "Jean Mugisha",
  "role": "CUSTOMER",
  "is_admin": false,
  "is_active": true,
  "date_joined": "2026-11-14T12:00:00Z",
  "last_login": "2026-11-14T13:00:00Z"
}
```

`display_name` falls back to the username when both names are blank. `is_admin` is a
read-only convenience mirror of the role check.

---

## 2. Authentication endpoints

### `POST /api/auth/register/` — public

Creates a customer account. Passwords are validated by Django's configured validators
(length, common password, numeric-only, similarity to user attributes).

Request:

```json
{
  "username": "alice",
  "email": "alice@example.com",
  "first_name": "Alice",
  "last_name": "Mukamana",
  "password": "A-strong-passphrase-42",
  "password_confirm": "A-strong-passphrase-42"
}
```

Rules:

- `username` is unique case-insensitively.
- `email` is normalised to lowercase and unique case-insensitively.
- `password` and `password_confirm` must match.
- Any `role` sent by the client is ignored; the account is always `CUSTOMER`.

Response `201 Created`: the shared user object.

Typical errors:

```json
{ "username": ["This username is already in use."] }
{ "password_confirm": ["Passwords do not match."] }
{ "password": ["This password is too common."] }
```

### `POST /api/auth/login/` — public

Accepts either a username or an email address in the `username` field.

Request:

```json
{
  "username": "admin",
  "password": "Admin12345!"
}
```

Response `200 OK`:

```json
{
  "access": "<jwt>",
  "refresh": "<jwt>",
  "user": { "...": "shared user object" }
}
```

The JWT payload includes `role`, `username`, `email` and `display_name` claims in
addition to the standard SimpleJWT claims.

Errors: `401 {"detail": "No active account found with the given credentials"}`.

### `POST /api/auth/password-reset/` — public (local demo only)

Gives the login page a working **Forgot password?** flow without an email provider. It is
available **only while `DEBUG=True`**; with `DEBUG=False` it returns
`503 {"detail": "Self-service password reset is not enabled in this deployment. ..."}`.

```json
{
  "identifier": "demo",
  "new_password": "A-new-strong-passphrase-43"
}
```

`identifier` accepts a username or email (case-insensitive). Django's password validators
are applied to `new_password`; failures return
`400 {"new_password": ["..."]}`. To avoid account enumeration, a successful response is
deliberately generic:

```json
{ "detail": "If that account exists, its password has been updated. You can now sign in with the new password." }
```

A real deployment must use Django's tokenised email reset flow instead.

### `POST /api/auth/token/refresh/` — public

Request:

```json
{ "refresh": "<refresh-token>" }
```

Response `200 OK`:

```json
{ "access": "<new-access-token>", "refresh": "<new-refresh-token>" }
```

Refresh-token rotation is enabled. The frontend stores the rotated refresh token when
the response includes one. An invalid or expired refresh token returns `401`.

### `GET /api/auth/me/` — JWT

Returns the shared user object for the current token.

### `GET /api/auth/users/` — admin JWT

Lists every account, newest first.

Query parameters:

| Parameter | Example | Notes |
|---|---|---|
| `search` | `?search=alice` | Matches username, email, first name, last name |
| `ordering` | `?ordering=username` | `date_joined`, `username`, `email`, `role`, `last_login`; prefix `-` for descending |

Response: a plain JSON array of user objects. There is no pagination envelope.

Errors: `403 {"detail": "Administrator privileges are required for this action."}`.

---

## 3. Devices

### Device object

```json
{
  "id": 1,
  "device_uid": "FRIDGE-001",
  "name": "Kitchen fridge",
  "owner": 2,
  "owner_username": "demo",
  "api_key": "3f9c...64-characters",
  "is_online": true,
  "created_at": "2026-11-14T12:00:00Z"
}
```

- `device_uid` is trimmed and upper-cased. It is unique case-insensitively across the fleet.
- `api_key` is generated server-side and is returned so the owner can provision firmware.
- `is_online` becomes `true` the first time a sensor reading is accepted for the device.
  There is no background offline timer; a device is marked offline only when explicitly
  reset in the database or by the admin site.
- Creating a device ignores any client-supplied `owner`; the authenticated user becomes
  the owner.

### `GET /api/devices/` — JWT

Returns a plain array of devices. Customers see only their own; administrators see all.

| Parameter | Example | Notes |
|---|---|---|
| `search` | `?search=kitchen` | UID, name, owner username, owner email |
| `ordering` | `?ordering=name` | `created_at`, `name`, `device_uid`, `is_online`; default `-created_at` |

### `POST /api/devices/` — JWT

```json
{ "device_uid": "FRIDGE-004", "name": "Utility fridge" }
```

Response `201 Created`: the device object.

Errors:

```json
{ "device_uid": ["This device UID is already registered."] }
{ "name": ["Device name is required."] }
```

### `GET /api/devices/{id}/` — JWT

Returns one device. Customers cannot read another owner's device (`403`/`404`).

### `PATCH /api/devices/{id}/` — JWT

Accepts `name` and/or `device_uid`. Existing telemetry and food stay attached.

### `DELETE /api/devices/{id}/` — JWT

Deletes the device and cascades to its food items and sensor readings. Returns `204`.

### `POST /api/devices/{id}/rotate-key/` — JWT

Invalidates the old hardware key immediately.

```json
{
  "id": 1,
  "device_uid": "FRIDGE-001",
  "api_key": "<new-key>",
  "detail": "API key rotated. Update the device firmware now."
}
```

Re-flash or update the device's stored key after rotation; the old key receives `401`.

### `GET /api/devices/summary/` — admin JWT

```json
{
  "total_devices": 3,
  "online_devices": 3,
  "offline_devices": 0
}
```

The dashboard does not require this endpoint; it computes counts from the device list so
customers can see their own totals.

---

## 4. Food inventory

### Food object

```json
{
  "id": 7,
  "device": 1,
  "device_name": "Kitchen fridge",
  "device_uid": "FRIDGE-001",
  "added_by": 2,
  "added_by_username": "demo",
  "name": "Greek yoghurt",
  "category": "Dairy",
  "quantity": 2,
  "expiry_date": "2026-11-20",
  "storage_location": "Fridge",
  "image": "/media/food_images/2026/11/14/apple_photo.jpg",
  "image_url": "http://127.0.0.1:8000/media/food_images/2026/11/14/apple_photo.jpg",
  "freshness_status": "fresh",
  "days_until_expiry": 6,
  "added_at": "2026-11-14T12:00:00Z"
}
```

Computed fields (read-only):

| Field | Definition |
|---|---|
| `days_until_expiry` | Calendar days from today; negative means overdue |
| `freshness_status` | `expired` (< 0), `expiring_soon` (0–3), `fresh` (> 3) |

`storage_location` is one of `Fridge`, `Freezer`, `Pantry`. `image` is the stored media
path (nullable); `image_url` is its absolute URL resolved from the request. `image_url`
is `null` when no photo was saved. In local `DEBUG=True` mode Django serves `/media/`
directly; production must serve that prefix from the web server.

### `GET /api/food/` — JWT

Returns a plain array. Customers are restricted to devices they own.

| Parameter | Example | Behaviour |
|---|---|---|
| `device` | `?device=1` | Exact device ID; invalid numbers return an empty list |
| `category` | `?category=Dairy` | Case-insensitive exact match |
| `storage_location` | `?storage_location=Freezer` | Case-insensitive exact match |
| `status` | `?status=expiring` | `expired`, `expiring`/`expiring_soon`, `fresh` |
| `freshness` | `?freshness=fresh` | Alias for `status` |
| `search` | `?search=spinach` | Name, category, device name, device UID |
| `ordering` | `?ordering=expiry_date` | `added_at`, `expiry_date`, `name`, `quantity`, `category`; default `expiry_date` |

Status boundaries are inclusive: an item expiring today is `expiring_soon`.

### `POST /api/food/` — JWT

```json
{
  "device": 1,
  "name": "Baby spinach",
  "category": "Vegetables",
  "quantity": 1,
  "expiry_date": "2026-11-16",
  "storage_location": "Fridge"
}
```

- `added_by` is set from the token and cannot be supplied.
- `category` is trimmed; blank becomes `Uncategorized`.
- `quantity` must be an integer from 1 to 10,000.
- The device must belong to the caller unless the caller is an administrator.
- Duplicate names on the same device are allowed (each row is a separate batch).
- An optional `image` file can be attached. Send `Content-Type: multipart/form-data`
  with the scalar fields as form fields and the photo in the `image` part. JSON bodies
  still work when no photo is supplied.

Multipart example (the AI Insights page uses this after identifying an upload):

```http
POST /api/food/
Authorization: Bearer <access-token>
Content-Type: multipart/form-data; boundary=...

--...
Content-Disposition: form-data; name="device"

1
--...
Content-Disposition: form-data; name="name"

apple
--...
Content-Disposition: form-data; name="category"

Fruit
--...
Content-Disposition: form-data; name="quantity"

1
--...
Content-Disposition: form-data; name="expiry_date"

2026-12-20
--...
Content-Disposition: form-data; name="storage_location"

Fridge
--...
Content-Disposition: form-data; name="image"; filename="apple.jpg"
Content-Type: image/jpeg

<binary photo>
--...--
```

Response `201 Created`: the food object, including `image` and absolute `image_url`.
The file is stored under `media/food-images/`; an optional `suggested_expiry_date` from
the storage guide can be used as `expiry_date`.

### `GET /api/food/{id}/` — JWT

Returns one item if the caller owns its device (or is an administrator).

### `PATCH /api/food/{id}/` — JWT

Partial update with the same fields as create. `added_by` and computed fields are read-only.

### `DELETE /api/food/{id}/` — JWT

Returns `204`. Sensor history and other inventory are unaffected.

### `GET /api/food/storage-guide/` — JWT

Suggested storage location and expiry date for a recognised food name. The AI Insights
screen calls this after identification so the user can save the photo and an estimated
expiry date to inventory in one step. All 36 trained foods are covered.

```http
GET /api/food/storage-guide/?food=apple
Authorization: Bearer <access-token>
```

Response `200 OK`:

```json
{
  "food": "apple",
  "category": "Fruit",
  "storage_location": "Fridge",
  "shelf_life_days": 30,
  "suggested_expiry_date": "2026-12-26",
  "tip": "Keep in the crisper drawer, away from leafy greens.",
  "disclaimer": "General estimate only. Check the food and its label before use."
}
```

The date is calculated from the server's local date plus `shelf_life_days`, so it changes
daily. Errors: `400 {"detail": "Provide a food name with ?food=<name>."}` and
`404 {"detail": "No storage guide is available for that food.", "food": "<name>"}`.
Names are matched case-insensitively after trimming; these are general estimates, not
food-safety guarantees.

---

## 5. Sensor telemetry

### Sensor object

```json
{
  "id": 42,
  "device": 1,
  "device_name": "Kitchen fridge",
  "device_uid": "FRIDGE-001",
  "temperature": "4.20",
  "humidity": "61.50",
  "air_quality": "380.00",
  "timestamp": "2026-11-14T13:00:00Z"
}
```

Decimal fields are serialised as strings by DRF. Treat them as numbers in clients
(the dashboard does `Number(value)`).

Validation ranges:

| Field | Range | Required |
|---|---|---|
| `temperature` | −50 to 100 °C | Yes |
| `humidity` | 0 to 100 % | Yes |
| `air_quality` | 0 to 10,000 | No; `null` allowed |
| `timestamp` | Any valid datetime | No; defaults to now |

### `GET /api/sensors/` — JWT or device key

Returns a plain array, newest first by default.

| Parameter | Example | Notes |
|---|---|---|
| `device` | `?device=1` | Exact device ID |
| `ordering` | `?ordering=-timestamp` | `timestamp`, `temperature`, `humidity`, `air_quality` |

Customers only see readings from devices they own.

### `POST /api/sensors/` — JWT or device key

**Dashboard / JWT write.** `device` is required and must belong to the caller.

```http
POST /api/sensors/
Authorization: Bearer <access-token>
Content-Type: application/json

{
  "device": 1,
  "temperature": 4.2,
  "humidity": 61.5,
  "air_quality": 380
}
```

**ESP32 / device-key write.** `device` is optional; the server pins the write to the
device that owns the key. If `device` is supplied and does not match the key, the request
is rejected with `400`.

```http
POST /api/sensors/
X-Device-API-Key: <device-api-key>
Content-Type: application/json

{
  "temperature": 4.2,
  "humidity": 61.5,
  "air_quality": 380
}
```

Response `201 Created`: the sensor object. The device is marked online.

Errors:

```json
{ "temperature": ["Temperature must be between -50 and 100 Celsius."] }
{ "humidity": ["Humidity must be between 0 and 100 percent."] }
{ "air_quality": ["Air quality must be between 0 and 10000."] }
{ "device": ["The payload device does not match the API key."] }
{ "device": ["A device ID is required when using JWT authentication."] }
{ "detail": "Invalid device API key." }
```

### `GET /api/sensors/latest/` — JWT or device key

Returns the newest reading visible to the caller, or `null` when none exist.

```powershell
# Admin/customer with a JWT
curl.exe -H "Authorization: Bearer $env:ACCESS" "http://127.0.0.1:8000/api/sensors/latest/?device=1"

# ESP32
curl.exe -H "X-Device-API-Key: $env:DEVICE_KEY" "http://127.0.0.1:8000/api/sensors/latest/"
```

---

## 6. Chat assistant

### Chat object

```json
{
  "id": 12,
  "user": 2,
  "username": "demo",
  "user_message": "How long can I keep cooked rice?",
  "bot_response": "Cooked rice should be refrigerated within one hour ...",
  "language": "en",
  "timestamp": "2026-11-14T13:05:00Z"
}
```

### `GET /api/chat/` — JWT

Returns the caller's history, newest first. Other users' chats are never visible.

### `POST /api/chat/` — JWT

```json
{
  "message": "How long can I keep cooked rice in the fridge?",
  "language": "en"
}
```

| Field | Rules |
|---|---|
| `message` | Required, trimmed, 1–500 characters |
| `language` | `en`, `fr`, `rw`, `sw`; defaults to `en` |

Response `201 Created`: the persisted chat object.

The assistant routes each question in this order:

1. A leading greeting ("hello", "hi", "good morning") gets an instant personal reply that
   greets the signed-in user by username, for example *"Welcome demo as user."* Anonymous
   callers get *"Welcome to FreshGuard."* Any question after the greeting is still answered.
   No Wikipedia or translation call is made for a greeting on its own.
2. Questions about **FreshGuard itself** ("what is FreshGuard", "what can you do", "how do
   I scan/add food", "connect a device", "reset my password") are answered from a curated
   product guide. These take priority over inventory lookups so app instructions are not
   mistaken for a stock request.
3. If the question asks about **the caller's own inventory** ("show me the food in my
   fridge", "what fruits do I have", "what categories do I have", "what is expiring"),
   it answers from the live Django ORM. Results are scoped to `device__owner`; admins get
   a clearly labelled fleet-wide view. No Wikipedia or translation call is needed.
4. If the question names a recognised food (for example rice, milk, chicken), it returns
   that food's curated storage guide. A Wikipedia summary is appended when the lookup
   succeeds; a network failure simply omits it.
5. Otherwise it matches a curated topic guide: fridge temperature, leftovers, power cuts,
   freezing, defrosting, vegetables, cleaning or spoilage.
6. Otherwise it returns a short, friendly explanation of what it can help with plus a safe
   storage baseline. It never presents an unrelated encyclopedia article as an answer.

Non-English questions are translated to English before routing and the answer is translated
back. If the translation provider fails, the English answer is returned rather than an
error. Unexpected internal failures return `503`.

For example, `POST /api/chat/` with `{"message": "What temperature should my fridge be?", "language": "en"}`
returns a response whose `bot_response` begins: *"Set the fridge to 1-4 Celsius (34-40
Fahrenheit) and use a fridge thermometer…"* — no Wikipedia request is made because no food
is named.

---

## 7. Analytics

### `GET /api/analytics/summary/` — JWT

Role-scoped KPIs. Customers see their own devices; administrators see the whole fleet
unless narrowed with `?device=<id>`.

```json
{
  "scope": "customer",
  "total_devices": 2,
  "online_devices": 2,
  "total_food_items": 10,
  "fresh_items": 6,
  "expiring_soon_items": 3,
  "expired_items": 1,
  "latest_sensor": { "...": "sensor object or null" }
}
```

Administrators also receive:

```json
{
  "users": {
    "total": 2,
    "admins": 1,
    "customers": 1
  }
}
```

`scope` is `"admin"` or `"customer"`. Invalid `device` values return
`400 {"device": ["Device must be a numeric ID."]}`.

---

## 8. AI service

The AI service has no authentication and allows all origins. It exposes no private data,
but restrict it at the reverse proxy if it is publicly reachable.

### `GET /health`

```json
{
  "status": "ok",
  "ready": true,
  "phase": "warming_up",
  "detail": "TensorFlow will load on the first /predict request.",
  "model_artifact_present": true,
  "class_names_present": true,
  "benchmark_report_present": true,
  "model_loaded": false,
  "champion_model": "MobileNetV2",
  "version": "1.0.0"
}
```

`status` is `"ok"` only when both the model and class names are present; otherwise
`"degraded"`. `ready` mirrors that artefact check; `phase` is `"serving"` once the model
is cached and `"warming_up"` before the first prediction; `detail` explains the state and
is empty once serving. `/health` never loads TensorFlow, so it stays fast on small machines. The
TensorFlow dependency is imported lazily on the first `/predict`, which means `/health`,
`/metrics` and `/results/` remain available even when the host is too memory-constrained
to load the model.

### `POST /predict`

Multipart form upload with the file field named `file`.

```powershell
curl.exe -X POST "http://127.0.0.1:8001/predict" `
  -F "file=@C:\images\apple.jpg"
```

Rules:

| Rule | Value |
|---|---|
| Allowed content types | `image/jpeg`, `image/jpg`, `image/png`, `image/webp`, `image/bmp` |
| Maximum file size | 10 MB |
| Maximum decoded pixels | 40,000,000 |
| Channels | Converted to RGB; EXIF orientation is applied |
| Resize | Champion input size (128 × 128 for the current model) |

Response `200 OK`:

```json
{
  "food": "carrot",
  "confidence": 0.999946,
  "champion_model": "MobileNetV2",
  "image_size": 128,
  "top_predictions": [
    { "food": "carrot", "confidence": 0.999946 },
    { "food": "sweetpotato", "confidence": 0.000053 },
    { "food": "raddish", "confidence": 0.000001 },
    { "food": "chilli pepper", "confidence": 0.0 },
    { "food": "soy beans", "confidence": 0.0 }
  ],
  "all_predictions": [
    { "food": "carrot", "confidence": 0.999946 },
    { "food": "sweetpotato", "confidence": 0.000053 },
    "... 34 more trained classes, lowest score last ..."
  ],
  "known": true,
  "decision": "known",
  "confidence_threshold": 0.95,
  "margin_threshold": 0.2,
  "min_match_confidence": 0.5,
  "min_match_margin": 0.01,
  "message": "Best match: carrot (100.0% confidence, 100.0 points ahead of sweetpotato). The model is fairly sure this is a trained food class — confirm before adding it."
}
```

`top_predictions` keeps the compact five-item summary. `all_predictions` contains **every
one of the 36 trained classes**, ranked from highest to lowest confidence, so the upload
screen can show what the model saw across the whole dataset and not just the winner.
`food` is **always** the highest-scoring class name — the service no longer hides the
name behind `"unknown"`. `decision` is honest about reliability:

| Decision | Meaning |
|---|---|
| `known` | Top score ≥ `confidence_threshold` **and** lead over runner-up ≥ `margin_threshold` |
| `best_match` | Weak but usable score; the closest trained class is shown with a warning |
| `unknown` | Near-uniform scores; no trustworthy identification is possible |

The thresholds were calibrated from 357 held-out images of this dataset (two unreadable
orange files were excluded), not guessed: top-1 confidence ranged 0.237–1.000 (median
1.000), correct predictions had median 1.000 vs 0.868 for wrong ones. The shipped `known`
rule is 93.1% accurate over 73.1% of images; a tighter `0.98 / 0.10` rule would reach
94.2% but cover only 68.1%. Weaker scores become `best_match` or `unknown`. The full sweep is in
`ai_service/results/calibration_probe.json`. These values are overridable with
`AI_CONFIDENCE_THRESHOLD`, `AI_MARGIN_THRESHOLD`, `AI_MIN_MATCH_CONFIDENCE` and
`AI_MIN_MATCH_MARGIN`.

### `GET /classes`

```json
{
  "classes": ["apple", "banana", "..."],
  "count": 36,
  "confidence_threshold": 0.95,
  "margin_threshold": 0.2,
  "min_match_confidence": 0.5
}
```

Lists the trained labels and the live decision thresholds used by `/predict`. Requires no
authentication and does not load TensorFlow.

Errors:

| Status | Meaning |
|---|---|
| `400` | Empty file, invalid image, or unsupported channel layout |
| `413` | File larger than 10 MB or pixel dimensions too large |
| `415` | Content type outside the allow-list |
| `503` | Model artefacts missing, or TensorFlow could not be loaded (for example, not enough free memory) |

### `GET /metrics`

Returns the full benchmark report, champion metadata and absolute URLs.

```json
{
  "report": { "...": "benchmark_report.json" },
  "champion": { "...": "champion_metadata.json" },
  "charts": {
    "model_comparison": "http://127.0.0.1:8001/results/model_comparison.png",
    "training_history": "http://127.0.0.1:8001/results/training_history.png",
    "confusion_matrix": "http://127.0.0.1:8001/results/confusion_matrix.png",
    "roc_auc_curves": "http://127.0.0.1:8001/results/roc_auc_curves.png"
  },
  "tables": {
    "model_comparison_csv": "http://127.0.0.1:8001/results/model_comparison.csv",
    "confusion_matrix_csv": "http://127.0.0.1:8001/results/confusion_matrix.csv",
    "per_class_metrics_csv": "http://127.0.0.1:8001/results/per_class_metrics.csv"
  }
}
```

Only tables that exist on disk appear in `tables`. URLs are derived from the request base
URL, so they remain correct behind a reverse proxy that forwards the `Host` header.

Errors: `503` when `benchmark_report.json` is missing, `500` when it is unreadable.

### `GET /results/{filename}`

Static files from `ai_service/results/`: four PNG charts, three CSVs, the JSON report and
the Markdown report. CSV responses use `text/csv` on every platform, including Windows.

### `GET /docs` and `GET /openapi.json`

Interactive Swagger UI and the generated OpenAPI schema.

---

## 9. Cross-cutting behaviour

### Error envelope

DRF returns field-keyed arrays for validation failures and a `detail` string for
permission/authentication failures:

```json
{ "name": ["Food name is required."] }
{ "detail": "You do not have permission to access this resource." }
```

The frontend flattens these into readable toasts and inline banners.

### Status codes used

| Code | Meaning |
|---|---|
| `200` | Successful read, update or action |
| `201` | Resource created |
| `204` | Resource deleted |
| `400` | Validation failure |
| `401` | Missing, invalid or expired credentials |
| `403` | Authenticated but not permitted |
| `404` | Not found or outside the caller's scope |
| `413` | AI upload too large |
| `415` | AI upload content type unsupported |
| `503` | AI artefacts or chat dependency unavailable |

### Pagination

None of the list endpoints are paginated; they return plain arrays. The frontend filters
and orders already-loaded lists in memory for responsiveness. If the dataset grows, add
DRF pagination deliberately and update the client contract.

### CORS

Django allows `http://localhost:5173` and `http://127.0.0.1:5173` by default. Add every
dashboard origin you use, especially when opening the UI via a LAN IP:

```powershell
$env:CORS_ALLOWED_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173,http://192.168.1.20:5173"
python -m pipenv run python manage.py runserver 0.0.0.0:8000
```

Also add the backend host to `DJANGO_ALLOWED_HOSTS`.

### Rate limiting

No application-level throttling is enabled. On a LAN this is acceptable; for public
deployments add DRF throttling or a reverse-proxy limit, particularly on
`POST /api/auth/login/` and `POST /predict`.

### API versioning

Routes are unversioned and stable for this project release (`1.0.0`). The AI service
reports its version in `/health` and in the OpenAPI schema.
