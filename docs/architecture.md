# AquaWatch architecture

## 1. Purpose and scope

AquaWatch is a single FastAPI application (`backend.app.main:app`) backed by SQLAlchemy. It stores water-network assets and sensor readings, derives leakage findings with an explainable rule-based method, exposes analytics and reports, and supports a simulated data mode for demonstrations. There is no separate worker service: the optional simulation loop runs inside the web process.

---

## 2. System workflow

```text
Startup
  init_db() -> create tables -> (if AQUAWATCH_AUTO_SEED) seed empty DB
            -> (if AQUAWATCH_AUTO_SIMULATE) start background simulation task

Ingestion (POST /api/sensors/readings or /readings/bulk; optional MQTT topic)
  validate payload -> resolve sensor/pipeline/zone -> quality checks
  -> persist SensorReading -> log SystemLog
  -> analyze affected pipeline(s) automatically -> LeakageEvent (+ Alert if suspicious)
  MQTT path uses the same shared ingestion service when MQTT_ENABLED=true.

Simulation (POST /api/simulation/tick, /generate, or background loop)
  generate labelled source="simulation" readings -> derive ConsumptionRecord
  -> analyze active pipelines over a 180-minute window -> persist findings

Response workflow
  Alert: open -> acknowledged -> resolved
  MaintenanceRecord: scheduled -> in_progress -> completed (or cancelled)
  Resolving an alert also marks its linked LeakageEvent resolved.

Reporting
  GET /api/reports/monthly | /leakage (JSON)
  GET /api/reports/export?format=pdf|xlsx (streamed PDF/XLSX)

Real-time
  WS /ws/dashboard -> data-free refresh signal after changes; UI re-fetches REST data
```

The browser UI is served from `frontend/templates` (`/` and `/login`) and `frontend/static`; it consumes the same JSON API. Interactive OpenAPI docs are at `/docs`.

---

## 3. Module responsibilities

| Module | Responsibility |
| --- | --- |
| `app/main.py` | App factory/lifespan, CORS, validation error shape, health check, router registration, frontend/static mounting. |
| `app/config.py` | Environment/.env settings (dataclass `settings`), DB URL default, threshold and simulation configuration. |
| `app/database/base.py` | SQLAlchemy engine/session factory, `get_db()` dependency, `init_db()` and seeding hook. |
| `app/models/models.py` | 13 SQLAlchemy tables and relationships. |
| `app/schemas.py` | Pydantic v2 request/response models and reading validation rules. |
| `app/routes/*.py` | HTTP layer grouped by domain; authentication and role authorization applied per endpoint. |
| `app/services/detection.py` | Volume-balance analysis, severity/confidence calculation, explanation generation, event/alert/anomaly creation and deduplication. |
| `app/services/ingestion.py` | Shared reading validation/resolution and quality checks used by REST and MQTT. |
| `app/services/mqtt_listener.py` | Optional paho-mqtt subscriber for live sensor JSON payloads. |
| `app/services/realtime.py` | WebSocket connection registry and thread-safe refresh notifications. |
| `app/ml/anomaly.py` | Feature construction, Isolation Forest scoring and z-score fallback. |
| `app/services/simulation.py` | Historical and single-tick synthetic readings, consumption derivation, background runner. |
| `app/services/seed.py` | Idempotent creation of roles, six demo users, zones, tanks, level sensors, pipelines, flow/pressure sensors and sample history. |
| `app/services/analytics.py` | Dashboard KPIs and pandas-based consumption, loss, pressure, maintenance-priority, network-map and activity views. |
| `app/services/report_service.py` | Report data assembly plus ReportLab PDF and openpyxl XLSX generation. |
| `app/services/log_service.py` | Central `SystemLog` writes (flush only; caller commits). |
| `app/utils/security.py` | bcrypt password hashing and HS256 JWT creation/validation. |
| `app/utils/dependencies.py` | Bearer token extraction, current-user resolution and `require_roles(...)` factory. |

---

## 4. Database tables and key relationships

