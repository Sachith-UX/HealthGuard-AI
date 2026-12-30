import time
from datetime import datetime, timedelta

import numpy as np
import pytest

from healthguard import health, rules, screening, server, system
from healthguard.config import DEFAULTS, HOST, PORT
from healthguard.monitor import Monitor
from healthguard.signals import Tracker, box_near_mouth, distance_cm, focal_px, posture_is_bad
from healthguard.storage import Store

HDR = {"Host": f"{HOST}:{PORT}"}


def make_face(ear=0.3, mouth=0.05, cx=320, cy=240, width=160):
    """A synthetic set of 478 face points with the given eye and mouth openness."""
    p = np.zeros((478, 2)) + (cx, cy)
    p[1], p[234], p[454] = (cx, cy + 10), (cx - width / 2, cy), (cx + width / 2, cy)
    for idx, ex in (((33, 160, 158, 133, 153, 144), cx - 40), ((362, 385, 387, 263, 373, 380), cx + 40)):
        w, h = 30, 30 * ear
        for i, (dx, dy) in zip(idx, ((-w / 2, 0), (-5, -h / 2), (5, -h / 2), (w / 2, 0), (5, h / 2), (-5, h / 2))):
            p[i] = (ex + dx, cy - 30 + dy)
    p[469], p[471], p[474], p[476] = (cx - 34, cy - 30), (cx - 46, cy - 30), (cx + 46, cy - 30), (cx + 34, cy - 30)
    p[78], p[308], p[13], p[14] = (cx - 25, cy + 45), (cx + 25, cy + 45), (cx, cy + 45 - 25 * mouth), (cx, cy + 45 + 25 * mouth)
    return p


def run(tracker, seconds, face_at, fps=20):
    for i in range(int(seconds * fps)):
        tracker.face(i / fps, face_at(i / fps), 500)


# signals ---------------------------------------------------------------------
def test_counts_blinks():
    t = Tracker()
    run(t, 20, lambda s: make_face(0.08 if s > 2 and s % 4 < 0.15 else 0.3))
    assert t.result()["blinks"] == 4
    assert t.result()["long_closed_s"] == 0


def test_narrow_eyes_are_not_seen_as_closed():
    t = Tracker()
    run(t, 20, lambda s: make_face(0.05 if s > 2 and s % 5 < 0.15 else 0.16))
    assert t.result()["blinks"] == 3 and t.result()["long_closed_s"] == 0


def test_long_closure_is_not_a_blink():
    t = Tracker()
    run(t, 10, lambda s: make_face(0.05 if 4 < s < 7 else 0.3))
    r = t.result()
    assert r["blinks"] == 0 and 2 < r["long_closed_s"] < 3


def test_yawn_counted_once():
    t = Tracker()
    run(t, 10, lambda s: make_face(mouth=0.9 if 3 < s < 7 else 0.05))
    assert t.result()["yawns"] == 1


def test_talking_is_not_a_yawn():
    t = Tracker()
    run(t, 10, lambda s: make_face(mouth=0.9 if s % 1 < 0.5 else 0.05))
    assert t.result()["yawns"] == 0


def test_no_face_means_no_readings():
    t = Tracker()
    run(t, 5, lambda s: None)
    r = t.result()
    assert r["face_s"] == 0 and r["distance_cm"] is None and r["blinks"] == 0


def test_distance_from_iris():
    assert distance_cm(make_face(), 500) == pytest.approx(500 * 11.7 / 12 / 10, rel=0.01)
    assert focal_px(640, 90) == pytest.approx(320)


def test_drink_needs_cup_held_at_mouth_and_has_cooldown():
    t = Tracker()
    t.face(0, make_face(), 500)
    at_mouth, on_desk = (300, 270, 350, 340), (500, 400, 560, 470)
    assert box_near_mouth(at_mouth, make_face()) and not box_near_mouth(on_desk, make_face())
    for s in np.arange(0, 5, 0.4):
        t.objects(s, [("cup", 0.8, on_desk)])
    assert t.events == []
    for s in np.arange(5, 12, 0.4):
        t.objects(s, [("cup", 0.8, at_mouth)])
    assert t.events == [("drink", "")]


