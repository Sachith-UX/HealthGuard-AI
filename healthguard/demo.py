"""Fills a separate, temporary database with invented data so the dashboard can be explored."""
import random
import time
from datetime import datetime, timedelta


def fill(store):
    rnd = random.Random(7)
    store.save_settings({"consent": True, "mic_enabled": True, "calibration": {"neck": 0.6, "scale": 1}, "profile": {
        "name": "Demo", "age": 41, "sex": "female", "height_cm": 165, "weight_kg": 70, "waist_cm": 86, "family_diabetes": True}})
    now = datetime.now()
    rows = []
    for back in range(28, -1, -1):
        day = (now - timedelta(days=back)).replace(hour=0, minute=0, second=0, microsecond=0)
        if back and day.weekday() == 6:
            continue
        t, end = day + timedelta(hours=8, minutes=rnd.randint(20, 50)), day + timedelta(hours=17, minutes=rnd.randint(0, 80))
        if back == 0:
            # Today always shows a full stretch, whatever the time is when the demo starts.
            end = now
            t = max(day, now - timedelta(hours=8))
        start = t
        rate = rnd.uniform(9, 13)
        while t < end:
            work = min(rnd.randint(25, 85), int((end - t).total_seconds() // 60) or 1)
            phone_at, phone_len = rnd.randint(0, work), rnd.randint(3, 12) if rnd.random() < .5 else 0
            for i in range(work):
                face = rnd.uniform(18, 30)
                rows.append((int((t + timedelta(minutes=i)).timestamp()) // 60 * 60, 1, 30, face,
                             round(face / 60 * rate * rnd.uniform(.6, 1.4)), rnd.random() * .3, int(rnd.random() < .01),
                             rnd.gauss(57, 5), max(0, min(1, rnd.gauss(.25, .25))),
                             .9 if phone_at <= i < phone_at + phone_len else 0))
            t += timedelta(minutes=work)
            gap = rnd.randint(4, 12) if t.hour != 12 else 45
            for i in range(gap):
                if t + timedelta(minutes=i) < end:
                    rows.append((int((t + timedelta(minutes=i)).timestamp()) // 60 * 60, 0, 30, 0, 0, 0, 0, None, None, 0))
            t += timedelta(minutes=gap)
        span = (end - start).total_seconds()

        def at(f):
            return (start + timedelta(seconds=span * f)).timestamp()
        for f in sorted(rnd.random() for _ in range(rnd.randint(4, 7))):
            store.add_event("water", 250, ts=at(f))
        store.add_event("water", 60, "Seen by camera", "camera", at(.33))
        store.add_event("meal", 1, "Rice, lentils and greens", ts=at(.45))
        for f in (.45, .7, .8)[:rnd.randint(1, 3)]:
            store.add_event("veg", 1, ts=at(f))
        store.add_event("sleep", rnd.choice([6, 6.5, 7, 7.5]), ts=at(.02))
        if rnd.random() < .5:
            store.add_event("exercise", rnd.choice([15, 20, 30]), ts=at(.95))
    with store.lock, store.db:
        store.db.executemany("INSERT OR REPLACE INTO minutes VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
    t = time.time()
    for i in range(17):
        store.add_event("cough", 1, "Heard near the computer", "microphone", t - i * 420)
    for i in range(2):
        store.add_event("sneeze", 1, "Heard near the computer", "microphone", t - 900 - i * 60)
    store.add_alert("move_break", "Time to stand up", "You have been at the screen for 52 minutes. Stand, stretch or walk for a few minutes.", True, t - 7000)
    store.add_alert("water", "Have some water", "No drink has been seen or logged for a while. A glass of water would be good now.", False, t - 3100)
