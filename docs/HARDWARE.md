# Hardware Integration Guide

This document covers the physical side of FreshGuard: a reference ESP32 fridge
controller, wiring, firmware, provisioning, calibration, field operations and the
constraints imposed by the reference 2-core/8 GB host.

> **Status:** the backend contract, device-key authentication and telemetry path are
> implemented and tested. The sketch below is a complete reference firmware for an
> ESP32-class board. It has **not** been validated on a physical unit in this workspace;
> compile it for your board and bench-test it before installing it in a fridge.

---

## 1. Reference bill of materials

| Part | Suggested model | Purpose | Notes |
|---|---|---|---|
| MCU board | ESP32 DevKit v1 / ESP32-WROOM-32 | Wi-Fi + HTTP client | 3.3 V logic, 5 V input |
| Temperature/humidity | DHT22 (AM2302) | Fridge air temperature and humidity | Cheap, ±0.5 °C, ±2–5 % RH |
| Temperature alternative | DS18B20 waterproof probe | Freezer or wet environments | −55 to +125 °C; needs 4.7 kΩ pull-up |
| Air quality | MQ-135 module | Optional air-quality index | Needs 5 V heater and burn-in |
| Power | 5 V / 2 A regulated supply | Board + sensors | Common ground is mandatory |
| Passives | 10 kΩ resistor, 10 kΩ + 20 kΩ divider | DHT pull-up, MQ-135 level shift | See wiring |
| Enclosure | Vented plastic box | Protection | Do not seal the DHT or MQ-135 in airtight epoxy |
| Cable | Dupont / JST leads | Connections | Keep sensor leads short |

**Freezer builds:** DHT22 is rated to −40 °C but condensation and frost can degrade it.
Use a waterproof DS18B20 for freezer temperature and omit humidity, or send a humidity
value only when the sensor is reliable. The API requires humidity, so send a conservative
placeholder only if your installation genuinely cannot measure it; do not fabricate
safety-relevant data.

---

## 2. Wiring

### DHT22 (GPIO 4)

| DHT22 pin | ESP32 |
|---|---|
| VCC (pin 1) | 3.3 V |
| DATA (pin 2) | GPIO 4 |
| NC (pin 3) | — |
| GND (pin 4) | GND |

Add a **10 kΩ pull-up from DATA to 3.3 V**. Many breakout boards include it; bare sensors
do not. Do not power the DHT22 from 5 V if its data line drives a 3.3 V GPIO.

### MQ-135 (GPIO 34, optional)

| MQ-135 pin | Connection |
|---|---|
| VCC | 5 V |
| GND | GND |
| AOUT | 10 kΩ series → GPIO 34, 20 kΩ from GPIO 34 to GND |

The divider converts a possible 5 V output to about 3.3 V. GPIO 34 is an **ADC1** input,
which keeps working while Wi-Fi is active. Avoid ADC2 pins (`GPIO 0/2/4/12–15/25–27`) for
analog reads on ESP32.

The MQ-135 heater draws roughly 150 mA. Power it from the 5 V rail, not the board's 3.3 V
regulator.

### DS18B20 alternative (GPIO 15)

| DS18B20 wire | ESP32 |
|---|---|
| VDD (red) | 3.3 V |
| DATA (yellow) | GPIO 15 |
| GND (black) | GND |

Add a **4.7 kΩ pull-up from DATA to 3.3 V**. Use the OneWire + DallasTemperature libraries
and send the measured temperature; humidity must still come from another sensor or a
documented fixed value for a freezer installation.

### Power and grounding

- Feed the board from a regulated **5 V / 2 A** supply. A weak USB charger causes brownouts
  when Wi-Fi transmits.
- Connect all grounds together: supply, ESP32, DHT22, MQ-135.
- Add a 470 µF–1000 µF electrolytic capacitor across 5 V/GND near the board if resets occur.
- Keep mains wiring physically separated from low-voltage wiring. If you are not confident
  working with mains, use a certified 5 V adapter and a low-voltage enclosure only.

---

## 3. Provisioning sequence

### Step 1 — Register the fridge

Use the dashboard (**Devices → Register fridge**) or the API:

