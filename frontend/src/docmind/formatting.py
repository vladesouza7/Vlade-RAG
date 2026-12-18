"""Number, size and date formats in Brazilian Portuguese (Jinja filters)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    LOCAL_TZ = ZoneInfo("America/Sao_Paulo")
except ZoneInfoNotFoundError:  # a system without tzdata
    LOCAL_TZ = UTC  # type: ignore[assignment]

MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def number(n: int | float | None) -> str:
    """1234567 -> '1.234.567'; 1.5 -> '1,5'."""
    if n is None:
        return "—"
    if isinstance(n, float) and not n.is_integer():
        return f"{n:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{int(n):,}".replace(",", ".")


def plural(n: int | None, one: str, many: str) -> str:
    n = n or 0
    return f"{number(n)} {one if n == 1 else many}"


def file_size(n: int | None) -> str:
    if n is None:
        return "—"
    units = ["B", "KB", "MB", "GB", "TB"]
    value, i = float(n), 0
    while value >= 1024 and i < len(units) - 1:
        value /= 1024
        i += 1
    text = number(round(value, 1) if i else round(value))
    return f"{text} {units[i]}"


def parse_time(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def when(s: str | None, now: datetime | None = None) -> str:
    """'Hoje, 14:05', 'Ontem, 09:10' or '03 dez 2026, 14:05'."""
    d = parse_time(s)
    if d is None:
        return "—"
    d = d.astimezone(LOCAL_TZ)
    today = (now or datetime.now(UTC)).astimezone(LOCAL_TZ).date()
    time = d.strftime("%H:%M")
    if d.date() == today:
        return f"Hoje, {time}"
    if d.date() == today - timedelta(days=1):
        return f"Ontem, {time}"
    return f"{d.day:02d} {MONTHS[d.month - 1]} {d.year}, {time}"
