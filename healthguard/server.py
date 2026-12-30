"""The dashboard server. It only listens on this computer."""
import hmac
import json
import re
import secrets
import time
from datetime import datetime

from flask import Flask, Response, abort, jsonify, request, send_from_directory

from . import __version__, health, rules, screening, system
from .brain import BrainError
from .config import DEFAULTS, HOST, PORT, WEB_DIR
from .storage import day_bounds

EVENT_LIMITS = {"water": (50, 2000), "veg": (1, 5), "meal": (1, 1), "sweet": (1, 5), "exercise": (1, 300), "sleep": (0.5, 16)}
RANGES = {
    "camera_index": (0, 9), "sitting_distance_cm": (30, 120), "voice_volume": (0, 100), "voice_gap_min": (5, 240),
    "alert_gap_min": (3, 120), "eye_break_min": (10, 120), "move_break_min": (20, 180), "water_gap_min": (30, 300),
    "phone_limit_min": (5, 30), "screen_limit_h": (1, 16), "min_distance_cm": (25, 90), "min_blinks": (3, 15),
    "ml_per_drink_seen": (10, 300), "retention_days": (7, 3650), "camera_fov_deg": (40, 120), "gemini_daily_limit": (1, 1500),
}
PROFILE_RANGES = {"age": (18, 110), "height_cm": (100, 230), "weight_kg": (30, 300), "waist_cm": (40, 200)}
CHOICES = {"camera_mode": ("balanced", "continuous")}
PROFILE_CHOICES = {"sex": ("", "female", "male"), "diet": ("any", "vegetarian", "vegan")}


def _number(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}.")
    return value


def clean_settings(data, current):
    """Validates changes. Raises ValueError with a message that can be shown to the person."""
    out = {}
    for key, value in data.items():
        label = key.replace("_", " ").capitalize()
        if key in RANGES:
            out[key] = _number(value, *RANGES[key], label)
        elif key == "water_goal_ml":
            out[key] = None if value is None else _number(value, 500, 5000, label)
        elif key in CHOICES:
            if value not in CHOICES[key]:
                raise ValueError(f"{label} is not valid.")
            out[key] = value
        elif key == "gemini_key":
            if value and not re.fullmatch(r"[\w.\-]{20,200}", str(value).strip()):
                raise ValueError("That does not look like a Gemini key. Copy it again from Google AI Studio.")
            out[key] = str(value or "").strip()
        elif key == "gemini_model":
            if not re.fullmatch(r"gemini-[\w.\-]{1,60}", str(value)):
                raise ValueError("Enter a Gemini model name, such as gemini-3.5-flash-lite.")
            out[key] = value
        elif key in ("quiet_start", "quiet_end", "breakfast_time", "lunch_time", "dinner_time"):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(value)):
                raise ValueError("Enter times, such as 19:30.")
            out[key] = value
        elif key == "disabled_alerts":
            out[key] = [k for k in value if k in rules.TITLES]
        elif key == "profile":
            profile = dict(current["profile"])
            for k, v in value.items():
                if k in PROFILE_RANGES:
                    profile[k] = None if v is None else _number(v, *PROFILE_RANGES[k], k.split("_")[0].capitalize())
                elif k in PROFILE_CHOICES:
                    if v in PROFILE_CHOICES[k]:
                        profile[k] = v
                elif k == "name":
                    profile[k] = str(v)[:40]
                elif isinstance(DEFAULTS["profile"].get(k), bool):
                    profile[k] = bool(v)
            out[key] = profile
        elif isinstance(DEFAULTS.get(key), bool):
            out[key] = bool(value)
    return out


def public(settings):
    """Settings for the page. The key itself is never sent back."""
    return {**{k: v for k, v in settings.items() if k != "gemini_key"}, "gemini_on": bool(settings["gemini_key"])}


