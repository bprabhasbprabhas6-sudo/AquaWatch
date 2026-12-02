# 10-minute faculty demo guide

This walkthrough uses the seeded demo database and the `admin` account. Start the app first:

```powershell
python -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

Open <http://127.0.0.1:8000/> in a browser and keep <http://127.0.0.1:8000/docs> in another tab. Commands below use bash-style curl; the same requests can be executed from `/docs` after clicking **Authorize**.

---

## 0–1 min · Log in

Browser: open `/login`, sign in with `admin` / `Admin@123`.

API:

```bash
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"Admin@123"}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
echo "$TOKEN"
```

`POST /api/auth/login` returns the bearer token and the user's role (`Super Admin`). Use `Authorization: Bearer $TOKEN` on every call below.

> Other useful accounts: `water_admin/Water@123`, `zone_manager/Zone@123`, `maintenance/Maintain@123`, `analyst/Analyst@123`, `viewer/Viewer@123` (read-only).

---

## 1–2 min · Dashboard KPIs

Browser: `/` or `/app` — point out the KPI cards, water-loss/pressure charts, network map and tank levels.

API:

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/analytics/dashboard
```

Key fields: `total_distributed_liters`, `total_consumed_liters`, `estimated_loss_liters`, `distribution_efficiency_pct`, `active_leakage_alerts`, `active_pipelines`, `average_tank_level_pct`, `data_mode`.

**Talking point:** with seeded data, `data_mode` should be `Simulation Mode`. All sample readings are labelled `source="simulation"`; nothing here is presented as real telemetry.

Optional supporting views: `/api/analytics/water-loss`, `/api/analytics/pressure`, `/api/analytics/maintenance-priorities`, `/api/analytics/network-map`.

---

## 2–3 min · Inspect an existing leakage explanation

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/leakages?severity=high&limit=5"
```

Pick an event id from the response, then:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8000/api/leakages/EVENT_ID
```

Show the `explanation` object: `loss_percent`, `loss_liters`, `sustained_abnormal_readings`, `average_pressure_bar`, `pressure_variation_bar`, `anomaly_score`, `reasons`, `sensor_codes`, `location_hint` and the disclaimer.

**Talking point:** the evidence is a volume imbalance plus supporting signals. The hint is a zone/pipeline section, **not a guaranteed physical leak location**.

---

## 3–5 min · Find B-102 and submit an abnormal reading

First resolve the pipeline id (normally `3` in a freshly seeded DB):

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/pipelines
```

Look for `"code": "B-102"` (`Central Trunk Main`, zone `Z-B`). Substitute its actual `id` below if it is not `3`.

**Exact sample abnormal reading JSON:**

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

Via `/docs`: open `POST /api/sensors/readings`, click **Try it out**, paste the JSON above, and execute.

Via curl:

```bash
curl -X POST http://127.0.0.1:8000/api/sensors/readings \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
        "pipeline_id": 3,
        "flow_in_lpm": 180,
        "flow_out_lpm": 120,
        "pressure_bar": 1.2,
        "source": "manual",
        "notes": "Faculty demo: abnormal reading for B-102"
      }'
```

Expected result: `201` with `reading.is_valid = true`, `quality_flag = "ok"`, and a `detection` object showing about **33.3 % loss** (180 → 120 L/min), severity `high` by default (threshold 25 %), and `is_leak: true`. Submission automatically analyzes a 120-minute window; an event and normally a new alert are created. If an alert for B-102 is already open, `created` is `false` because of 30-minute duplicate suppression, but the event is still recorded.

**Talking point:** `source: "manual"` distinguishes this from simulation data in analytics and reports.

---

## 5–6 min · Run an explicit analysis

```bash
curl -X POST http://127.0.0.1:8000/api/leakages/analyze \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"pipeline_id": 3, "minutes": 120}'
```

For a preview without writing anything, add `"dry_run": true`.

Response shape: `{"results": [{...}]}` with `readings_analyzed`, `input_volume_liters`, `output_volume_liters`, `loss_liters`, `loss_percent`, `severity`, `confidence`, `method`, `anomaly_score`, `reasons`, `location_hint`, `is_leak`, `event_id`, `alert_id`, `created`.

**Talking point:** severity comes from configurable thresholds (8 / 15 / 25 / 35 %); confidence is a heuristic based on loss, persistence, pressure variation and the anomaly score.

---

## 6–7 min · Acknowledge the alert

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/alerts?status=open&limit=10"
```

