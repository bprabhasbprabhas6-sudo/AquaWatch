"""PDF and Excel report generation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import LeakageEvent, MaintenanceRecord, Pipeline, SensorReading, Zone
from .analytics import get_dashboard_kpis


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _period_bounds(month: str | None) -> tuple[datetime, datetime]:
    if month:
        start = datetime.strptime(month, "%Y-%m")
        if start.month == 12:
            end = start.replace(year=start.year + 1, month=1)
        else:
            end = start.replace(month=start.month + 1)
        return start, end
    end = utcnow()
    return end - timedelta(days=30), end


def build_report_data(db: Session, month: str | None = None) -> dict[str, Any]:
    start, end = _period_bounds(month)
    kpis = get_dashboard_kpis(db)

    zones = list(db.scalars(select(Zone)).all())
    pipelines = list(db.scalars(select(Pipeline)).all())
    readings = list(
        db.scalars(
            select(SensorReading).where(
                SensorReading.is_valid.is_(True),
                SensorReading.recorded_at >= start,
                SensorReading.recorded_at < end,
            )
        ).all()
    )

    zone_rows: list[dict[str, Any]] = []
    for zone in zones:
        zone_pipelines = [p for p in pipelines if p.zone_id == zone.id]
        zone_readings = [r for r in readings if r.zone_id == zone.id]
        inp = sum(float(r.volume_in_liters or 0) for r in zone_readings)
        out = sum(float(r.volume_out_liters or 0) for r in zone_readings)
        loss = max(0.0, inp - out)
        zone_rows.append(
            {
                "zone": zone.name,
                "code": zone.code,
                "pipelines": len(zone_pipelines),
                "input_liters": round(inp, 2),
                "consumed_liters": round(out, 2),
                "loss_liters": round(loss, 2),
                "efficiency_pct": round((out / inp * 100) if inp else 0.0, 2),
            }
        )

    leakage_events = list(
        db.scalars(
            select(LeakageEvent)
            .where(LeakageEvent.detected_at >= start, LeakageEvent.detected_at < end)
            .order_by(LeakageEvent.detected_at.desc())
        ).all()
    )
    maintenance = list(
        db.scalars(
            select(MaintenanceRecord)
            .where(MaintenanceRecord.created_at >= start, MaintenanceRecord.created_at < end)
            .order_by(MaintenanceRecord.created_at.desc())
        ).all()
    )
    pipeline_lookup = {p.id: p for p in pipelines}
    zone_lookup = {z.id: z for z in zones}

    return {
        "title": "AquaWatch Water Distribution Report",
        "period": month or f"{start.date().isoformat()} to {end.date().isoformat()}",
        "generated_at": utcnow().isoformat(timespec="seconds"),
        "summary": {
            "total_distributed_liters": kpis["total_distributed_liters"],
            "total_consumed_liters": kpis["total_consumed_liters"],
            "estimated_loss_liters": kpis["estimated_loss_liters"],
            "distribution_efficiency_pct": kpis["distribution_efficiency_pct"],
            "active_leakage_alerts": kpis["active_leakage_alerts"],
            "data_mode": kpis["data_mode"],
        },
        "zones": zone_rows,
        "leakages": [
            {
                "id": event.id,
                "pipeline": pipeline_lookup.get(event.pipeline_id).code
                if event.pipeline_id in pipeline_lookup
                else str(event.pipeline_id),
                "zone": zone_lookup.get(event.zone_id).name
                if event.zone_id in zone_lookup
                else str(event.zone_id),
                "detected_at": event.detected_at.isoformat(timespec="seconds"),
                "loss_percent": round(event.loss_percent, 2),
                "loss_liters": round(event.loss_liters, 2),
                "severity": event.severity,
                "confidence": round(event.confidence, 2),
                "status": event.status,
            }
            for event in leakage_events
        ],
        "maintenance": [
            {
                "id": record.id,
                "pipeline": pipeline_lookup.get(record.pipeline_id).code
                if record.pipeline_id in pipeline_lookup
                else str(record.pipeline_id),
                "title": record.title,
                "priority": record.priority,
                "status": record.status,
                "assigned_to": record.assigned_to or "-",
                "completed_at": record.completed_at.isoformat(timespec="seconds")
                if record.completed_at
                else "-",
            }
            for record in maintenance
        ],
    }


def export_excel(data: dict[str, Any]) -> bytes:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.append(["AquaWatch Water Distribution Report"])
    summary["A1"].font = Font(bold=True, size=14)
    summary.append(["Period", data["period"]])
    summary.append(["Generated", data["generated_at"]])
    summary.append([])
    summary.append(["Metric", "Value"])
    summary["A5"].font = Font(bold=True)
    summary["B5"].font = Font(bold=True)
    for key, value in data["summary"].items():
        summary.append([key.replace("_", " ").title(), value])

    def add_sheet(name: str, headers: list[str], rows: list[dict[str, Any]]) -> None:
        sheet = workbook.create_sheet(name)
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row in rows:
            sheet.append([row.get(header.lower().replace(" ", "_"), "") for header in headers])
        for column_cells in sheet.columns:
            width = max(len(str(cell.value or "")) for cell in column_cells) + 2
            sheet.column_dimensions[column_cells[0].column_letter].width = min(width, 42)

    add_sheet(
        "Zones",
        ["Zone", "Code", "Pipelines", "Input Liters", "Consumed Liters", "Loss Liters", "Efficiency Pct"],
        data["zones"],
    )
    add_sheet(
        "Leakages",
        ["Id", "Pipeline", "Zone", "Detected At", "Loss Percent", "Loss Liters", "Severity", "Confidence", "Status"],
        data["leakages"],
    )
    add_sheet(
        "Maintenance",
        ["Id", "Pipeline", "Title", "Priority", "Status", "Assigned To", "Completed At"],
        data["maintenance"],
    )

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def export_pdf(data: dict[str, Any]) -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=data["title"],
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AquaTitle",
        parent=styles["Title"],
        fontSize=18,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#0f5c6b"),
    )
    section_style = ParagraphStyle(
        "AquaSection",
        parent=styles["Heading2"],
        fontSize=12,
        textColor=colors.HexColor("#0f5c6b"),
        spaceBefore=10,
    )
    normal = styles["BodyText"]

    story: list[Any] = [
        Paragraph(data["title"], title_style),
        Paragraph(f"Period: {data['period']}", normal),
        Paragraph(f"Generated: {data['generated_at']}", normal),
        Spacer(1, 5 * mm),
        Paragraph("Executive Summary", section_style),
    ]

    summary_rows = [["Metric", "Value"]] + [
        [key.replace("_", " ").title(), str(value)] for key, value in data["summary"].items()
    ]
    story.append(_table(summary_rows, [70 * mm, 100 * mm]))
    story.append(Paragraph("Zone Performance", section_style))
    zone_rows = [["Zone", "Pipes", "Consumed L", "Loss L", "Efficiency %"]] + [
        [
            row["zone"],
            str(row["pipelines"]),
            f"{row['consumed_liters']:,.1f}",
            f"{row['loss_liters']:,.1f}",
            f"{row['efficiency_pct']:.1f}",
        ]
        for row in data["zones"]
    ]
    story.append(_table(zone_rows, [52 * mm, 18 * mm, 32 * mm, 30 * mm, 30 * mm]))

    story.append(Paragraph("Leakage Events", section_style))
    leakage_rows = [["ID", "Pipeline", "Severity", "Loss %", "Confidence", "Status"]] + [
        [
            str(row["id"]),
            row["pipeline"],
            row["severity"],
            f"{row['loss_percent']:.1f}",
            f"{row['confidence']:.2f}",
            row["status"],
        ]
        for row in data["leakages"]
    ] or [["-", "No leakage events recorded", "-", "-", "-", "-"]]
    story.append(_table(leakage_rows, [14 * mm, 42 * mm, 26 * mm, 24 * mm, 28 * mm, 28 * mm]))

    story.append(Paragraph("Maintenance Records", section_style))
    maintenance_rows = [["ID", "Pipeline", "Title", "Priority", "Status"]] + [
        [
            str(row["id"]),
            row["pipeline"],
            row["title"],
            row["priority"],
            row["status"],
        ]
        for row in data["maintenance"]
    ] or [["-", "No maintenance records", "-", "-", "-"]]
    story.append(_table(maintenance_rows, [14 * mm, 30 * mm, 72 * mm, 26 * mm, 26 * mm]))

    story.append(Spacer(1, 4 * mm))
    story.append(
        Paragraph(
            "Note: Simulated readings are clearly labelled and are not actual sensor measurements.",
            normal,
        )
    )
    document.build(story)
    return output.getvalue()


def _table(rows: list[list[str]], widths: list[float]) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f5c6b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8c8cc")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef5f6")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table