def test_posture_rules():
    cal, good = {"neck": 0.6, "shoulder_tilt": 5}, {"neck": 0.58, "shoulder_tilt": 2}
    assert not posture_is_bad(good, 3, cal)
    assert posture_is_bad({"neck": 0.4, "shoulder_tilt": 2}, 3, cal)
    assert posture_is_bad({"neck": 0.6, "shoulder_tilt": -9}, 3, cal)
    assert posture_is_bad(good, 25, cal)
    assert not posture_is_bad({"neck": 0.4, "shoulder_tilt": 2}, 3, None)


# rules -----------------------------------------------------------------------
NOON = datetime(2026, 3, 4, 12, 0)
DAY = {"screen_min": 60, "meals": 1}


def settings(**kw):
    return {**DEFAULTS, "consent": True, **kw}


def rows(n, now=NOON, **kw):
    base = dict(present=1, face_s=25, blinks=6, long_closed_s=0, yawns=0, distance_cm=60, posture_bad=0.1, phone_frac=0)
    return [{**base, **kw, "ts": int(now.timestamp()) - 60 * i} for i in range(n)]


def due(minutes, now=NOON, s=None, last=None, drink=None, day=DAY):
    return rules.due_alerts(now, minutes, s or settings(), last or {}, drink or now.timestamp(), day, now.timestamp())


def test_healthy_work_is_silent():
    assert due(rows(15)) == {}


def test_break_reminders():
    assert set(due(rows(25))) == {"eye_break"}
    assert "move_break" in due(rows(55))


def test_a_real_break_resets_the_streak():
    m = rows(60)
    for r in m[10:15]:
        r["present"] = 0
    assert rules.streak_minutes(m, NOON.timestamp()) == 10


def test_sleeping_computer_counts_as_a_break():
    m = rows(60)
    assert rules.streak_minutes(m[:8] + m[30:], NOON.timestamp()) == 8


def test_each_signal_alert():
    assert "too_close" in due(rows(10, distance_cm=35))
    assert "posture" in due(rows(10, posture_bad=0.9))
    assert "low_blink" in due(rows(10, blinks=1))
    assert "drowsy" in due(rows(10, long_closed_s=6))
    assert "phone" in due(rows(20, phone_frac=0.9))
    assert "screen_limit" in due(rows(10), day={"screen_min": 500, "meals": 1})


def test_water_reminder_respects_fluid_limit():
    n = NOON.timestamp()
    limited = settings(profile={**DEFAULTS["profile"], "fluid_limit": True})
    args = (rows(10), settings(), {}, n - 6000, DAY, n - 9000)
    assert "water" in rules.due_alerts(NOON, *args)
    assert "water" not in rules.due_alerts(NOON, args[0], limited, *args[2:])


def test_nobody_there_means_no_alert():
    assert due(rows(60, present=0)) == {}


def test_choose_is_quiet_when_it_should_be():
    d = {"water": "x", "move_break": "y"}
    n = NOON.timestamp()
    assert rules.choose(d, NOON, settings(), {}, 0, busy=True) is None
    assert rules.choose(d, NOON, settings(), {"posture": n - 60}, 0, False) is None
    assert rules.choose(d, NOON, settings(), {}, 0, False)[0] == "move_break"
    assert rules.choose(d, NOON, settings(), {}, 0, False)[3] is True
    assert rules.choose(d, NOON, settings(), {}, n - 60, False)[3] is False
    assert rules.choose(d, NOON, settings(disabled_alerts=["move_break"]), {}, 0, False)[0] == "water"
    late = datetime(2026, 3, 4, 23, 30)
    assert rules.choose(d, late, settings(), {}, 0, False) is None
    kind, *_, speak = rules.choose({**d, "late": "z"}, late, settings(), {}, 0, False)
    assert kind == "late" and speak is False


def test_quiet_hours_cross_midnight():
    f = rules.in_quiet_hours
    assert f(datetime(2026, 1, 1, 23), "22:00", "07:00") and f(datetime(2026, 1, 1, 6), "22:00", "07:00")
    assert not f(NOON, "22:00", "07:00") and f(NOON, "11:00", "13:00")


