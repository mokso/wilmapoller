"""Wilma poller: syncs messages and lesson marks into Postgres, serves a small read UI and a digest for Hermes."""
import asyncio
import datetime as dt
import html
import logging
import os
from zoneinfo import ZoneInfo

import asyncpg
from aiohttp import web
from wilhelmina import AttendanceRange, WilmaClient

log = logging.getLogger("wilmapoller")
TZ = ZoneInfo(os.getenv("TZ", "Europe/Helsinki"))
# Every login logs out the Wilma mobile app, so sync only a few times a day.
SYNC_TIMES = [dt.time.fromisoformat(t.strip()) for t in os.getenv("SYNC_TIMES", "07:30,15:30,20:00").split(",")]
DIGEST_MESSAGES = int(os.getenv("DIGEST_MESSAGES", "15"))
DIGEST_MARKS = int(os.getenv("DIGEST_MARKS", "30"))
DIGEST_EXAMS = int(os.getenv("DIGEST_EXAMS", "15"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    student_id text NOT NULL,
    id integer NOT NULL,
    student text NOT NULL,
    sent_at timestamp NOT NULL,
    sender text NOT NULL,
    subject text NOT NULL,
    content text NOT NULL,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz,
    PRIMARY KEY (student_id, id)
);
CREATE TABLE IF NOT EXISTS marks (
    student_id text NOT NULL,
    key text NOT NULL,
    student text NOT NULL,
    date date NOT NULL,
    hour integer,
    code text NOT NULL,
    description text NOT NULL,
    color text,
    course text,
    teacher text,
    comment text,
    first_seen timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, key)
);
CREATE TABLE IF NOT EXISTS exams (
    student_id text NOT NULL,
    id integer NOT NULL,
    student text NOT NULL,
    date date NOT NULL,
    title text NOT NULL,
    course text NOT NULL,
    info text,
    grade text,
    verbal_grade text,
    teachers text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (student_id, id)
);
"""


def next_run(now: dt.datetime, times: list[dt.time]) -> dt.datetime:
    """The first sync time strictly after `now` (aware, in now's timezone)."""
    for day in (now.date(), now.date() + dt.timedelta(days=1)):
        for t in sorted(times):
            candidate = dt.datetime.combine(day, t, tzinfo=now.tzinfo)
            if candidate > now:
                return candidate
    raise ValueError("SYNC_TIMES is empty")


def message_text(msg) -> str:
    """Message body plus its replies as plain markdown text."""
    parts = [msg.content_markdown if msg.content_html else ""]
    for r in msg.reply_list:
        parts.append(f"--- Vastaus: {r.sender} {r.timestamp}\n{r.content_markdown if r.content_html else ''}")
    return "\n\n".join(parts)


async def sync(pool: asyncpg.Pool) -> None:
    async with WilmaClient(os.environ["WILMA_URL"]) as client:
        await client.login(os.environ["WILMA_USERNAME"], os.environ["WILMA_PASSWORD"])
        for student in await client.get_students():
            sid = student.user_id
            known = {r["id"] for r in await pool.fetch("SELECT id FROM messages WHERE student_id=$1", sid)}
            new = [m for m in await client.get_messages(user_id=sid) if m.id not in known]
            for m in new:
                full = await client.get_message_content(m.id, user_id=sid)  # marks it read in Wilma
                await pool.execute(
                    "INSERT INTO messages (student_id, id, student, sent_at, sender, subject, content)"
                    " VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT DO NOTHING",
                    sid, m.id, student.name, m.format_timestamp(), m.sender or full.sender,
                    m.subject, message_text(full),
                )
            report = await client.get_attendance(AttendanceRange.FOUR_WEEKS, user_id=sid)
            for k in report.marks:
                await pool.execute(
                    "INSERT INTO marks (student_id, key, student, date, hour, code, description, color, course, teacher, comment)"
                    " VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) ON CONFLICT DO NOTHING",
                    sid, k.key, student.name, k.date, k.hour, k.type.code, k.type.description,
                    k.type.color, k.course, k.teacher, k.comment or k.clarification,
                )
            exams = await client.get_exams(user_id=sid)
            for x in exams:  # info and grade change over time, so update in place
                await pool.execute(
                    "INSERT INTO exams (student_id, id, student, date, title, course, info, grade, verbal_grade, teachers)"
                    " VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) ON CONFLICT (student_id, id) DO UPDATE SET"
                    " date=EXCLUDED.date, title=EXCLUDED.title, course=EXCLUDED.course, info=EXCLUDED.info,"
                    " grade=EXCLUDED.grade, verbal_grade=EXCLUDED.verbal_grade, teachers=EXCLUDED.teachers, updated_at=now()"
                    " WHERE (exams.date, exams.title, exams.info, exams.grade, exams.verbal_grade, exams.teachers)"
                    " IS DISTINCT FROM (EXCLUDED.date, EXCLUDED.title, EXCLUDED.info, EXCLUDED.grade, EXCLUDED.verbal_grade, EXCLUDED.teachers)",
                    sid, x.id, student.name, x.date, x.title, x.course, x.info, x.grade, x.verbal_grade,
                    ", ".join(x.teacher_names),
                )
            log.info("%s: %d new messages, %d marks, %d exams", student.name, len(new), len(report.marks), len(exams))


async def scheduler(app: web.Application) -> None:
    while True:
        try:
            await sync(app["pool"])
            app["status"]["ok"] = dt.datetime.now(TZ)
        except Exception:
            log.exception("sync failed")
            app["status"]["failed"] = dt.datetime.now(TZ)
        wake = next_run(dt.datetime.now(TZ), SYNC_TIMES)
        log.info("next sync %s", wake.isoformat())
        await asyncio.sleep((wake - dt.datetime.now(TZ)).total_seconds())


async def lifecycle(app: web.Application):
    app["pool"] = await asyncpg.create_pool(
        host=os.environ["POSTGRES_SERVER"], database=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"],
    )
    await app["pool"].execute(SCHEMA)
    task = asyncio.create_task(scheduler(app))
    yield
    task.cancel()
    await app["pool"].close()


# --- read UI. All Wilma text is escaped and shown as plain text: messages are untrusted HTML.
e = html.escape
PAGE = """<!doctype html><html lang="fi"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Wilma</title><style>body{{font:16px system-ui;max-width:52rem;margin:1rem auto;padding:0 1rem}}
table{{border-collapse:collapse;width:100%}}td{{padding:.3rem;border-bottom:1px solid #ddd;vertical-align:top}}
.unread a{{font-weight:700}}pre{{white-space:pre-wrap;font:inherit}}.dot{{display:inline-block;width:.8em;height:.8em;border-radius:50%}}
</style><body>{body}</body></html>"""


async def index(request: web.Request) -> web.Response:
    pool = request.app["pool"]
    msgs = await pool.fetch("SELECT * FROM messages ORDER BY sent_at DESC LIMIT 100")
    marks = await pool.fetch("SELECT * FROM marks ORDER BY date DESC, hour DESC NULLS LAST LIMIT 100")
    rows = "".join(
        f'<tr class="{"" if m["read_at"] else "unread"}"><td>{m["sent_at"]:%d.%m. %H:%M}</td><td>{e(m["student"])}</td>'
        f'<td>{e(m["sender"])}</td><td><a href="/m/{e(m["student_id"])}/{m["id"]}">{e(m["subject"])}</a></td></tr>'
        for m in msgs
    )
    mrows = "".join(
        f'<tr><td>{k["date"]:%d.%m.}</td><td>{k["hour"] or ""}</td><td>{e(k["student"])}</td>'
        f'<td><span class="dot" style="background:{e(k["color"] or "#999")}"></span> {e(k["description"])}</td>'
        f'<td>{e(k["course"] or "")}</td><td>{e(k["comment"] or "")}</td></tr>'
        for k in marks
    )
    upcoming = await pool.fetch("SELECT * FROM exams WHERE date >= current_date ORDER BY date, id")
    past = await pool.fetch("SELECT * FROM exams WHERE date < current_date ORDER BY date DESC, id LIMIT 30")
    xrow = lambda x: (  # noqa: E731
        f'<tr><td>{x["date"]:%d.%m.}</td><td>{e(x["student"])}</td><td>{e(x["title"])}</td>'
        f'<td>{e(x["info"] or "")}</td><td><b>{e(x["grade"] or "")}</b> {e(x["verbal_grade"] or "")}</td></tr>'
    )
    xrows = (f'<tr><th colspan="5" align="left">Tulevat</th></tr>{"".join(map(xrow, upcoming))}'
             f'<tr><th colspan="5" align="left">Menneet</th></tr>{"".join(map(xrow, past))}')
    st = request.app["status"]
    ok, failed = st.get("ok"), st.get("failed")
    status = f"Wilma päivitetty {ok:%d.%m. %H:%M}" if ok else "Wilmaa ei ole vielä synkattu"
    if failed and (not ok or failed > ok):
        status += f' · <b style="color:#c00">synkka epäonnistui {failed:%d.%m. %H:%M}, katso lokit</b>'
    body = (f"<p>{status}</p><h1>Kokeet</h1><table>{xrows}</table><h1>Viestit</h1><table>{rows}</table>"
            f"<h1>Tuntimerkinnät</h1><table>{mrows}</table>")
    return web.Response(text=PAGE.format(body=body), content_type="text/html")


async def message(request: web.Request) -> web.Response:
    pool = request.app["pool"]
    sid, mid = request.match_info["sid"], int(request.match_info["id"])
    m = await pool.fetchrow(
        "UPDATE messages SET read_at=coalesce(read_at, now()) WHERE student_id=$1 AND id=$2 RETURNING *", sid, mid
    )
    if not m:
        raise web.HTTPNotFound()
    body = (f'<p><a href="/">← takaisin</a></p><h1>{e(m["subject"])}</h1>'
            f'<p>{e(m["sender"])} · {m["sent_at"]:%d.%m.%Y %H:%M} · {e(m["student"])}</p><pre>{e(m["content"])}</pre>')
    return web.Response(text=PAGE.format(body=body), content_type="text/html")


def format_digest(msgs, marks, exams) -> str:
    """Stable plain-text listing: Hermes' monitor runs the LLM only when this text changes."""
    out = ["# Kokeet"]
    for x in exams:
        grade = " | arvosana: " + " ".join(g for g in (x["grade"], x["verbal_grade"]) if g) if x["grade"] or x["verbal_grade"] else ""
        info = f" | {x['info']}" if x["info"] else ""
        out.append(f"- {x['date']:%Y-%m-%d} | {x['student']} | {x['title']}{info}{grade}")
    out.append("\n# Viestit")
    for m in msgs:
        out.append(f"\n## {m['sent_at']:%Y-%m-%d %H:%M} | {m['student']} | {m['sender']} | {m['subject']}\n{m['content'][:2000]}")
    out.append("\n# Tuntimerkinnät")
    for k in marks:
        hour = f" {k['hour']}. tunti" if k["hour"] else ""
        extra = " | ".join(x for x in (k["course"], k["teacher"], k["comment"]) if x)
        out.append(f"- {k['date']:%Y-%m-%d}{hour} | {k['student']} | {k['description']} ({k['code']}) | {extra}")
    return "\n".join(out) + "\n"


async def digest(request: web.Request) -> web.Response:
    pool = request.app["pool"]
    msgs = await pool.fetch("SELECT * FROM messages ORDER BY sent_at DESC, id DESC LIMIT $1", DIGEST_MESSAGES)
    marks = await pool.fetch("SELECT * FROM marks ORDER BY date DESC, hour DESC NULLS LAST, key LIMIT $1", DIGEST_MARKS)
    # Newest by date, so the listing only changes when an exam is added or edited, not as days pass.
    exams = await pool.fetch("SELECT * FROM exams ORDER BY date DESC, id LIMIT $1", DIGEST_EXAMS)
    return web.Response(text=format_digest(msgs, marks, exams))


def make_app() -> web.Application:
    app = web.Application()
    app["status"] = {}  # last sync ok/failed times; a dict so it can change after startup
    app.cleanup_ctx.append(lifecycle)
    app.add_routes([web.get("/", index), web.get("/m/{sid}/{id:\\d+}", message), web.get("/api/digest", digest)])
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    web.run_app(make_app(), port=int(os.getenv("PORT", "8080")))