```powershell
$body = @{ device_uid = "FRIDGE-004"; name = "Utility fridge" } | ConvertTo-Json
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/api/devices/" `
  -Headers @{ Authorization = "Bearer $env:ACCESS" } `
  -ContentType "application/json" `
  -Body $body
```

The response includes `id`, `device_uid` and `api_key`. The UID is upper-cased and must be
unique case-insensitively.

### Step 2 — Store the key on the device

Put the Wi-Fi credentials, backend URL and device key in `secrets.h`, which is **not**
committed to source control:

```cpp
// secrets.h  — keep out of git
#pragma once

#define WIFI_SSID       "your-ssid"
#define WIFI_PASSWORD   "your-password"
#define API_BASE_URL    "http://192.168.1.20:8000"
#define DEVICE_API_KEY  "paste-the-64-character-key-here"
```

For a production fleet, provision these values into ESP32 NVS (Non-Volatile Storage) over
a serial console or a one-time setup access point instead of compiling them into every
binary. At minimum, add `secrets.h` to `.gitignore` and never publish a real key.

### Step 3 — Flash and open the serial monitor

Compile with the Arduino ESP32 core and the **Adafruit DHT sensor library** (which depends
on Adafruit Unified Sensor). Select your board and upload at 115200 baud.

Expected output:

```
FreshGuard ESP32 telemetry node
Wi-Fi connected: 192.168.1.42
POST /api/sensors/ -> 201
{"id":55,"device":4,"temperature":"4.20",...}
```

### Step 4 — Confirm in the dashboard

Open **Sensors**, select the fridge, and verify the latest reading. The first accepted
write marks the device online. The dashboard also polls every 30 seconds while the Sensors
page is open.

### Step 5 — Test without hardware

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/sensors/" `
  -H "X-Device-API-Key: $env:DEVICE_KEY" `
  -H "Content-Type: application/json" `
  -d "{\"temperature\":4.2,\"humidity\":61.5,\"air_quality\":380}"
```

This exercises exactly the same path as the firmware, including key authentication and
device pinning.

### Step 6 — Rotate keys when needed

**Devices → Rotate key**, or:

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/api/devices/4/rotate-key/" `
  -Headers @{ Authorization = "Bearer $env:ACCESS" }
