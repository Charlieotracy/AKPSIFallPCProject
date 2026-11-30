"""Minimal RFC 5545 VEVENT for a verified reservation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.db.models import ReservationRow


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", r"\;").replace(",", "\\,").replace("\n", "\\n")


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def reservation_ics(reservation: ReservationRow, *, now: datetime | None = None) -> str:
    end = reservation.ends_at or reservation.starts_at + timedelta(hours=2)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Jev UW//Scheduling assistant//EN",
        "BEGIN:VEVENT",
        f"UID:{reservation.id}@jev-uw",
        f"DTSTAMP:{_stamp(now or datetime.now(UTC))}",
        f"DTSTART:{_stamp(reservation.starts_at)}",
        f"DTEND:{_stamp(end)}",
        f"SUMMARY:{_escape(reservation.title)}",
        f"DESCRIPTION:{_escape('Confirmation ' + reservation.confirmation_code)}",
    ]
    if reservation.location:
        lines.append(f"LOCATION:{_escape(reservation.location)}")
    lines += ["END:VEVENT", "END:VCALENDAR", ""]
    return "\r\n".join(lines)
