# AquaWatch — Intelligent Water Leakage & Distribution Monitoring

AquaWatch is a FastAPI-based demonstration platform for monitoring water distribution networks. It ingests sensor readings, detects suspicious inlet/outlet volume differences, creates explainable leakage events and alerts, tracks maintenance work, and produces management reports. It can run with **simulated data** (default, no hardware required) or with **live/manual readings** submitted through the API.

> **Honest framing:** out of the box this is a simulation-first demo. Generated readings are explicitly labelled `source="simulation"` and never presented as real meter measurements. Detection narrows suspicion to a pipeline section; it **cannot guarantee the exact physical leak location**.

---

## Features mapped to PRD capabilities

| PRD capability | Implementation in this repository |
| --- | --- |
| Role-based access for water department staff | Six seeded roles: Super Admin, Water Department Admin, Zone Manager, Maintenance Team, Analyst, General User. JWT bearer tokens + per-endpoint role checks. |
| Operational dashboard | `GET /api/analytics/dashboard` KPIs; network map, consumption, water-loss, pressure, maintenance-priority and recent-activity endpoints. Browser dashboard at `/` and `/app`. |
| Network asset registry | Zones, pipelines, sensors and water tanks with CRUD endpoints. |
| Sensor data ingestion | Single and bulk reading submission with validation (`is_valid`, `quality_flag`) and automatic detection on ingest. |
| Leakage detection with explanation | Volume-balance rules + Isolation Forest / z-score anomaly scoring; severity levels and machine-readable `explanation` JSON. |
| Alert lifecycle | Open → acknowledged → resolved, with actor/timestamp tracking and duplicate suppression. |
| Real-time refresh | `/ws/dashboard` WebSocket broadcasts refresh signals after readings, alerts, maintenance and simulation changes. |
| Maintenance workflow | Create, schedule, start, complete and update maintenance records linked to pipelines and alerts. |
| Reporting | JSON monthly/leakage reports and PDF/XLSX exports. |
| Demo without IoT hardware | Simulation engine, manual tick, and optional background simulation loop. |

See `docs/architecture.md` for the detection formulas and data model, `docs/api.md` for the endpoint reference, and `docs/demo-guide.md` for a 10-minute faculty walkthrough.

---

## Operating modes

### 1. Simulation mode (default)

- On an empty database, startup seeding creates zones, pipelines, sensors, **7 days of hourly simulated readings**, at least one leakage event/alert and a maintenance record.
- Every generated reading has `source="simulation"`.
- B-102 (`Central Trunk Main`) is intentionally configured as a problematic demo pipe.
- Generate more data on demand with `POST /api/simulation/generate` or one tick with `POST /api/simulation/tick`.
- Optional continuous background ticks: `AQUAWATCH_AUTO_SIMULATE=true` or `POST /api/simulation/start`.

### 2. Live / manual mode

- Disable demo data with `AQUAWATCH_AUTO_SEED=false` and remove or recreate `data/aquawatch.db`.
- Submit readings through `POST /api/sensors/readings` or `/docs` with `source="live"` or `source="manual"`.
- The dashboard reports `data_mode` as `Live Monitoring Mode`, `Simulation Mode`, `Mixed Mode` or `No Data` based on the sources actually stored.
- An optional MQTT listener can subscribe to `aquawatch/sensors/+/readings` when `MQTT_ENABLED=true`; REST ingestion remains the simplest integration path.

---

## Quickstart (local)

```powershell
# From the project root
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

Open:

- Dashboard: <http://127.0.0.1:8000/> (also `/app`)
- Login page: <http://127.0.0.1:8000/login>
- Interactive API docs: <http://127.0.0.1:8000/docs>
- ReDoc: <http://127.0.0.1:8000/redoc>
- Health check: <http://127.0.0.1:8000/api/health>

Startup creates `data/aquawatch.db` automatically when it does not exist. The frontend is served from `frontend/templates` and `frontend/static`; those directories must be present for `/`, `/app` and `/login` to render.

### Demo credentials

| Username | Password | Role | Suggested use |
| --- | --- | --- | --- |
| `admin` | `Admin@123` | Super Admin | Full access, simulation start/stop |
| `water_admin` | `Water@123` | Water Department Admin | Full management demo |
| `zone_manager` | `Zone@123` | Zone Manager | Zone/pipeline updates |
| `maintenance` | `Maintain@123` | Maintenance Team | Acknowledge alerts, update work orders |
| `analyst` | `Analyst@123` | Analyst | Analyze leaks, export reports |
| `viewer` | `Viewer@123` | General User | Read-only inspection |

Passwords are bcrypt-hashed in the database. These credentials are for demonstrations only.

### Tests

```powershell
python -m pytest backend/tests -q
```

### Docker

```powershell
docker compose up --build
```

The compose file builds `docker/Dockerfile` from the project root, maps port `8000`, and persists SQLite data in `./data`. To use PostgreSQL instead, see the commented `postgres` service in `docker-compose.yml` and set `DATABASE_URL` accordingly.

---

## Environment variables

Settings are read from the process environment first; a `.env` file at the project root is loaded as a fallback. Copy `.env.example` to `.env` and edit as needed.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | `aquawatch-development-secret-change-me` | HS256 JWT signing key. **Change in any shared deployment.** |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `1440` | JWT lifetime (24 h by default). |
| `DATABASE_URL` | SQLite at `data/aquawatch.db` | SQLAlchemy URL. PostgreSQL example: `postgresql+psycopg2://user:pass@localhost:5432/aquawatch`. |
| `LEAK_LOW_PCT` | `8` | Minimum loss % for `low` severity. |
| `LEAK_MEDIUM_PCT` | `15` | Minimum loss % for `medium` severity. |
| `LEAK_HIGH_PCT` | `25` | Minimum loss % for `high` severity. |
| `LEAK_CRITICAL_PCT` | `35` | Minimum loss % for `critical` severity. |
| `LEAK_ANALYSIS_WINDOW_MINUTES` | `360` | Default look-back window for leakage analysis. |
| `AQUAWATCH_AUTO_SEED` | `true` | Seed roles, users and sample history on an empty DB. |
| `AQUAWATCH_AUTO_SIMULATE` | `false` | Start the background simulation loop at app startup. |
| `SIMULATION_INTERVAL_SECONDS` | `10` | Delay between background simulation ticks (minimum enforced as 2 s). |
| `MQTT_ENABLED` | `false` | Enable the optional live MQTT listener (`paho-mqtt` required). |
| `MQTT_BROKER_HOST` / `MQTT_BROKER_PORT` | `localhost` / `1883` | MQTT broker address. |
| `MQTT_TOPIC` | `aquawatch/sensors/+/readings` | Subscribed topic; `+` is used as the sensor code when absent in the payload. |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | unset | Optional broker credentials. |
| `MQTT_USE_TLS` | `false` | Enable TLS for the MQTT connection. |
| `CORS_ORIGINS` | `http://localhost,http://127.0.0.1,http://localhost:8000,http://127.0.0.1:8000` | Comma-separated allowed browser origins. |

