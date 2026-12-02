# API reference

Base URL (local): `http://127.0.0.1:8000`
Interactive docs: `/docs` · ReDoc: `/redoc` · OpenAPI schema: `/openapi.json`

## Authentication

Most endpoints require a JWT bearer token from `POST /api/auth/login`. Send it as `Authorization: Bearer <access_token>`. Roles are enforced by `require_roles(...)`; an unknown/inactive user yields `401`, an insufficient role yields `403`.

Role shorthand used below:

| Shorthand | Roles allowed |
| --- | --- |
| Public | No token required |
| Auth | Any active authenticated user |
| R (readers) | All six roles (Super Admin, Water Department Admin, Zone Manager, Maintenance Team, Analyst, General User) |
| W (writers) | Super Admin, Water Department Admin, Zone Manager, Maintenance Team |
| A (analysis) | Super Admin, Water Department Admin, Zone Manager, Analyst |
| Admin | Super Admin, Water Department Admin |
| Super | Super Admin only |
| Export/Logs | Super Admin, Water Department Admin, Analyst |

Validation failures return HTTP 422 with `{"detail": "Request validation failed", "errors": [{"location": [...], "message": "..."}]}`.

### Login — example

Request:

```json
{"username": "admin", "password": "Admin@123"}
```

Response `200`:

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "user": {
    "id": 1,
    "username": "admin",
    "email": "admin@aquawatch.local",
    "full_name": "AquaWatch Administrator",
    "role_id": 1,
    "role_name": "Super Admin",
    "is_active": true,
    "created_at": "2026-12-01T09:00:00",
    "last_login_at": "2026-12-01T09:31:12"
  }
}
```

### Curl pattern

```bash
# bash: obtain a token
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"Admin@123"}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# use it on any protected endpoint
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/analytics/dashboard
```

PowerShell equivalent for reading the token:

```powershell
$login = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/auth/login -ContentType application/json -Body '{"username":"admin","password":"Admin@123"}'
$headers = @{ Authorization = "Bearer $($login.access_token)" }
Invoke-RestMethod -Headers $headers http://127.0.0.1:8000/api/analytics/dashboard
```

---

## System

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/health` | Public | Status, version, database state, reading count, simulation flag. |
| GET | `/docs`, `/redoc`, `/openapi.json` | Public | Generated API documentation. |
| GET | `/`, `/app`, `/login` | Public | Frontend pages served from `frontend/templates`. |

---

## Authentication

Router prefix: `/api/auth` · tag `Authentication`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| POST | `/api/auth/login` | Public | Username or email + password → JWT and user profile. |
| GET | `/api/auth/me` | Auth | Current profile. |
| PUT | `/api/auth/me` | Auth | Update `full_name`, `email`, `username`. |
| POST | `/api/auth/forgot-password` | Public | Demo reset token returned in the response (30 min expiry). |
| POST | `/api/auth/reset-password` | Public | Exchange `{"token": "...", "new_password": "..."}` (min 8 chars). |

---

## Users & Roles

Router prefix: `/api` · tag `Users & Roles`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/roles` | R | List roles. |
| GET | `/api/users` | Admin | Paginated users (`skip`, `limit`). |
| POST | `/api/users` | Super | Create user (`username`, `email`, `password`, `role_id`, optional `full_name`, `is_active`). |
| GET | `/api/users/{user_id}` | Admin | User by id. |
| PATCH | `/api/users/{user_id}` | Super | Update profile, role, active flag or password. |
| DELETE | `/api/users/{user_id}` | Super | Soft-deactivate (cannot deactivate self). |

---

## Zones

Router prefix: `/api/zones` · tag `Zones`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/zones` | R | List zones (`skip`, `limit`). |
| POST | `/api/zones` | Admin | Create zone (`name`, unique `code`, description, lat/lon). |
| GET | `/api/zones/{zone_id}` | R | Zone by id. |
| GET | `/api/zones/{zone_id}/pipelines` | R | Pipelines in a zone. |
| PATCH | `/api/zones/{zone_id}` | Admin or Zone Manager | Update name/description/coordinates. |
| DELETE | `/api/zones/{zone_id}` | Super | Delete zone (cascades to its assets). |

