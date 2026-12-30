"""Decides when to speak up, and stays quiet the rest of the time."""
from datetime import datetime

TITLES = {
    "eye_break": "Rest your eyes", "move_break": "Time to stand up", "too_close": "Sit back a little",
    "posture": "Check your posture", "low_blink": "Remember to blink", "drowsy": "You look tired",
    "water": "Have some water", "phone": "Put the phone down for a bit", "screen_limit": "Long screen day",
    "late": "Time to wind down", "breakfast": "Breakfast time?", "lunch": "Have you had lunch?", "dinner": "Have you had dinner?",
    "cough": "You are coughing a lot", "sneeze": "Bless you",
    "screening": "Worth a closer look",
}
# When several are due together, the first one listed wins. True = may also be spoken.
PRIORITY = [("drowsy", True), ("move_break", True), ("too_close", False), ("posture", False), ("lunch", True), ("dinner", True), ("breakfast", True), ("water", True),
            ("cough", True), ("sneeze", False), ("screening", False),
            ("eye_break", False), ("low_blink", False), ("phone", False), ("screen_limit", True),
            ("late", True)]
COOLDOWN_MIN = {"drowsy": 60, "too_close": 25, "posture": 30, "low_blink": 45, "phone": 45,
                "screen_limit": 24 * 60, "late": 24 * 60, "cough": 180, "sneeze": 180, "screening": 72 * 60}
BREAK_RESET_MIN = 3
MEALS = ("breakfast", "lunch", "dinner")
MEAL_WAIT_MIN, MEAL_REPEAT_MIN, MEAL_WINDOW_MIN = 20, 45, 150
MEAL_ASK = {"breakfast": "I have not seen you eat this morning. Have you had breakfast?",
            "lunch": "It is past your lunch time. Have you eaten? If not, now is a good moment.",
            "dinner": "It is past your dinner time. Have you eaten? If not, take a proper break for it."}


def meal_due(now, settings, last_meal_ts):
    """The meal that is overdue now, or None. A meal up to 90 minutes before its time counts."""
    for meal in MEALS:
        h, m = map(int, settings[meal + "_time"].split(":"))
        at = now.replace(hour=h, minute=m, second=0, microsecond=0).timestamp()
        late = (now.timestamp() - at) / 60
        if MEAL_WAIT_MIN <= late <= MEAL_WINDOW_MIN:
            return None if (last_meal_ts or 0) >= at - 90 * 60 else meal
    return None


def in_quiet_hours(now, start, end):
    t = now.strftime("%H:%M")
    return start <= t < end if start <= end else (t >= start or t < end)


def streak_minutes(minutes, now_ts):
    """Minutes at the screen since the last real break. minutes = rows, newest first."""
    streak, last = 0, now_ts
    for m in minutes:
        # A gap in the records (sleep, shutdown) is a break too.
        if last - m["ts"] > (BREAK_RESET_MIN + 1) * 60:
            break
        if m["present"]:
            streak += 1
            last = m["ts"]
    return streak


def _recent(minutes, now_ts, span_min):
    return [m for m in minutes if now_ts - m["ts"] <= span_min * 60]