# health guidance -----------------------------------------------------------------
def profile(**kw):
    return settings(profile={**DEFAULTS["profile"], **kw})


def checkup_names(s, days=()):
    return " | ".join(c["test"] for c in health.suggested_checkups(s, list(days)))


def test_body_numbers():
    b = health.body_numbers(profile(height_cm=170, weight_kg=70, waist_cm=90)["profile"])
    assert (b["bmi"], b["band"], b["waist_band"]) == (24.2, "healthy", "raised")
    assert health.body_numbers(profile(height_cm=170, weight_kg=70, asian_cutoffs=True)["profile"])["band"] == "above"
    assert health.body_numbers(profile(height_cm=170, weight_kg=70, pregnant=True)["profile"])["bmi"] is None


def test_checkups_follow_guidelines():
    assert "Blood sugar" in checkup_names(profile(age=40, height_cm=170, weight_kg=80))
    assert "Blood sugar" not in checkup_names(profile(age=25, height_cm=170, weight_kg=60))
    assert "Blood pressure" in checkup_names(profile(age=25))
    assert "Eye test" in checkup_names(profile(age=45))


def test_water_goal():
    assert health.water_goal(profile(sex="male")) == 2000
    assert health.water_goal(profile(sex="female", pregnant=True)) == 1900
    assert health.water_goal(profile(fluid_limit=True)) is None


def test_every_question_has_advice_and_emergencies_come_first():
    keys = [k for g in health.QUESTIONS for k, _ in g["items"]]
    assert sorted(keys) == sorted(health.ADVICE)
    r = health.assess(["gums", "tired", "chest_pain", "bogus"])
    assert [x["level"] for x in r] == ["emergency", "soon", "routine"]


def test_menu_respects_diet():
    vegan = {n for o in health.MENU.values() for n, d in o if d == "vegan"}
    for day in range(12):
        assert {m["food"] for m in health.menu_for("vegan", day)} <= vegan


def test_personal_baseline_flags_only_odd_days():
    base = dict(tracked=480, phone_min=20, distance_cm=60, posture_bad_pct=20, long_closed_pct=1, water_ml=1500)
    days = [dict(base, screen_min=400 + i * 5, blink_rate=12 + i % 3) for i in range(14)]
    b = health.personal_baseline(days)
    assert health.unusual(days[5], b) == []
    odd = health.unusual(dict(days[5], blink_rate=4), b)
    assert [(o["key"], o["direction"]) for o in odd] == [("blink_rate", "lower")]
    assert health.personal_baseline(days[:5]) == {}


def test_scan_only_compares_with_own_history():
    look = dict(eye_redness=8.0, skin_redness=15.0, brightness=140.0)
    assert not health.scan_result(None, [])["ok"]
    assert not health.scan_result({**look, "brightness": 20}, [])["ok"]
    past = [{"looks": {**look, "eye_redness": 8 + i * .2}} for i in range(6)]
    assert "usual" in health.scan_result(look, past)["message"]
    assert "redder" in health.scan_result({**look, "eye_redness": 20}, past)["message"]


# storage, monitor and server ---------------------------------------------------------
@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


class FakeVision:
    preview = None

    def __init__(self, sample):
        self.result = sample

    def sample(self, *a, **k):
        return self.result


SAMPLE = dict(watched_s=30, face_s=28, blinks=6, long_closed_s=0, yawns=0, distance_cm=60, posture_bad=0,
              phone_frac=0, neck=0.6, shoulder_tilt=2.0, events=[("drink", ""), ("food_seen", "banana")])


def test_monitor_records_and_alerts(store, monkeypatch):
    monkeypatch.setattr(system, "on_a_call", lambda: False)
    monkeypatch.setattr(system, "idle_seconds", lambda: None)
    spoken, shown = [], []
    monkeypatch.setattr(system, "speak", lambda *a: spoken.append(a))
    start = NOON.timestamp()
    clock = [start]
    m = Monitor(store, FakeVision(SAMPLE), lambda *a: shown.append(a), lambda: clock[0])
    store.save_settings({"consent": True})
    for i in range(55):
        clock[0] = start + i * 60
        m.tick(store.settings())
        m.vision.result = {**SAMPLE, "events": []}
    d = store.day_summary(NOON)
    assert d["screen_min"] == 55 and d["water_ml"] == 60 and d["blink_rate"] == pytest.approx(12.9, abs=.1)
    assert [t for t, _ in shown] == ["Rest your eyes", "Rest your eyes", "Time to stand up"]
    assert len(spoken) == 1


