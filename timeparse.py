"""Разбор времени для напоминаний.

Понимает:
  30m / 30м / 30мин, 2h / 2ч, 1d / 1д, 1ч30м       — через сколько
  18:30                                            — сегодня (или завтра, если время прошло)
  завтра 9:00 / tomorrow 9:00 / послезавтра 10:00
  05.12 10:00 / 05.12.2026 10:00 / 2026-12-05 10:00
  каждый день 9:00 / daily 9:00                     — повтор каждый день
"""
import re
from datetime import datetime, timedelta, tzinfo

_UNITS = {"m": 1, "м": 1, "мин": 1, "min": 1,
          "h": 60, "ч": 60, "час": 60,
          "d": 1440, "д": 1440, "дн": 1440}
_REL = re.compile(r"^((?:\d+\s*(?:мин|min|час|дн|m|м|h|ч|d|д)\s*)+)(?=\s|$)", re.I)
_PART = re.compile(r"(\d+)\s*(мин|min|час|дн|m|м|h|ч|d|д)", re.I)
_TIME = re.compile(r"^(\d{1,2})[:.](\d{2})(?=\s|$)")
_DATE = re.compile(r"^(?:(\d{4})-(\d{1,2})-(\d{1,2})|(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?)\s+")


class ParseError(ValueError):
    pass


def parse(text: str, now: datetime, tz: tzinfo) -> tuple[datetime, str | None, str]:
    """Возвращает (когда, повтор или None, текст напоминания)."""
    s = text.strip()
    now = now.astimezone(tz)
    repeat = None

    m = re.match(r"^(каждый день|ежедневно|daily|every day)\s+", s, re.I)
    if m:
        repeat = "daily"
        s = s[m.end():]

    m = _REL.match(s)
    if m and not repeat:
        minutes = sum(int(n) * _UNITS[u.lower()] for n, u in _PART.findall(m.group(1)))
        return now + timedelta(minutes=minutes), None, _body(s[m.end():])

    day = now.date()
    explicit_day = False
    m = re.match(r"^(послезавтра|завтра|tomorrow|сегодня|today)\s+", s, re.I)
    if m:
        word = m.group(1).lower()
        day += timedelta(days={"послезавтра": 2, "завтра": 1, "tomorrow": 1}.get(word, 0))
        explicit_day = True
        s = s[m.end():]
    else:
        m = _DATE.match(s)
        if m:
            if m.group(1):
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                d, mo = int(m.group(4)), int(m.group(5))
                y = int(m.group(6)) if m.group(6) else now.year
            try:
                day = datetime(y, mo, d).date()
            except ValueError as e:
                raise ParseError("неверная дата") from e
            if not m.group(1) and not m.group(6) and day < now.date():
                day = day.replace(year=now.year + 1)
            explicit_day = True
            s = s[m.end():]

    m = _TIME.match(s)
    if not m:
        raise ParseError("не понял время")
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        raise ParseError("неверное время")
    when = datetime(day.year, day.month, day.day, h, mi, tzinfo=tz)
    if when <= now:
        if explicit_day:
            raise ParseError("это время уже прошло")
        when += timedelta(days=1)
    return when, repeat, _body(s[m.end():])


def _body(rest: str) -> str:
    rest = rest.strip()
    if not rest:
        raise ParseError("нет текста напоминания")
    return rest