Boolean values accept `1`, `true`, `yes`, `on` (case-insensitive).

---

## Project tree

```text
AquaWatch/
├── README.md
├── docs/
│   ├── architecture.md
│   ├── api.md
│   └── demo-guide.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── docker/
│   └── Dockerfile
├── backend/
│   ├── requirements.txt
│   ├── tests/                 # pytest suite (19 automated tests)
│   └── app/
│       ├── main.py            # FastAPI app, CORS, static/frontend routes
│       ├── config.py          # Environment-driven settings
│       ├── schemas.py         # Pydantic request/response models
│       ├── database/base.py   # Engine, sessions, init_db + seeding hook
│       ├── models/models.py   # SQLAlchemy tables
│       ├── routes/            # API routers by domain
│       ├── services/          # Detection, analytics, ingestion, MQTT, simulation, reports, seed
│       ├── ml/anomaly.py      # Isolation Forest + z-score fallback
│       └── utils/             # Security and auth dependencies
├── frontend/
│   ├── templates/             # index.html, login.html (served at / and /login)
│   └── static/                # CSS/JS assets (served at /static)
├── data/
│   └── aquawatch.db           # SQLite database (generated, ignored by git)
└── reports/                   # Optional local export destination (ignored by git)
```

---

## Reports

- `GET /api/reports/monthly?month=YYYY-MM` — full JSON report.
- `GET /api/reports/leakage?month=YYYY-MM` — leakage-focused JSON.
- `GET /api/reports/export?format=pdf|xlsx&month=YYYY-MM` — streamed file download.
  - Query value is **`pdf` or `xlsx`** (e.g. `format=xlsx`).
  - PDF: executive summary, zone performance, leakage events, maintenance records, simulation disclaimer.
  - XLSX: `Summary`, `Zones`, `Leakages`, `Maintenance` sheets.
  - Export requires Super Admin, Water Department Admin or Analyst.
- Omitting `month` uses the last 30 days.

---

## Limitations & security notes

**Functional limitations**

- Simulated readings are labelled. MQTT support is optional and requires an external broker; no physical hardware is bundled.
- Detection is a volumetric balance plus an anomaly signal. Pressure and sensor codes add context but do not localize a leak to a point; `location_hint` is only `zone / pipeline`.
- A detection requires valid input flow or input volume; missing or invalid readings are skipped.
- Duplicate leakage alerts for the same pipeline are suppressed for 30 minutes while an alert is open/acknowledged (events are still recorded).
- `Anomaly` rows are written when a reading has an ML score >= 0.65 or an explainable volume imbalance >= the low threshold; scores are also embedded in leakage explanations.
- Schema creation uses `Base.metadata.create_all`; there is no Alembic migration history.
- The background simulation loop is process-local; running multiple Uvicorn workers would create independent loops.
- Timestamps are stored as naive UTC values.

**Production security**

- Replace `SECRET_KEY` with a long random secret and shorten `ACCESS_TOKEN_EXPIRE_MINUTES`.
- Replace all demo passwords; `POST /api/auth/forgot-password` returns a reset token in the response for demo convenience and must not be used unchanged in production.
- Restrict `CORS_ORIGINS` to trusted HTTPS origins and terminate TLS at a reverse proxy.
- SQLite is suitable for local/demo use; use PostgreSQL for shared deployments and add migrations, backups and connection pooling.
- Consider disabling `/docs`, `/redoc` and `/openapi.json` in production, and add rate limiting, audit retention policies and monitoring.
- The health endpoint is intentionally unauthenticated and exposes only counts/status.