def test_camera_stays_off_when_paused_or_on_a_call(store, monkeypatch):
    class Boom:
        def sample(self, *a, **k):
            raise AssertionError("camera was opened")

        def close(self):
            pass
    m = Monitor(store, Boom(), print)
    m.pause(10)
    m.tick(settings())
    m.pause(0)
    monkeypatch.setattr(system, "on_a_call", lambda: True)
    m.tick(settings())
    assert store.q("SELECT present FROM minutes") == [{"present": 1}]
    m.request = "calibrate"
    m._run_request({**DEFAULTS})
    assert not m.request_result["ok"]


def test_calibration(store):
    m = Monitor(store, FakeVision({**SAMPLE, "distance_cm": 50}), print)
    m.request = "calibrate"
    m._run_request(settings())
    assert store.settings()["calibration"] == {"neck": 0.6, "shoulder_tilt": 2.0, "scale": 1.2}


@pytest.fixture
def client(store):
    m = Monitor(store, FakeVision(SAMPLE), print)
    c = server.create_app(store, m).test_client()
    page = c.get("/", headers=HDR).get_data(as_text=True)
    c.auth = {**HDR, "X-HealthGuard": page.split('hg-token" content="')[1].split('"')[0]}
    return c


def test_server_blocks_other_sites(client):
    assert client.get("/api/today", headers=HDR).status_code == 403
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert client.get("/api/today", headers=client.auth).status_code == 200


def test_every_endpoint_answers(client):
    for path in ("history", "history?days=30", "plan", "questions", "settings", "export", "camera/result"):
        assert client.get("/api/" + path, headers=client.auth).status_code == 200, path


def test_log_and_validate(client, store):
    def post(path, body):
        return client.post("/api/" + path, json=body, headers=client.auth)
    i = post("event", {"kind": "water", "value": 250}).json["id"]
    assert store.day_summary()["water_ml"] == 250
    client.delete(f"/api/event/{i}", headers=client.auth)
    assert store.day_summary()["water_ml"] == 0
    assert post("event", {"kind": "water", "value": 99999}).status_code == 400
    assert post("event", {"kind": "drug", "value": 1}).status_code == 400
    assert post("settings", {"profile": {"age": 12}}).status_code == 400
    assert post("settings", {"quiet_start": "25:00"}).status_code == 400
    assert post("settings", {"profile": {"age": 30}, "unknown": 1}).json["settings"]["profile"]["age"] == 30


def test_delete_everything(client, store, monkeypatch):
    monkeypatch.setattr(system, "set_autostart", lambda on: None)
    store.save_settings({"consent": True})
    store.add_event("water", 250)
    assert client.post("/api/delete-all", json={}, headers=client.auth).status_code == 400
    assert client.post("/api/delete-all", json={"confirm": "DELETE"}, headers=client.auth).status_code == 200
    assert store.q("SELECT * FROM events") == [] and store.settings()["consent"] is False


def test_old_data_is_purged(store):
    store.add_event("water", 250, ts=time.time() - 400 * 86400)
    store.add_event("water", 250)
    store.purge(365)
    assert len(store.q("SELECT * FROM events")) == 1


def test_history_covers_each_day_once(store):
    dates = [d["date"] for d in store.history(5)]
    assert dates == [(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4, -1, -1)]


@pytest.mark.skipif(system.sys.platform != "linux", reason="writes a Linux autostart file")
def test_autostart_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    system.set_autostart(True)
    f = tmp_path / "autostart" / "healthguard-ai.desktop"
    assert "run.py" in f.read_text() and "--background" in f.read_text()
    system.set_autostart(False)
    assert not f.exists()


