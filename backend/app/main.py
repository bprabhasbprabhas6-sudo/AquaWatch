"""AquaWatch FastAPI application entry point."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from .config import settings
from .database.base import SessionLocal, init_db
from .routes import (
    alerts,
    analytics,
    anomalies,
    auth,
    leakages,
    logs,
    maintenance,
    pipelines,
    reports,
    sensors,
    simulation,
    tanks,
    users,
    zones,
)
from .services.mqtt_listener import mqtt_running, start_mqtt_listener, stop_mqtt_listener
from .services.realtime import realtime_manager
from .services.simulation import simulation_runner

ROOT_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT_DIR / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    realtime_manager.set_loop(asyncio.get_running_loop())
    init_db()
    if settings.auto_simulate:
        await simulation_runner.start()
    start_mqtt_listener()
    yield
    await simulation_runner.stop()
    stop_mqtt_listener()


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description=(
        "Intelligent Water Leakage & Distribution Monitoring Platform. "
        "Supports simulation mode and live sensor ingestion."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "detail": "Request validation failed",
            "errors": [
                {"location": list(error.get("loc", [])), "message": error.get("msg", "")}
                for error in exc.errors()
            ],
        },
    )


@app.websocket("/ws/dashboard")
async def dashboard_updates(websocket: WebSocket):
    """Push a small refresh signal when readings, alerts or simulation data change."""
    await realtime_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        realtime_manager.disconnect(websocket)


@app.get("/api/health", tags=["System"], summary="Health check")
def health():
    from .models import SensorReading

    with SessionLocal() as db:
        reading_count = db.scalar(select(func.count(SensorReading.id))) or 0
    return {
        "status": "healthy",
        "app": settings.app_name,
        "version": settings.version,
        "database": "connected",
        "sensor_readings": reading_count,
        "simulation_running": simulation_runner.running,
        "mqtt_running": mqtt_running(),
    }


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(zones.router)
app.include_router(pipelines.router)
app.include_router(sensors.router)
app.include_router(leakages.router)
app.include_router(anomalies.router)
app.include_router(alerts.router)
app.include_router(analytics.router)
app.include_router(maintenance.router)
app.include_router(tanks.router)
app.include_router(reports.router)
app.include_router(simulation.router)
app.include_router(logs.router)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND_DIR / "templates" / "index.html")


@app.get("/app", include_in_schema=False)
def app_page():
    return FileResponse(FRONTEND_DIR / "templates" / "index.html")


@app.get("/login", include_in_schema=False)
def login_page():
    return FileResponse(FRONTEND_DIR / "templates" / "login.html")