---

## Pipelines

Router prefix: `/api/pipelines` · tag `Pipelines`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/pipelines` | R | List with `zone_id`, `status`, `skip`, `limit`; includes latest flow/pressure. |
| POST | `/api/pipelines` | Admin or Zone Manager | Create (`zone_id`, `code`, `name`, diameter/length/material/status). |
| GET | `/api/pipelines/{pipeline_id}` | R | Pipeline by id. |
| PATCH | `/api/pipelines/{pipeline_id}` | Admin or Zone Manager | Update mutable fields (not `code`). |
| DELETE | `/api/pipelines/{pipeline_id}` | Super | Delete pipeline (cascades to sensors/readings). |

`GET /api/pipelines` is how to discover the id of B-102 (normally `3` in a freshly seeded database).

---

## Sensors & Readings

Router prefix: `/api/sensors` · tag `Sensors & Readings`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/sensors` | R | List sensors (`zone_id`, `pipeline_id`, `sensor_type`). |
| POST | `/api/sensors` | W | Register sensor (`code`, `name`, `sensor_type`, `zone_id`, optional `pipeline_id`, `unit`, coordinates). |
| GET | `/api/sensors/{sensor_id}` | R | Sensor by id. |
| PATCH | `/api/sensors/{sensor_id}` | W | Update name/status/unit/pipeline. |
| GET | `/api/sensors/readings` | R | Filter by `sensor_id`, `pipeline_id`, `zone_id`, `source`, `from_time`, `to_time`; `limit` ≤ 5000. |
| POST | `/api/sensors/readings` | W | Submit one reading; runs detection automatically. |
| POST | `/api/sensors/readings/bulk` | W | Submit 1–1000 readings; analyzes affected pipelines. |
| GET | `/api/sensors/readings/{reading_id}` | R | Reading by id. |

Quality checks mark a reading invalid when outlet flow exceeds inlet by >5 %, inlet is zero while outlet is positive, or pressure exceeds 20 bar.

### Reading submission — example

Request:

```json
{
  "pipeline_id": 3,
  "flow_in_lpm": 180,
  "flow_out_lpm": 120,
  "pressure_bar": 1.2,
  "source": "manual",
  "notes": "Faculty demo: abnormal reading for B-102"
}
```

Response `201` (abbreviated; `detection` is `null` when detection cannot run):

```json
{
  "reading": {
    "id": 847,
    "sensor_id": null,
    "pipeline_id": 3,
    "zone_id": 2,
    "recorded_at": "2026-12-01T10:05:00",
    "flow_in_lpm": 180.0,
    "flow_out_lpm": 120.0,
    "pressure_bar": 1.2,
    "tank_level_pct": null,
    "volume_in_liters": null,
    "volume_out_liters": null,
    "source": "manual",
    "is_valid": true,
    "quality_flag": "ok",
    "notes": "Faculty demo: abnormal reading for B-102"
  },
  "detection": {
    "pipeline_id": 3,
    "zone_id": 2,
    "readings_analyzed": 2,
    "input_volume_liters": 21600.0,
    "output_volume_liters": 14400.0,
    "loss_liters": 7200.0,
    "loss_percent": 33.33,
    "severity": "high",
    "confidence": 0.893,
    "method": "volume-balance + statistical-zscore",
    "anomaly_score": 0.55,
    "reasons": ["Input-output volume difference is 33.3% (7200 L) over 2 readings"],
    "location_hint": "Central Distribution Zone / B-102",
    "is_leak": true,
    "event_id": 12,
    "alert_id": 9,
    "created": true
  }
}
```

Exact numbers depend on the readings already in the 120-minute analysis window; the example shows the expected shape.

---

## Leakage Detection