# live screening ---------------------------------------------------------------------------
class FakeModel:
    """Stands in for a trained model. probs is called with the number of crops seen so far."""

    def __init__(self, task, classes, probs):
        self.task, self.classes, self.probs, self.n = task, classes, probs, 0
        self.info = {"input": 160, "limits": [2.0] + [0.5] * (len(classes) - 1), "report": {}}

    def run(self, img):
        self.n += 1
        return np.array(self.probs(self.n), float), np.ones((len(self.classes), 5, 5), np.float32)


def big_face(ear=0.3):
    p = make_face(ear * 70 / 30, cx=640, cy=360, width=360)
    p[133], p[362] = p[33] + (70, 0), p[263] - (70, 0)
    for i in (151, 50, 280, 199, 61, 291, 105, 334):
        p[i] = (640, 360)
    p[61], p[291], p[105], p[334] = (580, 420), (700, 420), (560, 300), (720, 300)
    p[0], p[2] = (640, 180), (640, 560)
    return p


FRAME = np.random.default_rng(0).integers(90, 170, (720, 1280, 3), np.uint8)


def session(probs, frames=20, p=None, task="eye", classes=("healthy", "red_eye")):
    agent = screening.Agent({task: FakeModel(task, list(classes), probs)})
    for i in range(frames):
        agent.step(FRAME, big_face() if p is None else p, i * 0.2)
    return agent


def test_steady_sign_is_reported_and_one_bad_frame_is_not():
    r = session(lambda n: (0.2, 0.8)).result()
    assert [f["key"] for f in r["findings"]] == ["red_eye"] and r["findings"][0]["picture"].startswith("data:image")
    assert sorted(r["findings"][0]["where"]) == ["left eye", "right eye"]
    assert session(lambda n: (0.02, 0.98) if n < 6 else (0.9, 0.1)).result()["findings"] == []


def test_agent_finishes_when_it_has_enough():
    a = session(lambda n: (0.9, 0.1), frames=8)
    assert 0 < a.progress < 1 and not a.finished(2)
    assert session(lambda n: (0.9, 0.1), frames=16).finished(3)
    assert a.finished(screening.TIME_LIMIT_S + 1)


