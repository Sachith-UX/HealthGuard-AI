"""SQLite storage. Numbers and notes, plus one face picture for the 3D body if the person takes one."""
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta

from .config import DEFAULTS

SCHEMA = """
CREATE TABLE IF NOT EXISTS minutes(
  ts INTEGER PRIMARY KEY, present INTEGER, watched_s REAL, face_s REAL, blinks INTEGER,
  long_closed_s REAL, yawns INTEGER, distance_cm REAL, posture_bad REAL, phone_frac REAL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, kind TEXT, value REAL, note TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, kind TEXT, title TEXT, message TEXT, spoken INTEGER);
CREATE TABLE IF NOT EXISTS checkups(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, kind TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS ix_alerts_ts ON alerts(ts);
"""


def day_bounds(day=None):
    """Local midnight to the next local midnight, as unix seconds."""
    d = (day or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(d.timestamp()), int((d + timedelta(days=1)).timestamp())


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("PRAGMA journal_mode=WAL; PRAGMA secure_delete=ON;" + SCHEMA)

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        with self.lock, self.db:
            return self.db.execute(sql, args).lastrowid

    # settings -------------------------------------------------------------
    def settings(self):
        saved = {r["key"]: json.loads(r["value"]) for r in self.q("SELECT * FROM settings")}
        out = {k: saved.get(k, v) for k, v in DEFAULTS.items()}
        out["profile"] = {**DEFAULTS["profile"], **(saved.get("profile") or {})}
        return out

    def save_settings(self, changes):
        for key, value in changes.items():
            if key in DEFAULTS:
                self.x("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value)))

    # writing --------------------------------------------------------------
    def add_minute(self, ts, m):
        self.x("INSERT OR REPLACE INTO minutes VALUES(?,?,?,?,?,?,?,?,?,?)",
               (int(ts) // 60 * 60, int(m["present"]), m.get("watched_s", 0), m.get("face_s", 0),
                m.get("blinks", 0), m.get("long_closed_s", 0), m.get("yawns", 0),
                m.get("distance_cm"), m.get("posture_bad"), m.get("phone_frac", 0)))

    def add_event(self, kind, value=1, note="", source="you", ts=None):
        return self.x("INSERT INTO events(ts,kind,value,note,source) VALUES(?,?,?,?,?)",
                      (int(ts or time.time()), kind, value, note, source))

    def add_alert(self, kind, title, message, spoken, ts=None):
        return self.x("INSERT INTO alerts(ts,kind,title,message,spoken) VALUES(?,?,?,?,?)",
                      (int(ts or time.time()), kind, title, message, int(spoken)))

    def add_checkup(self, kind, data, ts=None):
        return self.x("INSERT INTO checkups(ts,kind,data) VALUES(?,?,?)",
                      (int(ts or time.time()), kind, json.dumps(data)))

    def checkups(self, kind, limit=60):
        rows = self.q("SELECT * FROM checkups WHERE kind=? ORDER BY ts DESC LIMIT ?", (kind, limit))
        return [{"ts": r["ts"], **json.loads(r["data"])} for r in rows]

    def add_outcomes(self, checkup_id, outcomes):
        rows = self.q("SELECT data FROM checkups WHERE id=? AND kind='screen'", (checkup_id,))
        if rows:
            self.x("UPDATE checkups SET data=? WHERE id=?", (json.dumps({**json.loads(rows[0]["data"]), "outcomes": outcomes}), checkup_id))

    # reading --------------------------------------------------------------
    def day_summary(self, day=None):
        a, b = day_bounds(day)
        m = self.q("""SELECT COUNT(*) n, SUM(present) screen, SUM(face_s) face, SUM(blinks) blinks,
                      SUM(long_closed_s) closed, SUM(yawns) yawns, AVG(distance_cm) distance,
                      AVG(posture_bad) posture, SUM(phone_frac) phone
                      FROM minutes WHERE ts>=? AND ts<?""", (a, b))[0]
        ev = {r["kind"]: r for r in self.q(
            "SELECT kind, SUM(value) total, COUNT(*) n FROM events WHERE ts>=? AND ts<? GROUP BY kind", (a, b))}

        def total(kind):
            return ev.get(kind, {}).get("total") or 0
        face = m["face"] or 0
        return {
            "date": datetime.fromtimestamp(a).strftime("%Y-%m-%d"),
            "tracked": m["n"] or 0,
            "screen_min": m["screen"] or 0,
            "phone_min": round(m["phone"] or 0, 1),
            # A rate from under two minutes of clear face view is noise, so it is left blank.
            "blink_rate": round((m["blinks"] or 0) / face * 60, 1) if face >= 120 else None,
            "long_closed_pct": round((m["closed"] or 0) / face * 100, 1) if face >= 120 else None,
            "yawns": m["yawns"] or 0,
            "distance_cm": round(m["distance"]) if m["distance"] else None,
            "posture_bad_pct": round(m["posture"] * 100) if m["posture"] is not None else None,
            "water_ml": round(total("water")), "veg": total("veg"), "sweet": total("sweet"),
            "meals": ev.get("meal", {}).get("n", 0), "exercise_min": total("exercise"),
            "sleep_h": total("sleep") or None, "coughs": round(total("cough")), "sneezes": round(total("sneeze")),
        }

    def history(self, days=14):
        now = datetime.now()
        return [self.day_summary(now - timedelta(days=i)) for i in range(days - 1, -1, -1)]

    def exercise_week(self):
        a = day_bounds(datetime.now() - timedelta(days=6))[0]
        return self.q("SELECT COALESCE(SUM(value),0) t FROM events WHERE kind='exercise' AND ts>=?", (a,))[0]["t"]

    def last_event_ts(self, kind):
        return self.q("SELECT MAX(ts) ts FROM events WHERE kind=?", (kind,))[0]["ts"]

    def count_events(self, kind, since):
        return round(self.q("SELECT COALESCE(SUM(value),0) t FROM events WHERE kind=? AND ts>?", (kind, since))[0]["t"])

    def night_hours(self):
        """Hours between the last activity yesterday evening and the first today: at most this much sleep. None if unclear."""
        a, _ = day_bounds()
        last = self.q("SELECT MAX(ts) ts FROM minutes WHERE present=1 AND ts>=? AND ts<?", (a - 6 * 3600, a + 4 * 3600))[0]["ts"]
        first = self.q("SELECT MIN(ts) ts FROM minutes WHERE present=1 AND ts>=?", (a + 4 * 3600,))[0]["ts"]
        gap = (first - last) / 3600 if last and first else 0
        return round(gap, 1) if 3 <= gap <= 14 else None

    # the 3D face, stored only when the person asks ---------------------------
    def avatar(self):
        rows = self.q("SELECT value FROM settings WHERE key='avatar'")
        return json.loads(rows[0]["value"]) if rows else None

    def save_avatar(self, data):
        if data is None:
            self.x("DELETE FROM settings WHERE key='avatar'")
        else:
            self.x("INSERT OR REPLACE INTO settings VALUES('avatar',?)", (json.dumps(data),))

    def purge(self, days):
        cut = int(time.time() - days * 86400)
        for table in ("minutes", "events", "alerts", "checkups"):
            self.x(f"DELETE FROM {table} WHERE ts<?", (cut,))

    def delete_everything(self):
        for table in ("minutes", "events", "alerts", "checkups", "settings"):
            self.x(f"DELETE FROM {table}")
        with self.lock:
            self.db.execute("VACUUM")
            self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def export(self):
        out = {t: self.q(f"SELECT * FROM {t} ORDER BY ts") for t in ("minutes", "events", "alerts", "checkups")}
        out["settings"] = {k: v for k, v in self.settings().items() if k != "gemini_key"}
        return out
