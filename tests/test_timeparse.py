import sys, pathlib
from datetime import datetime
from zoneinfo import ZoneInfo
import pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from timeparse import parse, ParseError

TZ = ZoneInfo("Europe/Moscow")
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=TZ)

def p(s):
    return parse(s, NOW, TZ)

def test_relative():
    assert p("30m чай")[0] == datetime(2026, 12, 1, 15, 30, tzinfo=TZ)
    assert p("1ч30м позвонить")[0] == datetime(2026, 12, 1, 16, 30, tzinfo=TZ)
    assert p("2 дн отчёт")[0] == datetime(2026, 12, 3, 15, 0, tzinfo=TZ)
    assert p("30m чай")[2] == "чай"

def test_clock():
    assert p("18:30 ужин")[0] == datetime(2026, 12, 1, 18, 30, tzinfo=TZ)
    assert p("9:00 зарядка")[0] == datetime(2026, 12, 2, 9, 0, tzinfo=TZ)  # уже прошло → завтра

def test_days():
    assert p("завтра 9:00 врач")[0] == datetime(2026, 12, 2, 9, 0, tzinfo=TZ)
    assert p("05.12 10:00 встреча")[0] == datetime(2026, 12, 5, 10, 0, tzinfo=TZ)
    assert p("2027-01-10 08:15 рейс")[0] == datetime(2027, 1, 10, 8, 15, tzinfo=TZ)
    assert p("01.11 10:00 годовщина")[0].year == 2027

def test_daily():
    when, rep, text = p("каждый день 8:00 витамины")
    assert rep == "daily" and text == "витамины"
    assert when == datetime(2026, 12, 2, 8, 0, tzinfo=TZ)

def test_errors():
    for bad in ["чай", "25:00 x", "30m", "сегодня 10:00 x", "31.02 10:00 x"]:
        with pytest.raises(ParseError):
            p(bad)