Take the relevant alert id (or use the `alert_id` from the analysis response):

```bash
curl -X PATCH http://127.0.0.1:8000/api/alerts/ALERT_ID \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "acknowledged"}'
```

The response shows `status: "acknowledged"`, `acknowledged_at` and the acting user is recorded in `SystemLog`. Later, `{"status":"resolved"}` also marks the linked leakage event resolved.

---

## 7–8 min · Create and update maintenance work

Create:

```bash
curl -X POST http://127.0.0.1:8000/api/maintenance \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
        "pipeline_id": 3,
        "alert_id": ALERT_ID,
        "title": "Inspect B-102 inlet and outlet meters",
        "priority": "high",
        "status": "scheduled",
        "assigned_to": "Maintenance Team"
      }'
```

Replace `ALERT_ID` with the numeric id (no quotes). Then update using the returned record id:

```bash
curl -X PATCH http://127.0.0.1:8000/api/maintenance/RECORD_ID \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "in_progress"}'

curl -X PATCH http://127.0.0.1:8000/api/maintenance/RECORD_ID \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"status": "completed", "resolution_summary": "Meter drift confirmed; outlet meter recalibrated."}'
```

Status changes stamp `started_at` / `completed_at`. Verify with `GET /api/maintenance?pipeline_id=3`.

---

## 8–9 min · Export a report

JSON preview:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/reports/leakage?month=$(date +%Y-%m)"
```

PDF and XLSX downloads (Super Admin, Water Department Admin or Analyst):

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/reports/export?format=pdf" \
  -o AquaWatch-Report.pdf

curl -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8000/api/reports/export?format=xlsx" \
  -o AquaWatch-Report.xlsx
```

Show the executive summary, zone table, leakage events and the simulation disclaimer in the PDF; show the four sheets in Excel. Omitting `month` covers the last 30 days.

---

## 9–10 min · Start / stop simulation

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/simulation/status

# Produce one immediate tick for all active pipelines
curl -X POST -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8000/api/simulation/tick

# Start background ticks (or set AQUAWATCH_AUTO_SIMULATE=true at startup)
curl -X POST -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8000/api/simulation/start

curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/simulation/status

curl -X POST -H "Authorization: Bearer $TOKEN" \
  http://127.0.0.1:8000/api/simulation/stop
```

Background ticks occur every `SIMULATION_INTERVAL_SECONDS` (default 10 s) and re-analyze active pipelines over 180 minutes. `start`/`stop` require Super Admin or Water Department Admin. All generated rows have `source="simulation"`.

---

## Demo checklist / recovery notes

- ✅ Login → KPIs → event explanation → manual reading → analysis → alert → maintenance → export → simulation.
- If B-102 is not id `3`, use the id returned by `GET /api/pipelines`.
- If no new alert appears, check `created: false` (duplicate suppression) and open an existing alert from `GET /api/alerts?status=open`.
- To reset the demo completely, stop the server, delete `data/aquawatch.db`, and restart: seeding recreates users, assets and sample history.
- Faculty takeaway: the platform explains *why* a pipeline section is suspicious, but field inspection is required to locate the leak.

---

## Optional · Live MQTT hardware demo

If a broker is available, copy `.env.example` to `.env`, set `MQTT_ENABLED=true` and the broker details, install requirements (includes `paho-mqtt`), then restart. Publish to `aquawatch/sensors/FI-B-102/readings`:

```bash
mosquitto_pub -h localhost -t aquawatch/sensors/FI-B-102/readings \
  -m '{"flow_in":180,"flow_out":120,"pressure":1.2,"volume_in":10800,"volume_out":7200,"source":"live"}'
```

The dashboard KPI badge changes toward `Mixed Mode`/`Live Monitoring Mode`, and automatic detection behaves exactly as for a REST reading. Check `GET /api/health` for `mqtt_running: true`.