def due_alerts(now, minutes, settings, last_alert, last_drink_ts, day, first_seen_ts, last_meal_ts=None, sounds=None):
    """Returns {kind: message} for everything worth saying now, before cooldowns.

    minutes: rows from the last 3 hours, newest first. last_alert: {kind: ts}.
    """
    ts = now.timestamp()
    if not minutes or not minutes[0]["present"]:
        return {}                                   # nobody there, nothing to say
    due = {}
    streak = streak_minutes(minutes, ts)

    if streak >= settings["move_break_min"] and ts - last_alert.get("move_break", 0) >= settings["move_break_min"] * 60:
        due["move_break"] = f"You have been at the screen for {streak} minutes. Stand, stretch or walk for a few minutes."
    if streak >= settings["eye_break_min"] and ts - last_alert.get("eye_break", 0) >= settings["eye_break_min"] * 60:
        due["eye_break"] = "Look at something about 6 metres (20 feet) away for 20 seconds."

    last5 = _recent(minutes, ts, 6)
    close = [m["distance_cm"] for m in last5 if m["distance_cm"]]
    if len(close) >= 3 and sum(d < settings["min_distance_cm"] for d in close) >= 3:
        due["too_close"] = "Your face is close to the screen. Move back to about an arm's length."
    slouch = [m["posture_bad"] for m in last5 if m["posture_bad"] is not None]
    if len(slouch) >= 3 and sum(p > 0.6 for p in slouch) >= 3:
        due["posture"] = "Sit tall, relax your shoulders and bring your screen up to eye level."

    last10 = _recent(minutes, ts, 11)
    face = sum(m["face_s"] or 0 for m in last10)
    if face >= 150:
        if sum(m["blinks"] or 0 for m in last10) / face * 60 < settings["min_blinks"]:
            due["low_blink"] = "You are blinking less than usual for comfort. Close your eyes gently a few times."
        if sum(m["long_closed_s"] or 0 for m in last10) / face > 0.15:
            due["drowsy"] = "Your eyes have been closing for long moments. Take a proper break, and do not drive while sleepy."
    if sum(m["yawns"] or 0 for m in _recent(minutes, ts, 30)) >= 3:
        due["drowsy"] = "You have yawned several times. Take a proper break, and do not drive while sleepy."

    since_drink = ts - max(last_drink_ts or 0, first_seen_ts or ts)
    if (since_drink >= settings["water_gap_min"] * 60 and not settings["profile"].get("fluid_limit")
            and ts - last_alert.get("water", 0) >= settings["water_gap_min"] * 60):
        due["water"] = "No drink has been seen or logged for a while. A glass of water would be good now."

    phone = sum(m["phone_frac"] or 0 for m in _recent(minutes, ts, 30))
    if phone >= settings["phone_limit_min"]:
        due["phone"] = f"Your phone was in view for about {round(phone)} of the last 30 minutes."
    if day["screen_min"] >= settings["screen_limit_h"] * 60:
        due["screen_limit"] = f"You have passed {settings['screen_limit_h']:g} hours at the screen today. Finish up if you can."
    meal = meal_due(now, settings, last_meal_ts)
    if meal and streak >= 3 and ts - last_alert.get(meal, 0) >= MEAL_REPEAT_MIN * 60:
        due[meal] = MEAL_ASK[meal]
    if (sounds or {}).get("cough", 0) >= 6:
        due["cough"] = f"I heard about {sounds['cough']} coughs in the last hour. Have a warm drink. See a doctor if a cough lasts over 3 weeks, or sooner if you feel unwell."
    if (sounds or {}).get("sneeze", 0) >= 4:
        due["sneeze"] = f"I heard about {sounds['sneeze']} sneezes in the last hour. Dust or pollen can do this, so some fresh air may help."
    if in_quiet_hours(now, settings["quiet_start"], settings["quiet_end"]) and streak >= 10:
        due["late"] = "It is late and you are still at the screen. Rest will help more than another hour of work."
    return due


def choose(due, now, settings, last_alert, last_spoken_ts, busy):
    """Picks at most one alert. Returns (kind, title, message, speak) or None."""
    ts = now.timestamp()
    if busy or not due:                              # on a call or paused: hold everything
        return None
    if ts - max(last_alert.values(), default=0) < settings["alert_gap_min"] * 60:
        return None
    quiet = in_quiet_hours(now, settings["quiet_start"], settings["quiet_end"])
    for kind, may_speak in PRIORITY:
        if kind not in due or kind in settings["disabled_alerts"]:
            continue
        if quiet and kind not in ("late", "drowsy"):
            continue
        if ts - last_alert.get(kind, 0) < COOLDOWN_MIN.get(kind, 0) * 60:
            continue
        speak = (settings["voice_enabled"] and may_speak and not quiet
                 and ts - (last_spoken_ts or 0) >= settings["voice_gap_min"] * 60)
        return kind, TITLES[kind], due[kind], speak
    return None


def is_quiet_now(settings, now=None):
    return in_quiet_hours(now or datetime.now(), settings["quiet_start"], settings["quiet_end"])
