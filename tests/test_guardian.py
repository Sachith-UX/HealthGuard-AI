"""Eating, meals, sounds, the assistant, Gemini and the 3D face."""
import json
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest
from test_healthguard import HDR, NOON, SAMPLE, FakeVision, make_face, rows, settings

from healthguard import avatar, brain, ears, health, rules, server, system
from healthguard.assistant import Assistant, understand
from healthguard.brain import Brain, BrainError
from healthguard.monitor import Monitor
from healthguard.signals import Tracker
from healthguard.storage import Store

MOUTH, LAP = [(320, 285)], [(320, 460)]


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


@pytest.fixture
def monitor(store, monkeypatch):
    monkeypatch.setattr(system, "speak", lambda *a: True)
    m = Monitor(store, FakeVision(SAMPLE), lambda *a: None, lambda: NOON.timestamp())
    store.save_settings({"consent": True})
    return m


def bites(tracker, n, start=0):
    for i in range(n):
        for k, hands in enumerate((MOUTH, LAP)):
            t = start + i * 8 + k * 4
            tracker.face(t, make_face(), 500)
            tracker.hands(t, hands)


# eating -------------------------------------------------------------------------
def test_eating_needs_repeated_bites_and_food():
    t = Tracker()
    t.face(0, make_face(), 500)
    t.objects(0, [("spoon", 0.7, (400, 400, 420, 460))])
    bites(t, 2)
    assert t.events == []
    bites(t, 6, 16)
    assert t.events == [("eating", "")] and t.eating          # once per meal


def test_bites_without_food_are_only_a_maybe():
    t = Tracker()
    bites(t, 4)
    assert t.events == [("maybe_eating", "")] and not t.eating


def test_chin_resting_on_a_hand_is_not_eating():
    t = Tracker()
    t.objects(0, [("bowl", 0.7, (400, 400, 420, 460))])
    for s in range(60):
        t.face(s, make_face(), 500)
        t.hands(s, MOUTH)
    assert t.events == []


# meal and sound reminders ----------------------------------------------------------
def test_meal_reminder_follows_the_clock():
    s, at = settings(), lambda h, m=0: datetime(2026, 3, 4, h, m)
    assert rules.meal_due(at(12, 40), s, None) is None
    assert rules.meal_due(at(13), s, None) == "lunch"
    assert rules.meal_due(at(13), s, at(11, 30).timestamp()) is None
    assert rules.meal_due(at(13), s, at(8).timestamp()) == "lunch"
    assert rules.meal_due(at(16), s, None) is None and rules.meal_due(at(20), s, None) == "dinner"


def test_cough_alert_counts_the_last_hour():
    n, day = NOON.timestamp(), {"screen_min": 60, "meals": 1}
    assert "cough" in rules.due_alerts(NOON, rows(5), settings(), {}, n, day, n, n, {"cough": 7})
    assert "cough" not in rules.due_alerts(NOON, rows(5), settings(), {}, n, day, n, n, {"cough": 3})


def test_sounds_are_counted_once_and_unsure_ones_dropped():
    c = ears.SoundCounter()
    assert [c.add(t, "cough") for t in (0, .5, 1.0, 4)] == ["cough", None, None, "cough"]
    assert ears.pick_sound({"Cough": .7, "Sneeze": .5}) == "cough" and ears.pick_sound({"Cough": .2}) is None


def test_only_speech_after_the_wake_word_is_used(monkeypatch):
    got = []
    e = ears.Ears(lambda: True, print, got.append)
    e.said("my bank code is nine", 10)
    e.said("hey guardian i drank a glass of water", 10)
    e.said("they guardian no", 10)
    e.listen_until = 20
    e.said("rice and curry", 15)
    e.said("something private", 16)
    assert got == ["i drank a glass of water", "rice and curry"]


# assistant ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, intent", [
    ("I drank a glass of water", ("drink", {"ml": 250})), ("I had two cups of tea", ("drink", {"ml": 400})), ("drank 300 ml", ("drink", {"ml": 300})),
    ("I had rice and curry for lunch", ("meal", {"food": "rice and curry"})), ("i had lunch", ("meal", {"food": ""})),
    ("I walked twenty minutes", ("exercise", {"minutes": 20})), ("i slept 7.5 hours", ("sleep", {"hours": 7.5})),
    ("how much water did I drink today", ("water_status", {})), ("how am I doing", ("status", {})), ("pause for one hour", ("pause", {"minutes": 60})),
    ("what should i eat for dinner", ("food_idea", {})), ("I have a headache", ("medical", {})), ("i have chest pain", ("emergency", {})),
    ("what medicine should I take", ("medical", {})), ("tell me a joke", (None, {})), ("undo", ("undo", {}))])
def test_understands_everyday_sentences(text, intent):
    assert understand(text) == intent


def test_assistant_logs_undoes_and_takes_an_answer(store):
    a = Assistant(store, Brain(store.settings), lambda m: None)
    assert "250" in a.answer("I drank a glass of water") and store.day_summary()["water_ml"] == 250
    a.answer("undo")
    assert store.day_summary()["water_ml"] == 0
    a.asked("meal")
    a.answer("yes, rice and curry")
    assert store.q("SELECT kind, note FROM events") == [{"kind": "meal", "note": "rice and curry"}]
    a.asked("meal")
    a.answer("not yet")
    assert len(store.q("SELECT * FROM events")) == 1


# Gemini ------------------------------------------------------------------------------
@pytest.fixture
def google(monkeypatch):
    class Fake(BaseHTTPRequestHandler):
        seen, reply = [], (200, "ready")

        def do_POST(self):
            Fake.seen.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            code, text = Fake.reply
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode())

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(brain, "URL", f"http://127.0.0.1:{s.server_port}/{{}}")
    yield Fake
    s.shutdown()


