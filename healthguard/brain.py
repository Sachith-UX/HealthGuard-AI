"""Gemini, only when the person adds their own free key. It names food and drinks, and chats.

It never gets health readings, screening results, sound, or an uncovered face: Google may read what is sent on the free plan,
and its terms do not allow medical advice.
"""
import base64
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

log = logging.getLogger("healthguard.brain")
URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
LOOK_GAP_S = 60

LOOK = """This is a webcam picture of a person at a desk. Part of the face is covered on purpose. Say only what they are eating or drinking.
Answer with JSON only: {"eating": true or false, "drinking": true or false, "item": "short name, or empty", "fruit_veg_portions": 0 to 3,
"sweet": true or false, "confidence": 0 to 1}. Eating or drinking means food or a drink is in the hand, at the mouth, or in a dish being eaten from.
If you cannot tell, use false and a low confidence. Do not describe the person."""

CHAT = """You are Guardian, a friendly voice assistant in a desk wellbeing app. Reply in one or two short spoken sentences, with no lists or markdown.
You can talk about food ideas, breaks, stretching, drinks and everyday things. You are not a medical service: if asked about symptoms, illness or
medicine, say you cannot advise on that and suggest a doctor or pharmacist. Never guess facts about the person."""


class BrainError(Exception):
    """The message can be shown to the person."""


def read_json(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


def clean_look(d):
    """Only the expected fields, with safe types. None when the answer is unusable."""
    if not isinstance(d, dict):
        return None
    try:
        portions = max(0, min(3, round(float(d.get("fruit_veg_portions") or 0))))
        sure = max(0.0, min(1.0, float(d.get("confidence") or 0)))
    except (TypeError, ValueError):
        return None
    return {"eating": d.get("eating") is True, "drinking": d.get("drinking") is True, "item": str(d.get("item") or "").strip()[:60],
            "portions": portions, "sweet": d.get("sweet") is True, "confidence": sure}


class Brain:
    def __init__(self, settings, clock=time.time):
        self.settings, self.clock = settings, clock      # settings is a function
        self.lock = threading.Lock()
        self.day, self.used = None, 0
        self.blocked_until, self.problem = 0, ""
        self.last_look = 0

    @property
    def on(self):
        return bool(self.settings()["gemini_key"])

    def status(self):
        s = self.settings()
        self._new_day()
        return {"on": self.on, "used": self.used, "limit": s["gemini_daily_limit"], "problem": self.problem, "last_look": int(self.last_look)}

    def _new_day(self):
        today = datetime.fromtimestamp(self.clock()).date()
        if today != self.day:
            self.day, self.used = today, 0

    def ask(self, parts, system="", as_json=False, history=()):
        s = self.settings()
        with self.lock:
            self._new_day()
            if not s["gemini_key"]:
                raise BrainError("Add a free Gemini key in Settings first.")
            if self.clock() < self.blocked_until:
                raise BrainError(self.problem)
            if self.used >= s["gemini_daily_limit"]:
                raise BrainError("Today's Gemini limit is used up. Everything else keeps working.")
            self.used += 1
        body = {"contents": [*history, {"role": "user", "parts": parts}]}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if as_json:
            body["generationConfig"] = {"responseMimeType": "application/json"}
        # The key goes in a header, so it never shows up in an address or a log.
        req = urllib.request.Request(URL.format(s["gemini_model"]), json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "x-goog-api-key": s["gemini_key"]})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()
            self.problem = ""
            return text
        except urllib.error.HTTPError as e:
            detail = e.read(2000).decode("utf-8", "replace")
            log.warning("gemini answered %s", e.code)
            if e.code == 429:
                self._block(900, "The free Gemini limit is reached. It tries again later.")
            elif e.code in (401, 403) or "API_KEY" in detail or "API key" in detail:
                self._block(3600, "Google did not accept the Gemini key. Check it in Settings.")
            elif e.code == 404:
                self._block(3600, "That Gemini model is not available. Change it in Settings.")
            else:
                self._block(120, "Gemini had a problem. It tries again soon.")
            raise BrainError(self.problem) from None
        except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
            log.warning("gemini failed: %s", type(e).__name__)
            self._block(60, "Gemini could not be reached.")
            raise BrainError(self.problem) from None

    def _block(self, seconds, why):
        self.blocked_until, self.problem = self.clock() + seconds, why

    def reset(self):
        """After the key or model changed."""
        self.blocked_until, self.problem = 0, ""

    def may_look(self):
        return self.on and self.clock() - self.last_look >= LOOK_GAP_S and self.clock() >= self.blocked_until

    def look(self, jpeg):
        self.last_look = self.clock()
        return clean_look(read_json(self.ask([{"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}, {"text": LOOK}], as_json=True)))

    def chat(self, text, history=()):
        return re.sub(r"[*_#`]", "", self.ask([{"text": text}], CHAT, history=history))[:600]