| Table | Purpose / key relationships |
| --- | --- |
| `roles` | Named permission groups; one-to-many to `users`. |
| `users` | Accounts with bcrypt hash, `role_id → roles.id`, activity flag, last login and reset-token fields. |
| `zones` | Distribution zones; cascade-deletes their pipelines, sensors and tanks. |
| `pipelines` | `zone_id → zones.id`; cascade-deletes sensors and readings. Unique `code`. |
| `sensors` | `zone_id → zones.id`, optional `pipeline_id → pipelines.id`; `sensor_type` in flow_in/flow_out/pressure/level. |
| `sensor_readings` | Measurements with optional sensor/pipeline FKs and required `zone_id`; indexed by `(pipeline_id, recorded_at)` and `(zone_id, recorded_at)`. `source` is `live`, `simulation` or `manual`; `is_valid` and `quality_flag` record ingestion quality. |
| `water_tanks` | `zone_id → zones.id`; capacity, current level % and derived status (`low` < 30, `high` > 90, otherwise `normal`). |
| `leakage_events` | `pipeline_id`, `zone_id`; loss liters/percent, severity, confidence, method, `explanation` JSON and `reading_ids` JSON. |
| `anomalies` | Persisted anomaly records linked to sensor/reading/pipeline/zone; stores score, model, flags and details. Written when ML score >= 0.65 or a rule-based volume imbalance >= low threshold. |
| `alerts` | `zone_id`, `pipeline_id`, optional `leakage_event_id`; status, severity, actor/timestamp fields and `metadata` JSON. |
| `maintenance_records` | `pipeline_id → pipelines.id`; `alert_id` is a logical link (no DB foreign key), priority/status, assignment and lifecycle timestamps. |
| `consumption_records` | Daily derived consumption per zone/source; unique `(zone_id, recorded_at, source)`. |
| `system_logs` | Structured audit/activity entries with level, module, optional `user_id` and JSON context. |

`LeakageEvent.reading_ids` preserves the exact readings behind a finding. `Alert.leakage_event_id` joins an alert to its explanation; `Alert.metadata` (column name `metadata` in SQL) carries confidence and location hint.

---

## 5. Leakage detection methodology

`analyze_pipeline()` in `app/services/detection.py` is the primary detector. It only uses readings that are `is_valid == True`, have an input metric, and fall inside the look-back window.

### 5.1 Window and volume integration

- Window: `W = LEAK_ANALYSIS_WINDOW_MINUTES` (default 360), overridable per request via `minutes`.
- For consecutive readings, interval `Δt` (minutes) is the timestamp delta when `0 < Δt <= 1440`, otherwise a default interval is used: 60 minutes for single-reading ingestion, 180 minutes for analysis/simulation triggers.
- Per reading:

```text
V_in  = volume_in_liters  if present else flow_in_lpm  * Δt
V_out = volume_out_liters if present else flow_out_lpm * Δt
```

- Aggregates:

```text
Input  = Σ V_in
Output = min(Σ V_out, Input)          # reported output is capped at input
Loss   = max(0, Input - Output)
Loss%  = (Loss / Input) × 100         # 0 when Input = 0
```

### 5.2 Supporting signals

```text
reading_loss% = max(0, (V_in - V_out) / V_in × 100)
sustained     = count of readings with reading_loss% >= LEAK_LOW_PCT
pressure_var  = max(pressure) - min(pressure)   # requires >= 2 pressure readings
anomaly_score = max(score from anomaly_scores(...))
```

### 5.3 Severity thresholds

Thresholds are configurable and applied from highest to lowest:

| Severity | Default condition |
| --- | --- |
| `critical` | `Loss% >= 35` (`LEAK_CRITICAL_PCT`) |
| `high` | `Loss% >= 25` (`LEAK_HIGH_PCT`) |
| `medium` | `Loss% >= 15` (`LEAK_MEDIUM_PCT`) |
| `low` | `Loss% >= 8` (`LEAK_LOW_PCT`) |
| no event | `Loss% < LEAK_LOW_PCT` or no usable readings |

Thresholds are not validated against each other at startup; keep them strictly increasing.

### 5.4 Confidence

```text
confidence = clip(
    0.52
  + min(Loss% / 100, 0.30)
  + (0.08 if sustained >= 3 else 0.04 if sustained == 2 else 0)
  + (0.07 if pressure_var >= 0.5 bar else 0)
  + 0.06 × anomaly_score,
  0.50, 0.99
)
```

