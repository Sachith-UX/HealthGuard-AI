"""The background loop. Once a minute: look, record numbers, decide whether to say anything."""
import logging
import queue
import threading
import time
from datetime import datetime

from . import health, rules, screening, system
from .assistant import Assistant
from .brain import Brain, BrainError
from .ears import Ears
from .signals import FRESH_FOOD
from .storage import day_bounds

log = logging.getLogger("healthguard.monitor")
SAMPLE_S = {"balanced": 30, "continuous": 59.3}
NICE = {"drink": "Nice, a drink. I logged it.", "eating": "Enjoy your meal. I logged it."}


def due_possible(minutes):
    return bool(minutes and minutes[0]["present"])


class Monitor(threading.Thread):
    def __init__(self, store, vision, notify, clock=time.time):
        super().__init__(daemon=True, name="monitor")
        self.store, self.vision, self.notify, self.clock = store, vision, notify, clock
        self.halt, self.wake = threading.Event(), threading.Event()
        self.paused_until = 0
        self.in_call = False
        self.request = None              # ("scan" | "calibrate"), run as soon as possible
        self.request_result = None
        self.request_lock = threading.Lock()
        self.last_spoken = 0
        self.agent = None                # the screening session in progress
        self._screeners = None
        self.last_look = 0
        self.repeated = []               # signs the daily check keeps seeing
        self.status_text = "starting"
        self.brain = Brain(store.settings, clock)
        self.assistant = Assistant(store, self.brain, self.pause, clock)
        self.ears = Ears(self._may_listen, self._sound, self._command)
        self.jobs = queue.Queue(maxsize=3)      # pictures waiting for Gemini
        self.last_present = None
        self.greeted = None

    # control from the dashboard and tray ---------------------------------------
    def pause(self, minutes):
        self.paused_until = self.clock() + minutes * 60 if minutes else 0
        self.wake.set()

    @property
    def paused(self):
        return self.clock() < self.paused_until

    def ask(self, what):
        with self.request_lock:
            if self.request:
                return False
            self.request, self.request_result = what, None
        self.wake.set()
        return True

    def stop(self):
        self.halt.set()
        self.wake.set()

    def show(self):
        """The dashboard wants to see the camera. Look now instead of at the next minute."""
        if not getattr(self.vision, "watched", True) and self.vision.state != "watching" and not self.request:
            self.wake.set()
        self.vision.viewer_at = time.monotonic()

    def say(self, text, aloud=False, kind="chat"):
        self.assistant.add("guardian", text, kind)
        if aloud:
            system.speak(text, self.store.settings()["voice_volume"])

    # microphone -------------------------------------------------------------------
    def _may_listen(self):
        s = self.store.settings()
        return s["consent"] and s["mic_enabled"] and not self.paused and not self.in_call

    def _sound(self, kind):
        self.store.add_event(kind, 1, "Heard near the computer", "microphone", self.clock())

    def _command(self, text):
        reply = self.assistant.answer(text)
        if not text:
            self.ears.listen()
        elif reply.endswith("?"):
            self.ears.listen()
        system.speak(reply, self.store.settings()["voice_volume"])

    # what the camera sees, at once --------------------------------------------------
    def _seen(self, kind, note):
        now, settings = self.clock(), self.store.settings()
        event = None
        if kind == "drink":
            event = self.store.add_event("water", settings["ml_per_drink_seen"], "Seen by camera", "camera", now)
        elif kind == "eating":
            event = self._meal(note, now)
            if note in FRESH_FOOD:
                self.store.add_event("veg", 1, note, "camera", now)
        elif kind != "maybe_eating":
            self.store.add_event(kind, 1, note, "camera", now)
        if event:
            self.say(NICE[kind], kind="seen")
        if kind != "food_seen" and self.brain.may_look():
            picture = self.vision.food_picture()
            if picture:
                try:
                    self.jobs.put_nowait((kind, event, picture, now))
                except queue.Full:
                    pass

    def _meal(self, note, now):
        """One meal is one entry, even when it takes an hour."""
        if now - (self.store.last_event_ts("meal") or 0) < 2400:
            return None
        return self.store.add_event("meal", 1, note, "camera", now)

    def _think(self):
        """Gemini answers slowly, so it has its own thread."""
        while not self.halt.is_set():
            try:
                job = self.jobs.get(timeout=1)
            except queue.Empty:
                continue
            try:
                self.apply_look(*job[:2], self.brain.look(job[2]), job[3])
            except BrainError as e:
                log.info("no food name: %s", e)
            except Exception:
                log.exception("a picture was skipped")

    def apply_look(self, kind, event, look, now):
        """Corrects or completes what the camera guessed."""
        if not look or look["confidence"] < 0.6:
            return
        item = look["item"]
        if kind == "drink":
            if event and look["drinking"] and item:
                self.store.x("UPDATE events SET note=? WHERE id=?", (item, event))
                self.say(f"That looks like {item.lower()}.", kind="seen")
            elif event and not look["drinking"] and not look["eating"]:
                self.store.x("DELETE FROM events WHERE id=?", (event,))
                self.say("That was not a drink after all. I removed it.", kind="seen")
        if look["eating"]:
            if event and kind == "eating":
                if item:
                    self.store.x("UPDATE events SET note=? WHERE id=?", (item, event))
            else:
                event = self._meal(item, now)
            if event:
                self.say(f"Enjoy your {item.lower()}." if item else NICE["eating"], kind="seen")
                if look["portions"]:
                    self.store.add_event("veg", look["portions"], item, "camera", now)
        if look["sweet"] and (look["eating"] or look["drinking"]):
            self.store.add_event("sweet", 1, item, "camera", now)

    def _greet(self, present, now):
        """A hello each morning, and a welcome back after a real break."""
        last, self.last_present = self.last_present, now if present else self.last_present
        if not present:
            return
        day, hour = datetime.fromtimestamp(now).date(), datetime.fromtimestamp(now).hour
        if self.greeted != day:
            self.greeted = day
            name = self.store.settings()["profile"]["name"]
            word = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
            self.say(f"{word}{', ' + name if name else ''}. I am keeping an eye on your breaks, drinks and meals.")
        elif last and now - last >= 6 * 60:
            self.say(f"Welcome back. That was a break of {round((now - last) / 60)} minutes.")

    # loop -------------------------------------------------------------------------
    def run(self):
        last_purge = 0
        self.ears.start()
        threading.Thread(target=self._think, daemon=True, name="gemini").start()
        while not self.halt.is_set():
            self.wake.clear()
            started = time.monotonic()
            try:
                settings = self.store.settings()
                if self.request:
                    self._run_request(settings)
                    continue
                if settings["consent"]:
                    if self.clock() - last_purge > 86400:
                        last_purge = self.clock()
                        self.store.purge(settings["retention_days"])
                    self.tick(settings)
                else:
                    self.status_text = "waiting for your agreement"
            except Exception:
                log.exception("a minute was skipped")       # one bad minute must not end monitoring
            self.wake.wait(max(0.05, 60 - (time.monotonic() - started)))
        self.vision.close()

    def _interrupted(self):
        return self.halt.is_set() or self.request is not None or self.paused

    def tick(self, settings):
        if self.paused:
            self.status_text = "paused"
            self.vision.close()
            return
        self.in_call = system.on_a_call()
        sample = None
        if settings["camera_enabled"] and not self.in_call:
            self.status_text = "watching"
            quiet_agent = self._quiet_agent(settings)
            steady = settings["camera_mode"] == "continuous" or getattr(self.vision, "watched", False)
            sample = self.vision.sample(SAMPLE_S["continuous" if steady else "balanced"], settings, self._interrupted,
                                        agent=quiet_agent, emit=self._seen, keep_open=steady)
            self._keep_look(quiet_agent)
        else:
            self.vision.close()
        if self.paused or self.halt.is_set():
            return
        self.record(settings, sample)
        if self.in_call:
            self.status_text = "on a call, camera off"
        elif not settings["camera_enabled"]:
            self.status_text = "camera off, screen time only"
        elif sample is None:
            self.status_text = "camera unavailable, screen time only"
        else:
            self.status_text = "watching"

    def record(self, settings, sample):
        now = self.clock()
        idle = system.idle_seconds()
        seen = bool(sample and sample["face_s"] >= 3)
        minute = dict(sample or {}, present=seen or (idle is not None and idle < 60) or self.in_call)
        self.store.add_minute(now, minute)
        for kind, note in (sample or {}).get("events", []):
            self._seen(kind, note)
        self._greet(minute["present"], now)
        self.consider_alert(settings, now)

    def consider_alert(self, settings, now):
        minutes = self.store.q("SELECT * FROM minutes WHERE ts>? AND ts<=? ORDER BY ts DESC", (now - 3 * 3600, now))
        last_alert = {r["kind"]: r["ts"] for r in self.store.q(
            "SELECT kind, MAX(ts) ts FROM alerts WHERE ts>? GROUP BY kind", (now - 4 * 86400,))}
        a, b = day_bounds(datetime.fromtimestamp(now))
        drink = self.store.q("SELECT MAX(ts) ts FROM events WHERE kind='water' AND ts>=?", (a,))[0]["ts"]
        first = self.store.q("SELECT MIN(ts) ts FROM minutes WHERE present=1 AND ts>=? AND ts<?", (a, b))[0]["ts"]
        when = datetime.fromtimestamp(now)
        due = rules.due_alerts(when, minutes, settings, last_alert, drink, self.store.day_summary(when), first,
                               self.store.last_event_ts("meal"), {k: self.store.count_events(k, now - 3600) for k in ("cough", "sneeze")})
        if self.repeated and settings["auto_screen"] and due_possible(minutes):
            names = " and ".join(screening.SIGNS[k]["name"].lower() for k in self.repeated[:2] if k in screening.SIGNS)
            if names:
                due["screening"] = f"The daily check noticed a possible sign on more than one day: {names}. Open Check-up for a closer look."
        pick = rules.choose(due, when, settings, last_alert, self.last_spoken, self.in_call or self.paused)
        if not pick:
            return
        kind, title, message, spoken = pick
        self.store.add_alert(kind, title, message, spoken, now)
        self.notify(title, message)
        self.assistant.add("guardian", message, "alert")
        if kind in rules.MEALS:
            self.assistant.asked("meal")
            if spoken:
                self.ears.listen(12)              # the answer needs no wake word
        if spoken:
            self.last_spoken = now
            system.speak(f"{title}. {message}", settings["voice_volume"])

    # guided scan and calibration ----------------------------------------------------
    def _run_request(self, settings):
        what = self.request
        self.status_text = "scanning"
        try:
            if not settings["consent"]:
                result = {"ok": False, "message": "Agree to camera use first."}
            elif what == "scan":
                result = self._scan(settings)
            elif what == "avatar":
                result = self._avatar(settings)
            else:
                result = self._calibrate(settings)
        except Exception:
            log.exception("%s failed", what)
            result = {"ok": False, "message": "That did not work. Check that the camera is connected, then try again."}
        with self.request_lock:
            self.request, self.request_result = None, result
        self.status_text = "watching"

    NO_CAMERA = {"ok": False, "message": "The camera could not be opened. Close other apps that use it, and check camera permission in your system settings."}

    def _avatar(self, settings):
        out = self.vision.portrait(settings, self.halt.is_set)
        if out is None:
            return self.NO_CAMERA
        if isinstance(out, str):
            return {"ok": False, "message": f"There was no clear picture. {out} Then try again."}
        self.store.save_avatar(out)
        return {"ok": True, "message": "Your 3D body now has your face."}

    @property
    def screeners(self):
        if self._screeners is None:
            self._screeners = screening.load_models()
        return self._screeners

    def _scan(self, settings):
        """The live screening session."""
        if not self.screeners:
            return {"ok": False, "message": "The screening models are missing from models/screening. Download the project again."}
        self.agent = screening.Agent(self.screeners)
        out = self.vision.live(settings, self.agent, self.halt.is_set)
        agent, self.agent = self.agent, None
        if out is None:
            return self.NO_CAMERA
        result = agent.result()
        if not result["checked"]:
            return {"ok": False, "message": f"There were not enough clear pictures. {agent.message} Then try again."}
        result["ok"] = True
        colour = health.scan_result(out["looks"], self.store.checkups("scan"))
        if colour["ok"]:
            result["colour"] = colour["message"]
            self.store.add_checkup("scan", {"looks": out["looks"], "message": colour["message"]})
        kept = [{k: f[k] for k in ("key", "name", "where", "score")} for f in result["findings"]]
        result["id"] = self.store.add_checkup("screen", {"findings": kept, "checked": result["checked"], "outcomes": []})
        return result

    # the quiet daily check ------------------------------------------------------------
    def _quiet_agent(self, settings):
        """Every 10 minutes at most, a screening agent goes along with the normal minute."""
        if not settings["auto_screen"] or self.clock() - self.last_look < 600 or not self.screeners:
            return None
        return screening.Agent({k: m for k, m in self.screeners.items() if k != "tongue"}, quick=True)

    def _keep_look(self, agent):
        if agent is None:
            return
        means = {k: [round(float(v), 3) for v in m] for k, m in agent.means().items()
                 if len(agent.scores[tuple(k.split("/"))]) >= 4}
        if not means:
            return                                   # not close or clear enough this time, try next minute
        self.last_look = self.clock()
        self.store.add_checkup("auto", means, self.last_look)
        days = {}
        for r in self.store.checkups("auto", 500):
            ts = r.pop("ts")
            if self.last_look - ts < 5 * 86400:
                days.setdefault(datetime.fromtimestamp(ts).date(), []).append(r)
        limits = {k: (m.classes, m.info["limits"]) for k, m in self.screeners.items()}
        self.repeated = screening.repeated_signs([days[d] for d in sorted(days, reverse=True)], limits)

    def _calibrate(self, settings):
        raw = {**settings, "calibration": None}
        out = self.vision.sample(8, raw, self.halt.is_set, scan=True)
        if out is None:
            return self.NO_CAMERA
        if not out["distance_cm"]:
            return {"ok": False, "message": "Your face was not in view. Sit facing the camera and try again."}
        self.store.save_settings({"calibration": {
            "neck": out["neck"], "shoulder_tilt": out["shoulder_tilt"] or 0, "scale": round(settings["sitting_distance_cm"] / out["distance_cm"], 4)}})
        if out["neck"] is None:
            return {"ok": True, "message": "Distance is set. Your shoulders were not in view, so slouching cannot be checked yet. Tilt the camera down and try again."}
        return {"ok": True, "message": "Saved. Your posture and distance are now measured against this position."}
