"""Guardian, the assistant. It understands the everyday commands by itself and leaves small talk to Gemini, if that is on."""
import re
import threading
import time
from collections import deque
from datetime import datetime

from . import health, rules
from .brain import BrainError

NUMBERS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
NUMBERS |= {"a": 1, "an": 1, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90}
_NUM = r"(\d+(?:\.\d+)?|" + "|".join(sorted((re.escape(k) for k in NUMBERS), key=len, reverse=True)) + r")"

EMERGENCY = re.compile(r"chest pain|can'?t breathe|cannot breathe|trouble breathing|face (is )?droop|stroke|heart attack|severe bleeding|kill myself|suicid|overdose")
MEDICAL = re.compile(r"\b(pain|ache|aches|hurts?|fever|rash|sick|ill|dizzy|medicine|medication|tablets?|pills?|dose|disease|cancer|diabetes|infection|symptoms?|diagnos\w*|vomit\w*|bleeding|headache|depress\w*|anxious|anxiety)\b")
DRINKS = r"(water|tea|coffee|juice|milk|drink|glass|cup|bottle|soda|coke)"
ML = {"glass": 250, "cup": 200, "bottle": 500, "sip": 30}
MEAL_WORDS = r"(breakfast|lunch|dinner|meal|supper|brunch|snack)"
HELP = "You can say: I drank a glass of water, I had rice for lunch, I walked 20 minutes, how am I doing, or pause for 30 minutes."


def number(text, default=None):
    m = re.search(r"\b" + _NUM + r"\b", text)
    if not m:
        return default
    return float(m.group(1)) if m.group(1)[0].isdigit() else float(NUMBERS[m.group(1)])


def understand(text):
    """(intent, details) for a sentence, or (None, {}) when it is not an everyday command."""
    t = re.sub(r"[^\w\s'.]", " ", text.lower()).strip()
    t = re.sub(r"\s+", " ", t).strip(" .")
    if not t:
        return "wake", {}
    if EMERGENCY.search(t):
        return "emergency", {}
    asks = re.match(r"(how|what|when|did|do|should|can|could|am|is|have i|which|why|where)\b", t)
    if re.search(r"\b(undo|remove (that|it|the last)|delete (that|the last)|that('s| is| was) wrong)\b", t):
        return "undo", {}
    if re.search(r"\b(resume|continue|start (tracking|again)|un ?pause)\b", t):
        return "resume", {}
    if re.search(r"\b(pause|pass for|stop (tracking|watching|listening)|be quiet|leave me alone)\b", t):
        n = number(t, 30)
        return "pause", {"minutes": int(min(1440, n * 60 if "hour" in t else n))}
    if asks and re.search(r"\bhow (am i|do i look|is my (day|health))\b|\bmy (status|summary)\b", t):
        return "status", {}
    if asks and re.search(r"\b(water|drink|drunk)\b", t) and re.search(r"how much|how many|enough|did i|have i", t):
        return "water_status", {}
    if asks and re.search(r"\b(eat|eaten|food|meal|lunch|dinner|breakfast)\b", t) and re.search(r"what (should|can|could)|idea", t):
        return "food_idea", {}
    if asks and re.search(r"\bwhat (time|day)\b", t):
        return "time", {}
    if re.search(r"\bwhat can you do\b|^help\b", t):
        return "help", {}
    if not asks:
        m = re.search(r"\b(slept|sleep)\b", t)
        if m and number(t):
            return "sleep", {"hours": number(t)}
        if re.search(r"\b(walk\w*|ran|run|jog\w*|gym|exercis\w*|yoga|cycl\w*|swam|swim\w*|workout|worked out|played)\b", t) and number(t):
            n = number(t)
            return "exercise", {"minutes": n * 60 if re.search(r"\bhours?\b", t) else n}
        ate = re.search(r"\b(ate|eaten|eating|had|have had)\b", t) or re.match(r"(add|log|record)\b", t)
        if ate or re.search(r"\b(drank|drunk|drinking)\b", t):
            if re.search(r"\b(drank|drunk|drinking)\b", t) or (re.search(r"\b" + DRINKS + r"\b", t) and not re.search(MEAL_WORDS, t)):
                size = next((ml for k, ml in ML.items() if k in t), 250)
                m = re.search(_NUM + r" (glass\w*|cups?|bottles?|sips?)", t)
                exact = re.search(r"(\d+) ?(ml|mil)", t)
                n = number(m.group(1), 1) if m else 1
                return "drink", {"ml": max(10, min(2000, int(exact.group(1)) if exact else int(size * n)))}
            food = re.sub(r"^.*?\b(ate|eaten|eating|had|add|log|record)\b ?", "", t)
            food = re.sub(r"\b(for |my |a |some )?" + MEAL_WORDS + r"\b", "", food)
            food = re.sub(r"^(a|an|some|my|already|just|i|have|had|ate)\b ?", "", food.strip()).strip()
            return "meal", {"food": food[:80]}
    if MEDICAL.search(t):
        return "medical", {}
    return None, {}


