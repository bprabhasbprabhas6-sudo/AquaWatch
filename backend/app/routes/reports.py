"""Report JSON and export endpoints."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..database.base import get_db
from ..models import User
from ..services.report_service import build_report_data, export_excel, export_pdf
from ..utils.dependencies import require_roles

router = APIRouter(prefix="/api/reports", tags=["Reports"])

READER_ROLES = (
    "Super Admin",
    "Water Department Admin",
    "Zone Manager",
    "Maintenance Team",
    "Analyst",
    "General User",
)
EXPORT_ROLES = ("Super Admin", "Water Department Admin", "Analyst")


def _report(db: Session, month: str | None) -> dict:
    try:
        return build_report_data(db, month)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="month must use YYYY-MM format") from exc


@router.get("/monthly")
def monthly_report(
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    return _report(db, month)


@router.get("/leakage")
def leakage_report(
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*READER_ROLES)),
):
    data = _report(db, month)
    return {
        "title": "AquaWatch Leakage Report",
        "period": data["period"],
        "generated_at": data["generated_at"],
        "summary": {
            "active_leakage_alerts": data["summary"]["active_leakage_alerts"],
            "total_leakage_events": len(data["leakages"]),
        },
        "leakages": data["leakages"],
    }


@router.get("/export")
def export_report(
    format: str = Query("pdf", pattern="^(pdf|xlsx)$"),
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(*EXPORT_ROLES)),
):
    data = _report(db, month)
    filename = f"AquaWatch-Report-{month or 'latest'}"
    if format == "pdf":
        content = export_pdf(data)
        media_type = "application/pdf"
        filename += ".pdf"
    else:
        content = export_excel(data)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename += ".xlsx"
    return StreamingResponse(
        iter([content]),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{quote(filename)}"'},
    )
