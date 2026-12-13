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
    exams = [
        {"date": dt.date(2026, 12, 18), "student": "Aino", "title": "Matematiikka", "info": "Luvut 1-3",
         "grade": None, "verbal_grade": None},
        {"date": dt.date(2026, 12, 1), "student": "Aino", "title": "Englanti", "info": None,
         "grade": "9", "verbal_grade": "Hyvä työ"},
    ]
    out = format_digest(msgs, marks, exams)
    assert out == format_digest(msgs, marks, exams)
    assert "- 2026-12-18 | Aino | Matematiikka | Luvut 1-3\n" in out
    assert "- 2026-12-01 | Aino | Englanti | arvosana: 9 Hyvä työ\n" in out
    assert "2026-12-14 09:05 | Aino | Opettaja | Retki\nEväät mukaan" in out
    assert "- 2026-12-14 2. tunti | Aino | Läksyt tekemättä (L) | MA" in out