Confidence is a heuristic emphasis of the evidence, not a calibrated probability.

### 5.5 Persistence and deduplication

- Every result with a severity creates a `LeakageEvent` with `method = "volume-balance + <ml method>"` and an explanation JSON containing loss values, sustained count, average pressure, pressure variation, anomaly score, reasons, sensor codes, `location_hint` and an explicit disclaimer.
- A new `Alert` is created only if there is no `open`/`acknowledged` leakage alert for the same pipeline in the last 30 minutes. The event is still saved when an alert is suppressed.
- Writing an alert also writes a `SystemLog` entry (`WARNING` for low/medium, `ERROR` for high/critical).
- `dry_run=true` on `POST /api/leakages/analyze` returns the same result object without creating events or alerts.

---

## 6. ML anomaly approach

`app/ml/anomaly.py` builds a feature matrix per reading:

```text
[flow_in, flow_out, loss_pct, pressure,
 sin(2π · hour / 24), cos(2π · hour / 24)]
```

- **Primary model:** `IsolationForest(n_estimators=120, contamination="auto", random_state=42, n_jobs=1)`. Raw anomaly scores `-score_samples(X)` are min-max normalized to `[0, 1]`; a flat distribution yields `0.5`. The model is refitted on each analysis call and is not persisted.
- **Fallback:** when fewer than 12 readings are available, or the model raises, a z-score method is used: `|x - mean| / std` per feature (std floored at `1e-9`), row score `= max(z) / 3`, clipped to `[0, 1]`.
- The highest normalized score in the window becomes `anomaly_score`. A value `>= 0.65` adds an "ML anomaly score supports suspicion" reason, but the ML score alone does **not** create a leakage event.
- Detected readings are persisted as `Anomaly` rows when `score >= 0.65` or when their own input/output imbalance reaches the low threshold. For short flat histories where z-score is zero, the explainable imbalance supplies a heuristic score (`min(0.99, loss_pct / 100)`). `GET /api/anomalies` exposes these rows.

---

## 7. Alert lifecycle

```text
open --PATCH {status:"acknowledged"}--> acknowledged --PATCH {status:"resolved"}--> resolved
  ^                                                                        |
  +------------------------ PATCH {status:"open"} (reopen) ----------------+
```

- `PATCH /api/alerts/{id}` accepts only `open`, `acknowledged` or `resolved`.
- Acknowledging records `acknowledged_by` and `acknowledged_at` once.
- Resolving auto-acknowledges if needed, records `resolved_by`/`resolved_at`, and sets the linked `LeakageEvent.status = "resolved"`.
- Each transition writes a `SystemLog` entry. Writers: Super Admin, Water Department Admin, Zone Manager, Maintenance Team.
- Maintenance is independent but linkable: `POST /api/maintenance` can reference the alert id, and status changes stamp `started_at`/`completed_at`.

---

## 8. Explainability and limitations

**Explainability.** Every leakage event carries human-readable reasons and a machine-readable explanation: the volume imbalance, number of sustained abnormal readings, average/variation of pressure, anomaly score, inlet/outlet sensor codes for narrowing a segment, and the pipeline/zone hint. Analytics expose the same evidence through water-loss, pressure and maintenance-priority views.

**Limitations.**

- The detector needs usable inlet flow/volume data; outlet-only or invalid readings are skipped.
- `location_hint` is only `zone / pipeline`. Comparing inlet and outlet sensor codes suggests a section to inspect; **the exact physical leak location cannot be guaranteed** and requires field verification.
- Confidence is heuristic, not a statistically calibrated probability.
- Simulated readings are always labelled `source="simulation"`; dashboard `data_mode` discloses Simulation, Mixed or Live state. Reports repeat the simulation disclaimer.
- Pressure variation and Isolation Forest scores are supporting signals only; meter drift, faulty sensors and legitimate demand changes can mimic leakage.
- MQTT support requires an external broker and `paho-mqtt`; when disabled, live data must arrive through the REST API. There is no schema migration tool, and the background simulator is process-local (not safe to duplicate across multiple Uvicorn workers).
- Timestamps are stored as naive UTC; deployments spanning time zones should normalize at the boundary.