def test_gemini_request_limits_and_errors(store, google):
    b = Brain(store.settings)
    with pytest.raises(BrainError):
        b.chat("hi")
    store.save_settings({"gemini_key": "k" * 30, "gemini_daily_limit": 2})
    google.reply = (200, '```json\n{"eating": true, "item": "Rice", "fruit_veg_portions": 9, "confidence": 0.9}\n```')
    look = b.look(b"jpg")
    assert look["eating"] and look["item"] == "Rice" and look["portions"] == 3 and not look["drinking"]
    path, head, _ = google.seen[0]
    assert "k" * 30 not in path and "k" * 30 in head.values()
    google.reply = (429, "slow down")
    with pytest.raises(BrainError, match="limit"):
        b.chat("hi")
    with pytest.raises(BrainError):
        b.chat("hi")
    assert len(google.seen) == 2                              # blocked, so nothing more was sent


def test_health_talk_never_reaches_gemini(store, google):
    store.save_settings({"gemini_key": "k" * 30})
    a = Assistant(store, Brain(store.settings), lambda m: None)
    for text in ("I have a fever", "chest pain", "I had soup", "how am I doing"):
        a.answer(text)
    assert google.seen == []
    google.reply = (200, "Why did the tea blush?")
    assert a.answer("tell me a joke") == "Why did the tea blush?"
    assert "blink" not in json.dumps(google.seen[0][2])


def test_gemini_corrects_the_camera(monitor, store):
    base = {"eating": False, "drinking": False, "item": "", "portions": 0, "sweet": False, "confidence": .9}
    now = NOON.timestamp()
    monitor._seen("drink", "")
    e = store.q("SELECT id FROM events")[0]["id"]
    monitor.apply_look("drink", e, {**base, "drinking": True, "item": "Black tea"}, now)
    assert store.q("SELECT note FROM events")[0]["note"] == "Black tea"
    monitor.apply_look("drink", e, {**base, "confidence": .3}, now)
    assert len(store.q("SELECT * FROM events")) == 1
    monitor.apply_look("drink", e, base, now)
    assert store.q("SELECT * FROM events") == []
    monitor.apply_look("maybe_eating", None, {**base, "eating": True, "item": "Rice and curry", "portions": 1}, now)
    monitor.apply_look("maybe_eating", None, {**base, "eating": True, "item": "Rice"}, now + 600)
    assert [(r["kind"], r["note"]) for r in store.q("SELECT * FROM events ORDER BY id")] == [("meal", "Rice and curry"), ("veg", "Rice and curry")]


# privacy ---------------------------------------------------------------------------------
def test_faces_are_covered_before_a_picture_leaves():
    img, face = np.random.default_rng(0).integers(0, 255, (480, 640, 3), np.uint8), make_face()
    out = avatar.cover_faces(img, [face])
    eyes = out[200:230, 260:380].reshape(-1, 3)
    assert (eyes == eyes[0]).all() and (out[300:, :] == img[300:, :]).all()


def test_the_key_and_face_stay_private(monitor, store):
    store.save_settings({"gemini_key": "secretsecretsecretsecret"})
    store.save_avatar({"picture": "data:face"})
    c = server.create_app(store, monitor).test_client()
    auth = {**HDR, "X-HealthGuard": c.get("/", headers=HDR).get_data(as_text=True).split('hg-token" content="')[1].split('"')[0]}
    for path in ("settings", "export", "today", "live", "history"):
        body = c.get("/api/" + path, headers=auth)
        assert body.status_code == 200 and "secretsecret" not in body.text and "data:face" not in body.text, path
    assert c.get("/api/avatar", headers=HDR).status_code == 403
    assert c.get("/api/avatar", headers=auth).json["avatar"]
    c.delete("/api/avatar", headers=auth)
    assert store.avatar() is None
    store.save_avatar({"picture": "x"})
    store.delete_everything()
    assert store.avatar() is None and store.settings()["gemini_key"] == ""


def test_microphone_is_off_by_default_when_paused_and_on_calls(monitor, store):
    assert not monitor._may_listen()
    store.save_settings({"mic_enabled": True})
    assert monitor._may_listen()
    monitor.in_call = True
    assert not monitor._may_listen()
    monitor.in_call = False
    monitor.pause(5)
    assert not monitor._may_listen()


# 3D body -----------------------------------------------------------------------------------
def test_body_map_levels(store):
    def level(part, **kw):
        a = dict(day=store.day_summary(), settings=settings(mic_enabled=True), streak=10, coughs_hour=0, sneezes_hour=0, night_h=None, exercise_week=0, overdue_meal=None, last_meal=None)
        a["day"] = {**a["day"], **kw.pop("day", {})}
        return {p["part"]: p["level"] for p in health.body_map(**{**a, **kw}, signs=kw.pop("signs", {}))}[part]
    assert level("eyes") == "unknown" and level("eyes", day={"blink_rate": 4}) == "watch"
    assert level("throat", coughs_hour=8) == "watch" and level("throat", settings=settings()) == "unknown"
    assert level("neck", day={"posture_bad_pct": 80}) == "act" and level("back", streak=75) == "act"
    assert level("stomach", overdue_meal="lunch") == "watch"


def test_face_mesh_has_no_holes():
    from mediapipe.python.solutions.face_mesh_connections import FACEMESH_TESSELATION
    count = {}
    for t in avatar.triangles(FACEMESH_TESSELATION):
        for e in ((t[0], t[1]), (t[1], t[2]), (t[0], t[2])):
            count[e] = count.get(e, 0) + 1
    assert sum(n == 1 for n in count.values()) == 36           # only the outline of the face is open