Router prefix: `/api/leakages` · tag `Leakage Detection`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/leakages` | R | Filter by `pipeline_id`, `zone_id`, `severity`, `status`, `limit`. |
| POST | `/api/leakages/analyze` | A | Run analysis. Body: `pipeline_id` or `zone_id`, optional `minutes` (5–10080), `dry_run`. |
| GET | `/api/leakages/{event_id}` | R | Event with explanation and reading ids. |

### Analysis response — example

Request: `{"pipeline_id": 3, "minutes": 120}`

Response `200`:

```json
{
  "results": [
    {
      "pipeline_id": 3,
      "zone_id": 2,
      "readings_analyzed": 3,
      "input_volume_liters": 32400.0,
      "output_volume_liters": 21600.0,
      "loss_liters": 10800.0,
      "loss_percent": 33.33,
      "severity": "high",
      "confidence": 0.942,
      "method": "volume-balance + statistical-zscore",
      "anomaly_score": 0.701,
      "reasons": [
        "Input-output volume difference is 33.3% (10800 L) over 3 readings",
        "Abnormal difference persisted across 3 readings",
        "Average pressure was 2.34 bar",
        "ML anomaly score of 0.70 supports suspicion",
        "Compare inlet sensor FI-B-102 with outlet sensor FO-B-102 to narrow the affected section"
      ],
      "location_hint": "Central Distribution Zone / B-102",
      "is_leak": true,
      "event_id": 13,
      "alert_id": 10,
      "created": true
    }
  ]
}
```

`created: false` means a leakage event was created but a duplicate alert was suppressed; `is_leak: false` means no threshold was met (no event is stored).

---

## Anomaly Detection

Router prefix: `/api/anomalies` · tag `Anomaly Detection`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/anomalies` | R | Stored anomaly records; filters `pipeline_id`, `zone_id`, `is_anomaly`, `limit`. |

Anomaly scores are computed inline during leakage analysis; the current backend does not persist `Anomaly` rows, so this list is normally empty.

---

## Alerts

Router prefix: `/api/alerts` · tag `Alerts`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/alerts` | R | Filter by `status`, `severity`, `event_type`, `limit`. |
| GET | `/api/alerts/{alert_id}` | R | Alert by id. |
| PATCH | `/api/alerts/{alert_id}` | W | Change `status` to `open`, `acknowledged` or `resolved`. |

### Alert update — example

Request: `{"status": "acknowledged"}`

Response `200`:

```json
{
  "id": 9,
  "event_type": "leakage",
  "severity": "high",
  "title": "Possible water leakage - B-102",
  "message": "Abnormal flow difference detected in Central Trunk Main (B-102). Loss: 33.3% / 7200 L. Pressure: 1.20 bar. Status: requires inspection.",
  "status": "acknowledged",
  "pipeline_id": 3,
  "pipeline_code": "B-102",
  "zone_id": 2,
  "zone_name": "Central Distribution Zone",
  "created_at": "2026-12-01T10:05:01",
  "acknowledged_at": "2026-12-01T10:07:30",
  "resolved_at": null,
  "metadata": {
    "confidence": 0.893,
    "location_hint": "Central Distribution Zone / B-102",
    "severity": "high"
  }
}
```

Resolving (`{"status":"resolved"}`) auto-acknowledges if needed and marks the linked leakage event resolved.

---

## Analytics

Router prefix: `/api/analytics` · tag `Analytics` · all endpoints require R.

| Method | Path | Query parameters |
| --- | --- | --- |
| GET | `/api/analytics/dashboard` | — (`total_distributed_liters`, `estimated_loss_liters`, `distribution_efficiency_pct`, `active_leakage_alerts`, `data_mode`, tank levels, …) |
| GET | `/api/analytics/consumption` | `group_by=day|week|month`, `days` (1–730), `zone_id` |
| GET | `/api/analytics/water-loss` | `days` (1–730) |
| GET | `/api/analytics/pressure` | `hours` (1–8760) |
| GET | `/api/analytics/maintenance-priorities` | — |
| GET | `/api/analytics/network-map` | — |
| GET | `/api/analytics/recent-activity` | `limit` (1–100) |

---

## Maintenance

Router prefix: `/api/maintenance` · tag `Maintenance`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/maintenance` | R | Filter by `pipeline_id`, `status`, `priority`, `limit`. |
| POST | `/api/maintenance` | W | Create record; statuses `scheduled|in_progress|completed|cancelled`, priorities `low|medium|high|critical`. |
| GET | `/api/maintenance/{record_id}` | R | Record by id. |
| PATCH | `/api/maintenance/{record_id}` | W | Update fields; setting status to `in_progress`/`completed` stamps the matching timestamp. |

