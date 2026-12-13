import datetime as dt
from zoneinfo import ZoneInfo

from app import format_digest, next_run

TZ = ZoneInfo("Europe/Helsinki")
TIMES = [dt.time(20, 0), dt.time(7, 30), dt.time(15, 30)]


def test_next_run_same_day():
    assert next_run(dt.datetime(2026, 12, 14, 8, 0, tzinfo=TZ), TIMES) == dt.datetime(2026, 12, 14, 15, 30, tzinfo=TZ)


def test_next_run_exact_time_moves_on():
    assert next_run(dt.datetime(2026, 12, 14, 15, 30, tzinfo=TZ), TIMES) == dt.datetime(2026, 12, 14, 20, 0, tzinfo=TZ)


def test_next_run_wraps_to_tomorrow():
    assert next_run(dt.datetime(2026, 12, 14, 21, 0, tzinfo=TZ), TIMES) == dt.datetime(2026, 12, 15, 7, 30, tzinfo=TZ)


def test_digest_is_stable_and_complete():
    msgs = [{"sent_at": dt.datetime(2026, 12, 14, 9, 5), "student": "Aino", "sender": "Opettaja",
             "subject": "Retki", "content": "Eväät mukaan"}]
    marks = [{"date": dt.date(2026, 12, 14), "hour": 2, "student": "Aino", "description": "Läksyt tekemättä",
              "code": "L", "course": "MA", "teacher": None, "comment": None}]
    out = format_digest(msgs, marks)
    assert out == format_digest(msgs, marks)
    assert "2026-12-14 09:05 | Aino | Opettaja | Retki\nEväät mukaan" in out
    assert "- 2026-12-14 2. tunti | Aino | Läksyt tekemättä (L) | MA" in out