class Assistant:
    def __init__(self, store, brain, pause, clock=time.time):
        self.store, self.brain, self.pause, self.clock = store, brain, pause, clock
        self.talk = deque(maxlen=60)
        self.n = 0
        self.lock = threading.Lock()
        self.last_event = None
        self.waiting = None                      # (what was asked, until when)

    def add(self, who, text, kind="chat"):
        with self.lock:
            self.n += 1
            self.talk.append({"id": self.n, "ts": int(self.clock()), "who": who, "text": text, "kind": kind})
        return text

    def since(self, n):
        with self.lock:
            return [m for m in self.talk if m["id"] > n]

    def asked(self, what, seconds=120):
        """The next answer belongs to this question."""
        self.waiting = (what, self.clock() + seconds)

    def answer(self, text):
        """Takes what the person said or typed and returns the reply."""
        text = text.strip()[:400]
        if text:
            self.add("you", text)
        return self.add("guardian", self._answer(text))

    def _log(self, kind, value, note=""):
        self.last_event = self.store.add_event(kind, value, note, "voice", self.clock())

    def _answer(self, text):
        what, d = understand(text)
        waiting, self.waiting = self.waiting, None
        if waiting and self.clock() < waiting[1] and waiting[0] == "meal" and what in (None, "wake"):
            t = text.lower().strip(" .!")
            if re.match(r"(no|not yet|nope|later)\b", t):
                return "Then take a break for it soon. I will ask again later."
            food = re.sub(r"^(yes|yeah|yep|i did|sure)\b[ ,]*", "", t)
            if food or re.match(r"(yes|yeah|yep|i did)", t):
                self._log("meal", 1, food[:80])
                return f"Enjoy. I logged {food}." if food else "Good. I logged your meal."
        s = self.store.settings()
        if what == "wake":
            return "Yes?"
        if what == "emergency":
            return "Call your local emergency number now, or ask someone near you for help. Do not wait for this app."
        if what == "medical":
            return "I cannot advise on symptoms or medicine. Please ask a doctor or pharmacist. Check-up has questions that help you decide how soon."
        if what == "help":
            return HELP
        if what == "time":
            now = datetime.fromtimestamp(self.clock())
            return f"It is {now:%H:%M} on {now:%A}."
        if what == "undo":
            if not self.last_event:
                return "There is nothing from this conversation to remove."
            self.store.x("DELETE FROM events WHERE id=?", (self.last_event,))
            self.last_event = None
            return "Removed."
        if what == "pause":
            self.pause(max(1, d["minutes"]))
            return f"Paused for {max(1, d['minutes'])} minutes. The camera and microphone are off, so use the dashboard to resume sooner."
        if what == "resume":
            self.pause(0)
            return "I am watching again."
        if what == "drink":
            self._log("water", d["ml"], "")
            return f"Logged {d['ml']} millilitres. {self._water(s)}"
        if what == "meal":
            self._log("meal", 1, d["food"])
            return f"Logged {d['food']}." if d["food"] else "Meal logged."
        if what == "exercise":
            m = max(1, min(300, d["minutes"]))
            self._log("exercise", m)
            return f"Well done. That is {self.store.exercise_week():g} of 150 minutes this week."
        if what == "sleep":
            if not 0.5 <= d["hours"] <= 16:
                return "That does not sound right. How many hours did you sleep?"
            self._log("sleep", d["hours"])
            return f"Logged {d['hours']:g} hours of sleep."
        if what == "water_status":
            return self._water(s)
        if what == "food_idea":
            now = datetime.fromtimestamp(self.clock())
            menu = health.menu_for(s["profile"]["diet"], now.toordinal())
            pick = menu[0 if now.hour < 11 else 1 if now.hour < 16 else min(2, len(menu) - 1)]
            return f"How about this: {pick['food']}."
        if what == "status":
            day = self.store.day_summary(datetime.fromtimestamp(self.clock()))
            rows = self.store.q("SELECT * FROM minutes WHERE ts>? ORDER BY ts DESC", (self.clock() - 3 * 3600,))
            out = [f"You have been here {rules.streak_minutes(rows, self.clock())} minutes since your last break.", self._water(s)]
            if day["posture_bad_pct"] is not None:
                out.append(f"You slouched about {day['posture_bad_pct']} percent of the time.")
            return " ".join(out)
        if not self.brain.on:
            return "I only know everyday commands for now. " + HELP
        try:
            # Only what was typed or said to Guardian goes along. Never readings or screening results.
            past, last = [], None
            for m in list(self.talk)[:-1][-8:]:
                role = "user" if m["who"] == "you" else "model"
                if m["kind"] == "gemini" and role != last:
                    past.append({"role": role, "parts": [{"text": m["text"]}]})
                    last = role
            reply = self.brain.chat(text, past if past and past[0]["role"] == "user" and past[-1]["role"] == "model" else ())
            with self.lock:
                self.talk[-1]["kind"] = "gemini"
            return reply or "I have no answer to that."
        except BrainError as e:
            return str(e)

    def _water(self, s):
        goal = health.water_goal(s)
        ml = self.store.day_summary(datetime.fromtimestamp(self.clock()))["water_ml"]
        return f"You are at {ml} of {goal} millilitres today." if goal else f"You have had {ml} millilitres today."
