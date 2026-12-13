# wilmapoller

Syncs Wilma messages, lesson marks ("tuntimerkinnät") and exams for every student of a guardian account into Postgres, using [wilhelmina](https://github.com/frwickst/pywilma). Serves a small read-only web UI and a plain-text digest for an AI agent.

- `GET /`: exams (upcoming and past with grades), messages and lesson marks. Opening a message marks it read here.
- `GET /m/{student_id}/{id}`: one message.
- `GET /api/digest`: the latest exams, messages and marks as stable plain text. The text changes only when new data arrives.

Sending messages is out of scope; use the real Wilma for that.

## Things to know

- **Every sync logs in, and Wilma allows one session per account**, so each sync logs out the Wilma mobile app. Syncs run at `SYNC_TIMES` (default `07:30,15:30,20:00`, local time) and once at startup.
- **Syncing marks new messages as read in Wilma**, because fetching a message's content does that. Read status is tracked in this app instead.
- Lesson marks are read from the last four weeks on every sync and kept forever. Exams of the current courses are updated in place when their info or grade changes.
- Wilma content is shown as escaped plain text, never as HTML.
- No authentication: expose the port only to a trusted network.

## Configuration

Copy `sample.env` to `.env`. The database and user must exist; tables are created on start.

```sql
CREATE USER wilma WITH PASSWORD '...';
CREATE DATABASE wilma OWNER wilma;
```

## Run

```bash
docker run --env-file .env -p 8080:8080 ghcr.io/mokso/wilmapoller:latest
```

Tests: `pytest test_app.py` (Python 3.14).