```

The old key stops working immediately. Update the firmware/NVS and reboot the device.

---

## 4. Complete reference firmware

`freshguard_esp32.ino`

```cpp
/*
 * FreshGuard ESP32 telemetry node
 * -------------------------------
 * Reads a DHT22 (temperature + humidity) and an optional MQ-135 air-quality
 * sensor, then posts a JSON reading to the Django API using the device key.
 *
 * Required libraries (Arduino Library Manager):
 *   - DHT sensor library (Adafruit)
 *   - Adafruit Unified Sensor
 *
 * Board: ESP32 Dev Module. Serial: 115200.
 *
 * The API pins the write to the device that owns DEVICE_API_KEY, so this
 * firmware does not need to send a device ID. Never commit secrets.h.
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>

#include "secrets.h"

// ----------------------------- configuration -----------------------------
#define DHT_PIN             4
#define DHT_TYPE            DHT22
#define ENABLE_AIR_QUALITY  1
#define AIR_QUALITY_PIN     34

const unsigned long SAMPLE_INTERVAL_MS = 60000UL;  // one reading per minute
const unsigned long WIFI_RETRY_MS      = 15000UL;
const unsigned long HTTP_TIMEOUT_MS    = 8000UL;
const char* SENSOR_PATH                = "/api/sensors/";

DHT dht(DHT_PIN, DHT_TYPE);

unsigned long lastSampleAt = 0;
unsigned long lastWifiAttemptAt = 0;

// ----------------------------- helpers -----------------------------------
void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    return;
  }
  if (millis() - lastWifiAttemptAt < WIFI_RETRY_MS) {
    return;
  }
  lastWifiAttemptAt = millis();

  Serial.printf("Connecting to Wi-Fi '%s'...\n", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  const unsigned long deadline = millis() + 20000UL;
  while (WiFi.status() != WL_CONNECTED && millis() < deadline) {
    delay(500);
    Serial.print('.');
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("Wi-Fi connected: ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("Wi-Fi connection failed; will retry.");
  }
}

bool postReading(float temperatureC, float humidityPct, int airQuality) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("Skipping POST: Wi-Fi is down.");
    return false;
  }

  char payload[192];
#if ENABLE_AIR_QUALITY
  snprintf(
      payload,
      sizeof(payload),
      "{\"temperature\":%.2f,\"humidity\":%.2f,\"air_quality\":%d}",
      temperatureC,
      humidityPct,
      airQuality);
#else
  snprintf(
      payload,
      sizeof(payload),
      "{\"temperature\":%.2f,\"humidity\":%.2f}",
      temperatureC,
      humidityPct);
#endif

  String url = String(API_BASE_URL) + SENSOR_PATH;

  WiFiClient client;
  HTTPClient http;
  if (!http.begin(client, url)) {
    Serial.println("HTTP begin failed.");
    return false;
  }

  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setReuse(false);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-API-Key", DEVICE_API_KEY);

  const int statusCode = http.POST(String(payload));
  const String response = http.getString();
  http.end();

  Serial.printf("POST %s -> %d\n", SENSOR_PATH, statusCode);
  if (statusCode == 201) {
    Serial.println(response);
    return true;
  }

  Serial.print("Response: ");
  Serial.println(response);
  return false;
}

// ----------------------------- lifecycle ---------------------------------
void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println();
  Serial.println("FreshGuard ESP32 telemetry node");

  dht.begin();

#if ENABLE_AIR_QUALITY
  // 12-bit ADC, 0..4095. The backend accepts 0..10000.
  analogReadResolution(12);
  analogSetPinAttenuation(AIR_QUALITY_PIN, ADC_11db);
#endif

  connectWifi();
  lastSampleAt = millis() - SAMPLE_INTERVAL_MS;  // sample immediately
}

void loop() {
  connectWifi();

  if (millis() - lastSampleAt < SAMPLE_INTERVAL_MS) {
    delay(250);
    return;
  }
  lastSampleAt = millis();

  const float humidity = dht.readHumidity();
  const float temperature = dht.readTemperature();  // Celsius

  if (isnan(temperature) || isnan(humidity)) {
    Serial.println("DHT read failed; skipping this cycle.");
    return;
  }

  // The API validates these ranges. Clamp obvious sensor glitches rather than
  // letting an out-of-range value fail the whole request.
  const float safeTemperature = constrain(temperature, -50.0f, 100.0f);
  const float safeHumidity = constrain(humidity, 0.0f, 100.0f);

  int airQuality = 0;
#if ENABLE_AIR_QUALITY
  // Average a few samples to reduce ADC noise.
  long sum = 0;
  for (int i = 0; i < 8; i++) {
    sum += analogRead(AIR_QUALITY_PIN);
    delay(10);
  }
  airQuality = static_cast<int>(sum / 8);
  if (airQuality < 0) airQuality = 0;
  if (airQuality > 10000) airQuality = 10000;
#endif

  Serial.printf(
      "Reading: %.2f C, %.2f %% RH, air=%d\n",
      safeTemperature,
      safeHumidity,
      airQuality);

  if (!postReading(safeTemperature, safeHumidity, airQuality)) {
    Serial.println("Reading not accepted; it will not be buffered in this reference build.");
  }
}
```

### `secrets.example.h` (commit this template, not the real file)

```cpp
#pragma once

#define WIFI_SSID       "replace-me"
#define WIFI_PASSWORD   "replace-me"
#define API_BASE_URL    "http://192.168.1.20:8000"
#define DEVICE_API_KEY  "replace-with-the-device-key"
```

Add to `.gitignore`:

```gitignore
secrets.h
```

---

## 5. Backend contract used by firmware

```http
POST /api/sensors/ HTTP/1.1
Host: 192.168.1.20:8000
Content-Type: application/json
X-Device-API-Key: <64-character-key>

{"temperature":4.2,"humidity":61.5,"air_quality":380}
```

| Field | Type | Range | Required |
|---|---|---|---|
| `temperature` | number | −50 to 100 °C | Yes |
| `humidity` | number | 0 to 100 % | Yes |
| `air_quality` | integer/number | 0 to 10,000; `null` allowed | No |
| `timestamp` | ISO 8601 string | Any valid datetime | No; defaults to server arrival time |
| `device` | integer | Must match the key if supplied | No |

Success: `201 Created` with the stored reading. The owning device is marked online.

Failure behaviour:

| Status | Meaning |
|---|---|
| `401` | Missing, blank or invalid `X-Device-API-Key` |
| `400` | Out-of-range value, malformed JSON, or mismatched `device` |
| `403` | Inactive owner account |
| `404`/`405` | Wrong path or method |
| `5xx` | Backend unavailable; retry with backoff |

The device key is a bearer secret. Send it only over a trusted network or HTTPS. Do not
put it in a URL query string, because URLs are logged by proxies.

---

## 6. Reliability and field practices

### Sampling

- One reading per minute is plenty for food-storage monitoring and keeps database growth
  modest (1,440 rows/day/device).
- Average multiple ADC samples for analog sensors.
- Discard impossible values at the device **and** rely on server validation as the second
  line of defence.
- Do not sample DHT22 more often than every 2 seconds; the sensor needs settling time.

### Offline buffering

The reference sketch drops a reading when the POST fails. For production:

1. Keep a ring buffer of the last N timestamped readings in RTC memory or NVS.
2. Retry with exponential backoff (5 s, 15 s, 60 s, capped at 5 min).
3. Send the original sample timestamp so stored data reflects when it was measured.
4. Drop the oldest entry when the buffer is full, and log the loss.
5. Sync time with NTP on boot; a wrong clock creates misleading history.

`POST /api/sensors/` accepts an optional `timestamp`, so buffered readings can be replayed
without losing temporal ordering.

### Wi-Fi resilience

- The sketch reconnects automatically and skips cycles while offline.
- Use a 2.4 GHz network; ESP32 boards generally do not support 5 GHz.
- Give the fridge a DHCP reservation so `API_BASE_URL` stays valid.
- If the backend host changes IP, update the firmware or use a local DNS name.

### Watchdog and recovery

- Enable the ESP32 task watchdog for production firmware.
- Reboot after repeated Wi-Fi or HTTP failures (for example 10 consecutive failures).
- Use OTA updates signed by you, and keep a rollback partition.
- Add a physical label with the `device_uid` and a QR code to the provisioning record.

### Safety and food quality

- This system monitors conditions; it does not guarantee food safety. Follow local
  guidance and discard food that has been above safe temperatures for too long.
- Place the DHT22 away from the evaporator, door seals and direct airflow. Measure the
  air in the food zone, not the cold plate.
- MQ-135 is a general air-quality sensor, not a food-spoilage detector. It needs a
  burn-in period and calibration, and its readings drift. Treat `air_quality` as a
  relative trend. If you do not need it, disable it and omit the field.
- Do not install unsealed electronics where condensation can short them. Use a vented
  enclosure, conformal coating where appropriate, and strain relief.

### Sensor calibration

**DHT22**

1. Compare against a reference thermometer in stable air.
2. Record the offset and apply it in firmware or in your analysis.
3. Replace sensors that disagree by more than ±1 °C after correction.

**MQ-135**

1. Burn in for 24–48 hours in clean air.
2. Measure `Rs` in clean air to derive `R0` for your module.
3. Apply temperature/humidity compensation if you need semi-quantitative values.
4. If you only need a trend, send the averaged raw ADC value and document that
   `air_quality` is an index, not calibrated ppm.

**DS18B20**

1. Verify the 4.7 kΩ pull-up.
2. Use a waterproof probe for freezer/wet locations.
3. Check against an ice-point reference (0 °C) before deployment.

---

## 7. Production transport security

The reference sketch uses plain HTTP for a trusted LAN. For any deployment outside a
controlled network:

1. Terminate TLS at Nginx/Caddy in front of Django and use `https://` in `API_BASE_URL`.
2. Use `WiFiClientSecure` and validate the server certificate or a pinned CA.
3. Set `DJANGO_DEBUG=false`, a strong `DJANGO_SECRET_KEY`, secure cookies and HSTS.
4. Restrict the AI service and Django admin behind the proxy/firewall.
5. Rotate device keys on a schedule and immediately after any suspected exposure.
6. Keep firmware and the Python stack patched.

Sketch changes for TLS:

```cpp
#include <WiFiClientSecure.h>

WiFiClientSecure client;
client.setCACert(ROOT_CA_PEM);   // preferred; do not use setInsecure() in production
HTTPClient http;
http.begin(client, url);
```

`setInsecure()` disables certificate validation and lets any server impersonate the API.
Use it only for a short local experiment, never for a fleet.

---

## 8. Host-side constraints and adaptations

| Constraint | Effect on hardware integration |
|---|---|
| Django bound to `127.0.0.1` for local dev | A physical device on the LAN cannot reach it. Start with `runserver 0.0.0.0:8000` and add the host to `DJANGO_ALLOWED_HOSTS`. |
| CORS restricted to dashboard origins | CORS does not affect ESP32 HTTP clients; only browsers enforce it. |
| SQLite on one disk | 54 demo readings are trivial; a real fleet at one reading/minute is also fine. Back up the database file. |
| Single AI worker | Image prediction is independent of telemetry; sensor writes do not wait on TensorFlow. |
| 8 GB RAM | Keep training and the API service from running a full benchmark at the same time. |
| No public domain | Use a LAN IP or local DNS name. For remote access, prefer a VPN or a reverse proxy with TLS. |

To expose the backend to the LAN:

```powershell
$env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,192.168.1.20"
$env:CORS_ALLOWED_ORIGINS = "http://127.0.0.1:5173,http://192.168.1.20:5173"
python -m pipenv run python manage.py runserver 0.0.0.0:8000
```

Then set `API_BASE_URL` to `http://192.168.1.20:8000`.

---

## 9. Hardware troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `401 Invalid device API key` | Wrong key, rotated key, or extra whitespace | Copy the key again; ensure no trailing newline in `secrets.h` |
| `400 device does not match` | Firmware sends a stale `device` ID | Remove `device` from the payload; the key pins it |
| `400 temperature range` | Sensor glitch or wrong units | Clamp/validate on device; send Celsius |
| `400 humidity range` | DHT read failure returning garbage | Check `isnan`, wiring, pull-up |
| Device never appears online | POSTs are failing | Open the serial monitor; test the same key with `curl.exe` |
| Wi-Fi connects but POST times out | Backend bound to `127.0.0.1` | Bind `0.0.0.0`, open firewall port 8000 |
| Board resets when Wi-Fi transmits | Weak power supply | Use 5 V/2 A, add bulk capacitance |
| DHT returns `nan` | Missing pull-up, wrong pin, 5 V data level | Add 10 kΩ to 3.3 V; check GPIO 4 |
| MQ-135 value pinned at 0 or 4095 | Divider or ADC attenuation wrong | Verify divider, use ADC1 pin, set 11 dB attenuation |
| Readings drift | MQ-135 not burned in/calibrated | Burn in 24–48 h; calibrate or treat as a trend |
| Freezer readings wrong | DHT22 condensation/frost | Use a waterproof DS18B20 |
| Duplicate readings | Firmware retried after a timeout but the first request succeeded | Add an idempotency key or accept duplicates; they are separate samples |

---

## 10. Acceptance checklist

- [ ] Device registered with a unique `device_uid`.
- [ ] API key stored in NVS or an untracked `secrets.h`.
- [ ] First `POST /api/sensors/` returns `201`.
- [ ] Dashboard shows the device online and the reading in **Sensors**.
- [ ] Temperature/humidity ranges match the room and fridge.
- [ ] Key rotation tested; old key returns `401`.
- [ ] Wi-Fi loss and recovery tested without a board reset.
- [ ] Enclosure, strain relief and condensation protection installed.
- [ ] Demo/admin passwords changed if the host is reachable by others.
- [ ] HTTPS and certificate validation configured before leaving the LAN.