Create body example:

```json
{
  "pipeline_id": 3,
  "alert_id": 9,
  "title": "Inspect B-102 inlet and outlet meters",
  "priority": "high",
  "status": "scheduled",
  "assigned_to": "Maintenance Team"
}
```

---

## Water Tanks

Router prefix: `/api/tanks` · tag `Water Tanks`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/tanks` | R | List tanks and derived status. |
| POST | `/api/tanks` | Admin or Zone Manager | Create (`zone_id`, `code`, `name`, `capacity_liters`, `current_level_pct`). |
| GET | `/api/tanks/{tank_id}` | R | Tank by id. |
| PATCH | `/api/tanks/{tank_id}` | Admin or Zone Manager | Update level/status; level changes recompute status. |
| GET | `/api/tanks/{tank_id}/history` | R | Recent zone readings with `tank_level_pct`. |

---

## Reports

Router prefix: `/api/reports` · tag `Reports`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/reports/monthly` | R | Full JSON report; `month=YYYY-MM` or last 30 days. |
| GET | `/api/reports/leakage` | R | Leakage-focused JSON report. |
| GET | `/api/reports/export` | Export/Logs | Streamed `format=pdf` or `format=xlsx`; optional `month=YYYY-MM`. |

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/reports/export?format=pdf&month=2026-12" \
  -o AquaWatch-Report.pdf
```

---

## Simulation

Router prefix: `/api/simulation` · tag `Simulation`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/simulation/status` | A | Background flag and reading counts. |
| POST | `/api/simulation/generate` | A | Bulk history: `hours` (1–720), `interval_minutes` (1–1440), `anomaly_rate` (0–1), `tick`. |
| POST | `/api/simulation/tick` | A | One immediate synthetic tick; returns leakage flags. |
| POST | `/api/simulation/start` | Super Admin or Water Department Admin | Start background loop. |
| POST | `/api/simulation/stop` | Super Admin or Water Department Admin | Stop background loop. |

All generated readings carry `source="simulation"`.

---

## System Logs

Router prefix: `/api/logs` · tag `System Logs`

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/logs` | Export/Logs | Recent `SystemLog` entries; optional `level`, `limit`. |

---

## Live MQTT ingestion (optional)

MQTT is disabled by default. With `MQTT_ENABLED=true`, `paho-mqtt` installed and a broker available, AquaWatch subscribes to `MQTT_TOPIC` (default `aquawatch/sensors/+/readings`). Each message may be a JSON object or an array of objects. The `+` topic segment is used as `sensor_code` when the payload omits it.

```json
{
  "sensor_code": "FI-B-102",
  "flow_in": 180,
  "flow_out": 120,
  "pressure": 1.2,
  "volume_in": 10800,
  "volume_out": 7200,
  "source": "live"
}
```

Accepted aliases: `flow_in`→`flow_in_lpm`, `flow_out`→`flow_out_lpm`, `pressure`→`pressure_bar`, `level`→`tank_level_pct`, `volume_in`→`volume_in_liters`, `volume_out`→`volume_out_liters`. MQTT messages use the same validation, quality flags and automatic leakage analysis as `POST /api/sensors/readings`. Connection state is included in `GET /api/health` and `GET /api/simulation/status` as `mqtt_running`.

---

## Real-time updates

Connect to `ws://127.0.0.1:8000/ws/dashboard`. The server immediately sends:

```json
{"type": "connected", "message": "AquaWatch live updates ready"}
```

After a sensor reading, alert transition, maintenance change or simulation tick, clients receive `{"type":"refresh","reason":"..."}` with no payload data. The UI uses that signal to re-fetch only the affected API sections. The socket is intentionally data-free; all sensitive information still requires a JWT on the REST endpoints.