def test_agent_guides_the_person():
    say = screening.frame_problem
    assert "whole face" in say(FRAME, None)
    assert "closer" in say(FRAME, make_face(cx=640, cy=360, width=100) + 0.0)
    assert "dark" in say(FRAME // 6, big_face())
    assert "eyes" in say(FRAME, big_face(ear=0.03))
    assert "blurry" in say(np.full_like(FRAME, 128), big_face())
    assert say(FRAME, big_face()) is None


def test_poor_frames_are_never_judged():
    a = session(lambda n: (0.0, 1.0), p=make_face(cx=640, cy=360, width=100))
    r = a.result()
    assert r["findings"] == [] and r["checked"] == [] and a.models["eye"].n == 0


def test_uneven_face():
    p = big_face()
    assert screening.face_unevenness(p) < 0.01
    p[291] += (0, 45)
    a = session(lambda n: (0.9, 0.1), p=p)
    assert [f["key"] for f in a.result()["findings"]] == ["uneven_face"]


def test_answers_raise_urgency_but_never_lower_it():
    c = screening.conclude
    assert c("red_eye", set())["level"] == "routine"
    assert c("red_eye", {0, 2})["level"] == "urgent"
    assert c("uneven_face", {0})["level"] == "emergency" and len(c("uneven_face", {0})["advice"]) == 1
    assert c("cloudy_pupil", {1})["level"] == "soon"
    for key, s in screening.SIGNS.items():
        assert {lv for _, lv, _ in s["ask"]} | {s["level"]} <= set(screening.RANK), key


def test_daily_check_needs_two_days():
    lim = {"eye": (["healthy", "red_eye"], [None, 0.5])}
    bad, good = [{"eye/left eye": [0.2, 0.8]}] * 4, [{"eye/left eye": [0.9, 0.1]}] * 4
    f = screening.repeated_signs
    assert f([bad, good], lim) == [] and f([bad, good, bad], lim) == ["red_eye"]
    assert f([bad[:2], bad], lim) == []                       # too few looks on one day


def test_quiet_check_runs_every_ten_minutes_and_alerts_once(store, monkeypatch):
    monkeypatch.setattr(system, "on_a_call", lambda: False)
    monkeypatch.setattr(system, "idle_seconds", lambda: 1)
    monkeypatch.setattr(system, "speak", lambda *a: None)
    looks, shown, clock = [], [], [NOON.timestamp()]

    class V:
        def sample(self, *a, agent=None, **k):
            if agent:
                looks.append(clock[0])
                for i in range(6):
                    agent.step(FRAME, big_face(), i)
            return {**SAMPLE, "events": []}
    m = Monitor(store, V(), lambda *a: shown.append(a[0]), lambda: clock[0])
    m._screeners = {"eye": FakeModel("eye", ["healthy", "red_eye"], lambda n: (0.1, 0.9))}
    store.save_settings({"consent": True, "auto_screen": True, "eye_break_min": 120, "move_break_min": 180, "water_gap_min": 300})
    for day in range(2):
        for i in range(35):
            clock[0] = NOON.timestamp() + day * 86400 + i * 60
            m.tick(store.settings())
        assert ("Worth a closer look" in shown) == (day == 1)
    assert shown.count("Worth a closer look") == 1 and len(looks) == 8
    m2 = Monitor(store, V(), print)
    m2._screeners = m._screeners
    assert m2._quiet_agent(store.settings() | {"auto_screen": False}) is None


def test_live_session_through_the_server(store, monkeypatch):
    class V:
        preview = None

        def live(self, settings, agent, stop):
            for i in range(20):
                agent.step(FRAME, big_face(), i)
            return {"looks": None}
    m = Monitor(store, V(), print)
    m._screeners = {"eye": FakeModel("eye", ["healthy", "yellow_deposit"], lambda n: (0.1, 0.9))}
    c = server.create_app(store, m).test_client()
    page = c.get("/", headers=HDR).get_data(as_text=True)
    auth = {**HDR, "X-HealthGuard": page.split('hg-token" content="')[1].split('"')[0]}
    store.save_settings({"consent": True})
    assert c.post("/api/camera/scan", json={}, headers=auth).status_code == 200
    m._run_request(store.settings())
    r = c.get("/api/camera/result", headers=auth).json["result"]
    assert r["findings"][0]["key"] == "yellow_deposit"
    o = c.post("/api/screen/answers", json={"id": r["id"], "answers": {"yellow_deposit": [0]}}, headers=auth).json["outcomes"]
    assert o[0]["level"] == "soon"
    assert "Cholesterol (lipid) blood test" in [x["test"] for x in c.get("/api/plan", headers=auth).json["checkups"]]
    assert "picture" not in str(store.export()["checkups"])   # no image is ever stored
    assert c.post("/api/screen/answers", json={"id": 999}, headers=auth).status_code == 400


@pytest.mark.skipif(not list(screening.MODEL_DIR.glob("*.json")), reason="models are not trained yet")
def test_shipped_models_load_and_match_the_advice():
    models = screening.load_models()
    assert {"eye", "skin"} <= set(models)
    for m in models.values():
        prob, maps = m.run(np.full((192, 192, 3), 128, np.uint8))
        assert prob.sum() == pytest.approx(1, abs=1e-4) and maps.shape[0] == len(m.classes) == len(m.info["limits"])
        assert set(m.classes[1:]) <= set(screening.SIGNS)
        assert sum(v < 1 for v in m.info["limits"][1:]) >= 3


def test_unsure_result_when_votes_are_split():
    def split(n):
        return (0.02, 0.49, 0.49)
    a = screening.Agent({"eye": FakeModel("eye", ["healthy", "red_eye", "lid_swelling"], split)})
    a.models["eye"].info["unsure_limit"] = 0.9
    for i in range(20):
        a.step(FRAME, big_face(), i)
    f = a.result()["findings"]
    assert [x["key"] for x in f] == ["unsure_eye"] and f[0]["questions"] and f[0]["picture"]
    a.models["eye"].info["limits"] = [2.0, 0.4, 0.9]           # a named sign replaces "not sure"
    assert [x["key"] for x in a.result()["findings"]] == ["red_eye"]