def create_app(store, monitor, demo=False):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    token = secrets.token_urlsafe(32)
    hosts = {f"{HOST}:{PORT}", f"localhost:{PORT}"}

    @app.before_request
    def guard():
        # Blocks other websites from reaching the dashboard through the browser.
        if request.host not in hosts:
            abort(403)
        if (request.path.startswith("/api/") and request.path != "/api/hello"
                and not hmac.compare_digest(request.headers.get("X-HealthGuard", ""), token)):
            abort(403)

    @app.after_request
    def headers(r):
        r.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["Cache-Control"] = "no-store"
        return r

    @app.errorhandler(ValueError)
    def bad_value(e):
        return jsonify(error=str(e)), 400

    @app.get("/")
    def index():
        return (WEB_DIR / "index.html").read_text("utf-8").replace("__TOKEN__", token)

    @app.get("/web/<path:name>")
    def web(name):
        # Windows sometimes maps .js to plain text, and browsers refuse modules served like that.
        return send_from_directory(WEB_DIR, name, mimetype="text/javascript" if name.endswith(".js") else None)

    @app.get("/api/hello")
    def hello():
        return jsonify(app="healthguard-ai", version=__version__)

    @app.get("/api/today")
    def today():
        s, now = store.settings(), time.time()
        a, b = day_bounds()
        minutes = store.q("SELECT * FROM minutes WHERE ts>=? AND ts<? ORDER BY ts", (a, b))
        streak = rules.streak_minutes(minutes[::-1], now) if minutes else 0
        days = store.history(29)
        hour = {k: store.count_events(k, now - 3600) for k in ("cough", "sneeze")}
        last_meal = store.last_event_ts("meal")
        overdue = rules.meal_due(datetime.now(), s, last_meal)
        week = store.exercise_week()
        night = store.night_hours()
        signs = {k: screening.SIGNS[k]["name"] for k in monitor.repeated if k in screening.SIGNS} if s["auto_screen"] else {}
        parts = health.body_map(days[-1], s, streak, hour["cough"], hour["sneeze"], night, week, overdue,
                                time.strftime("%H:%M", time.localtime(last_meal)) if last_meal and last_meal >= a else None, signs)
        return jsonify(
            body=parts, night_h=night, overdue_meal=overdue, profile={k: s["profile"][k] for k in ("sex", "height_cm", "weight_kg")},
            now=int(now), day_start=a, summary=days[-1], streak=streak, goal_ml=health.water_goal(s),
            baseline=health.personal_baseline(days[:-1]), exercise_week=week,
            strip=[[m["ts"], m["present"], m["phone_frac"] or 0] for m in minutes],
            events=store.q("SELECT * FROM events WHERE ts>=? AND ts<? ORDER BY ts DESC", (a, b)),
            alerts=store.q("SELECT * FROM alerts WHERE ts>=? AND ts<? ORDER BY ts DESC LIMIT 30", (a, b)),
            status=status_info(), settings={k: s[k] for k in ("eye_break_min", "move_break_min", "min_distance_cm", "min_blinks", "consent", "mic_enabled", "camera_mode", "water_gap_min", "breakfast_time", "lunch_time", "dinner_time")},
            calibrated=bool(s["calibration"]), name=s["profile"]["name"])

    def status_info():
        s = store.settings()
        return {"text": monitor.status_text, "paused": monitor.paused, "paused_until": int(monitor.paused_until),
                "camera_enabled": s["camera_enabled"], "demo": demo, "quiet": rules.is_quiet_now(s)}

    @app.get("/api/live")
    def live():
        """Asked every second by the open dashboard."""
        after = request.args.get("after", 0, type=int)
        v, ears = monitor.vision, monitor.ears
        a, _ = day_bounds()
        newest = store.q("SELECT MAX(id) id, COUNT(*) n, MAX(note) note FROM events WHERE ts>=?", (a,))[0]
        return jsonify(status=status_info(), camera=getattr(v, "state", "idle"), now=getattr(v, "now", {}) or {},
                       mic={"state": ears.state, "level": ears.level, "listening": ears.listening, "speech": ears.speech is not False},
                       gemini=monitor.brain.status(), talk=monitor.assistant.since(after), events=f"{newest['id']}-{newest['n']}-{newest['note']}")

    @app.post("/api/ask")
    def ask():
        text = str(request.get_json().get("text", "")).strip()
        if not text:
            raise ValueError("Type something first.")
        return jsonify(reply=monitor.assistant.answer(text))

    @app.post("/api/listen")
    def listen():
        if monitor.ears.state != "listening":
            raise ValueError("The microphone is off or paused.")
        if monitor.ears.speech is False:
            raise ValueError("Voice commands are not installed. Run install.bat again.")
        monitor.ears.listen()
        return jsonify(ok=True)

    @app.post("/api/gemini-test")
    def gemini_test():
        monitor.brain.reset()
        try:
            monitor.brain.ask([{"text": "Answer with the word ready."}])
        except BrainError as e:
            raise ValueError(str(e)) from None
        return jsonify(ok=True)

    @app.route("/api/avatar", methods=["GET", "DELETE"])
    def avatar():
        if request.method == "DELETE":
            store.save_avatar(None)
        return jsonify(avatar=store.avatar())

    @app.get("/api/history")
    def history():
        n = 30 if request.args.get("days") == "30" else 14
        days = store.history(n + 28)
        base = health.personal_baseline(days[:-1][-28:])
        return jsonify(days=days[-n:], baseline=base, goal_ml=health.water_goal(store.settings()),
                       unusual=health.unusual(days[-2], base))

    @app.get("/api/plan")
    def plan():
        s, days = store.settings(), store.history(14)
        check = (store.checkups("self", 1) or [None])[0]
        screen = next((c for c in store.checkups("screen", 1) if time.time() - c["ts"] < 14 * 86400), None)
        return jsonify(
            body=health.body_numbers(s["profile"]), checkups=health.suggested_checkups(s, days, check, screen),
            menu=health.menu_for(s["profile"]["diet"], datetime.now().toordinal()), tips=health.food_tips(s, days[-1]),
            moves=health.moves_for(days[-1]), exercise_week=store.exercise_week(),
            has_profile=bool(s["profile"]["age"] and s["profile"]["height_cm"]),
            sources=[{"name": n, "url": u} for n, u in health.SOURCES.values() if u])

    @app.post("/api/event")
    def add_event():
        d = request.get_json()
        if d.get("kind") not in EVENT_LIMITS:
            raise ValueError("That cannot be logged.")
        value = _number(d.get("value", 1), *EVENT_LIMITS[d["kind"]], d["kind"].capitalize())
        return jsonify(id=store.add_event(d["kind"], value, str(d.get("note", ""))[:120]))

    @app.delete("/api/event/<int:event_id>")
    def remove_event(event_id):
        store.x("DELETE FROM events WHERE id=?", (event_id,))
        return jsonify(ok=True)

    @app.get("/api/questions")
    def questions():
        return jsonify(groups=[{"area": g["area"], "items": [{"key": k, "text": t} for k, t in g["items"]]}
                               for g in health.QUESTIONS],
                       last=(store.checkups("self", 1) or [None])[0], screens=store.checkups("screen", 5),
                       models=screening.model_summary(monitor.screeners))

    @app.post("/api/self-check")
    def self_check():
        picked = [k for k in request.get_json().get("selected", []) if k in health.ADVICE]
        store.add_checkup("self", {"selected": picked})
        return jsonify(results=health.assess(picked))

    @app.post("/api/camera/<what>")
    def camera(what):
        if what not in ("scan", "calibrate", "avatar"):
            abort(404)
        if demo:
            raise ValueError("The camera is off in demo mode. Start the app normally to use it.")
        if not monitor.ask(what):
            raise ValueError("The camera is already busy with a check.")
        return jsonify(ok=True)

    @app.get("/api/camera/result")
    def camera_result():
        agent = monitor.agent
        return jsonify(running=monitor.request is not None, result=monitor.request_result,
                       message=agent.message if agent else None, progress=round(agent.progress, 2) if agent else 0)

    @app.post("/api/screen/answers")
    def screen_answers():
        """answers = {sign: [positions of the questions answered yes]} for the latest screening."""
        d, last = request.get_json(), monitor.request_result or {}
        if last.get("id") != d.get("id") or not last.get("findings"):
            raise ValueError("That check is no longer open. Start a new one.")
        answers = d.get("answers") or {}
        out = [screening.conclude(f["key"], {i for i in answers.get(f["key"], []) if isinstance(i, int)}) for f in last["findings"]]
        out.sort(key=lambda o: screening.RANK[o["level"]])
        store.add_outcomes(last["id"], out)
        return jsonify(outcomes=out)

    @app.get("/api/camera/preview")
    def preview():
        if not demo:
            monitor.show()
        jpg = monitor.vision.preview
        return Response(jpg, mimetype="image/jpeg") if jpg else ("", 204)

    @app.post("/api/pause")
    def pause():
        monitor.pause(_number(request.get_json().get("minutes", 0), 0, 24 * 60, "Pause"))
        return jsonify(status_info())

    @app.get("/api/settings")
    def get_settings():
        return jsonify(settings=public(store.settings()), alert_names=rules.TITLES, demo=demo)

    @app.post("/api/settings")
    def set_settings():
        changes = clean_settings(request.get_json(), store.settings())
        if "autostart" in changes and not demo:
            try:
                system.set_autostart(changes["autostart"])
            except OSError as e:
                raise ValueError(f"Start at login could not be changed: {e}") from e
        store.save_settings(changes)
        if "gemini_key" in changes or "gemini_model" in changes:
            monitor.brain.reset()
        if "consent" in changes or "camera_enabled" in changes:
            monitor.wake.set()
        return jsonify(settings=public(store.settings()))

    @app.post("/api/test-voice")
    def test_voice():
        ok = system.speak("This is how your reminders will sound.", store.settings()["voice_volume"])
        if not ok:
            raise ValueError("No voice was found on this computer. On Linux, install espeak-ng.")
        return jsonify(ok=True)

    @app.get("/api/export")
    def export():
        return Response(json.dumps(store.export(), indent=1), mimetype="application/json",
                        headers={"Content-Disposition": "attachment; filename=healthguard-export.json"})

    @app.post("/api/delete-all")
    def delete_all():
        if request.get_json().get("confirm") != "DELETE":
            raise ValueError("Type DELETE to confirm.")
        if not demo:
            system.set_autostart(False)
        store.delete_everything()
        return jsonify(ok=True)

    return app
