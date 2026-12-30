"""The live screening agent.

It watches the camera in real time, tells the person how to sit, runs the trained models on the eyes and skin of
every good frame, and only reports a sign that holds up over many frames. Then it asks a few questions that decide
how soon to see someone. It names what a sign can look like. It never gives a diagnosis.
"""
import base64
import json
import logging
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from .config import ROOT
from .regions import BOXES, crop
from .signals import LEFT_EYE, RIGHT_EYE, eye_openness, facing_camera, mouth_openness

log = logging.getLogger("healthguard.screening")
MODEL_DIR = ROOT / "models" / "screening"

GOOD_FRAMES = 15          # good frames of a region before the agent makes up its mind
TIME_LIMIT_S = 75
MIN_WIDTH = {"eye": 34, "skin": 170, "tongue": 40}      # pixels: eye width, face width, mouth width
UNEVEN_LIMIT = 0.12       # set from everyday face photos, see docs/HOW_IT_WORKS.md

# level: how soon to act if none of the questions apply. Each question can raise it.
SIGNS = {
    "red_eye": {
        "name": "Red or irritated eye", "like": "conjunctivitis (pink eye), allergy or inflammation", "level": "routine",
        "advice": "Rest your eyes and wash your hands often. Do not share towels. See a pharmacist or doctor if it lasts more than a week.",
        "test": "Eye check for the redness",
        "ask": [("Is there eye pain, blurred vision or strong dislike of light?", "urgent", "See an eye doctor today."),
                ("Do you wear contact lenses?", "urgent", "Take them out and see an eye doctor or optician today."),
                ("Is there sticky yellow or green discharge?", "soon", "See a pharmacist or doctor in the next day or two.")]},
    "cloudy_pupil": {
        "name": "Cloudy or pale pupil", "like": "a cataract. Light reflecting in the eye can also look like this", "level": "soon",
        "advice": "Book a full eye examination. Cataracts are common and can be treated.", "test": "Full eye examination for a cloudy lens",
        "ask": [("Did your sight get worse suddenly, or is the eye painful?", "urgent", "See an eye doctor today."),
                ("Do lights have glare or halos, or is your sight slowly getting blurry?", "soon", "Tell the eye doctor. This fits with a cloudy lens.")]},
    "growth": {
        "name": "Raised patch on the white of the eye", "like": "a pterygium or pinguecula, often linked to sun, wind and dust", "level": "routine",
        "advice": "Wear sunglasses that block UV and have it looked at during an eye check.", "test": "Eye check for a patch on the eye",
        "ask": [("Is it growing over the coloured part, or is your sight changing?", "soon", "See an eye doctor in the next 2 weeks."),
                ("Is it painful or bleeding?", "urgent", "See an eye doctor today.")]},
    "lid_swelling": {
        "name": "Swollen or inflamed eyelid", "like": "a stye or blepharitis", "level": "routine",
        "advice": "Hold a clean, warm, damp cloth on the closed lid for 5 to 10 minutes, a few times a day. Do not squeeze it.",
        "test": "Eyelid check if it lasts more than 2 weeks",
        "ask": [("Is the whole area around the eye swollen and hot, do you have a fever, or does it hurt to move the eye?", "emergency",
                 "Go to an emergency department now. An infection around the eye needs fast treatment."),
                ("Has it lasted more than 2 weeks, or does it keep coming back?", "soon", "See an eye doctor or optician.")]},
    "yellow_deposit": {
        "name": "Yellow patch near the eyelid", "like": "xanthelasma, small fat deposits that can go with high cholesterol", "level": "soon",
        "advice": "Ask a doctor for a cholesterol (lipid) blood test. Choose oats, beans, nuts and fish more often, and less fried food.",
        "test": "Cholesterol (lipid) blood test",
        "ask": [("Has a parent, brother or sister had heart disease early, or high cholesterol?", "soon", "Tell the doctor. It makes the blood test more important.")]},
    "acne": {
        "name": "Spots that look like acne", "like": "acne", "level": "routine",
        "advice": "Wash gently twice a day, do not squeeze spots, and ask a pharmacist about treatment.", "test": "Skin advice for acne",
        "ask": [("Are there deep, painful lumps or scars, or does it upset you?", "soon", "See a doctor. Good treatments exist.")]},
    "redness": {
        "name": "Red or irritated skin", "like": "rosacea or eczema. Heat, sun and exercise can do it too", "level": "routine",
        "advice": "Use a plain moisturiser and sun protection, and avoid scented products.", "test": "Skin check for lasting redness",
        "ask": [("Is it spreading quickly, hot and painful, or do you have a fever?", "urgent", "See a doctor today."),
                ("Is the rash across both cheeks and nose, with joint pain or great tiredness?", "soon", "See a doctor and mention the joint pain or tiredness."),
                ("Are your eyes sore or gritty too?", "soon", "See a doctor. Rosacea can affect the eyes.")]},
    "dark_spots": {
        "name": "Uneven dark patches", "like": "melasma, sun spots or marks left by acne", "level": "routine",
        "advice": "Use SPF 30 or higher every day. This check cannot judge moles or skin cancer.", "test": "Skin check for dark patches",
        "ask": [("Is any spot new, growing, bleeding, or uneven in shape or colour?", "soon", "Show it to a doctor or skin specialist within 2 weeks.")]},
    "crusted_sores": {
        "name": "Sores or crusts", "like": "impetigo or another skin infection", "level": "soon",
        "advice": "See a pharmacist or doctor in the next day or two. Wash your hands, do not touch the sores, and use your own towel.",
        "test": "Skin check for possible infection",
        "ask": [("Do you have a fever, or is the redness spreading quickly?", "urgent", "See a doctor today.")]},
    "unsure_eye": {
        "name": "Something unusual around the eye", "like": "several of the eye problems it knows, but it is not sure which", "level": "routine",
        "advice": "Look closely in a mirror in daylight. If you see redness, swelling or a patch, show it to an optician or doctor.",
        "test": "Eye check",
        "ask": [("Is there eye pain, a change in your sight or strong dislike of light?", "urgent", "See an eye doctor today."),
                ("Is it red, swollen or sticky, or did it start in the last few days?", "soon", "See a pharmacist or doctor in the next day or two.")]},
    "unsure_skin": {
        "name": "Something unusual on the skin", "like": "several of the skin problems it knows, but it is not sure which", "level": "routine",
        "advice": "Look closely in a mirror in daylight. Make-up, shaving and shadows can cause this. If a patch stays, show it to a doctor.",
        "test": "Skin check",
        "ask": [("Is a rash spreading quickly, hot and painful, or do you have a fever?", "urgent", "See a doctor today."),
                ("Is there a sore or spot that is new, growing, bleeding or not healing?", "soon", "Show it to a doctor within 2 weeks.")]},
    "uneven_face": {
        "name": "The two sides of the face look uneven", "like": "a natural difference, a dental problem, or weakness of the face muscles", "level": "routine",
        "advice": "If your face has always been like this, there is nothing to do.", "test": "Doctor's check of the face muscles",
        "ask": [("Is this new, or do you also have a weak arm, trouble speaking or sudden confusion?", "emergency",
                 "Call your local emergency number now. These can be signs of a stroke."),
                ("Can you not close one eye fully?", "urgent", "See a doctor today.")]},
}
RANK = {"emergency": 0, "urgent": 1, "soon": 2, "routine": 3}


class Model:
    def __init__(self, info_path):
        self.info = json.loads(Path(info_path).read_text("utf-8"))
        self.task, self.classes = self.info["task"], self.info["classes"]
        # A sign without a limit had too few test photos, so it can never raise an alarm.
        self.info["limits"] = [v or 2.0 for v in self.info["limits"]]
        self.net = cv2.dnn.readNetFromONNX(str(Path(info_path).with_suffix(".onnx")))

    def run(self, bgr):
        """Returns (probabilities, evidence maps) for one square crop."""
        size = self.info["input"]
        x = cv2.dnn.blobFromImage(bgr, 1 / 255, (size, size), (0, 0, 0), swapRB=True)
        self.net.setInput((x - self.info["mean"]) / self.info["std"])
        scores, maps = self.net.forward(["scores", "maps"])
        z = scores[0] / self.info["temperature"]
        e = np.exp(z - z.max())
        return e / e.sum(), maps[0]


def load_models(folder=MODEL_DIR):
    models = {}
    for f in sorted(Path(folder).glob("*.json")):
        try:
            m = Model(f)
            if m.task in BOXES:
                models[m.task] = m
        except Exception:
            log.exception("model %s could not be loaded", f.name)
    return models


def face_unevenness(p):
    """Height difference of the mouth corners and brows, measured against the eye line. 0 = even."""
    r, l = (p[33] + p[133]) / 2, (p[263] + p[362]) / 2
    axis = l - r
    dist = float(np.linalg.norm(axis))
    up = np.array([-axis[1], axis[0]]) / dist
    mid = (r + l) / 2

    def height(i):
        return float((p[i] - mid) @ up)
    return (abs(height(61) - height(291)) + 0.5 * abs(height(105) - height(334))) / dist


def frame_problem(bgr, p, eyes_needed=True):
    """The one thing the person should change now, or None when the frame is good."""
    if p is None:
        return "Sit so your whole face is in view."
    h, w = bgr.shape[:2]
    if p[:, 0].min() < 0 or p[:, 1].min() < 0 or p[:, 0].max() > w or p[:, 1].max() > h:
        return "Move so your whole face is in view."
    if np.linalg.norm(p[234] - p[454]) < MIN_WIDTH["skin"]:
        return "Come closer to the camera."
    x1, y1, x2, y2 = (int(v) for v in (p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()))
    grey = cv2.cvtColor(bgr[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    if grey.mean() < 60:
        return "It is too dark. Face a window or lamp."
    if (grey > 250).mean() > 0.15:
        return "It is too bright. Move out of direct light."
    left, right = grey[:, :grey.shape[1] // 2].mean(), grey[:, grey.shape[1] // 2:].mean()
    if max(left, right) > 2.2 * min(left, right):
        return "Light is coming from one side. Turn towards it."
    if not facing_camera(p):
        return "Look straight at the camera."
    if eyes_needed and min(eye_openness(p, RIGHT_EYE), eye_openness(p, LEFT_EYE)) < 0.09:     # sore eyes often stay half closed
        return "Open your eyes and look at the camera."
    if cv2.Laplacian(cv2.resize(grey, (200, 200)), cv2.CV_32F).var() < 12:
        return "Hold still. The picture is blurry."
    return None


class Agent:
    """One screening session. step() takes each frame, result() gives the outcome."""

    def __init__(self, models, quick=False):
        self.models, self.quick = models, quick
        self.scores = defaultdict(list)      # (task, region) -> probabilities per good frame
        self.best = {}                       # (task, class) -> (score, crop, map)
        self.last = {}                       # (task, region) -> latest crop
        self.uneven = []
        self.message, self.frames, self.started = "Starting the camera.", 0, None
        self.boxes = []

    def _tasks_now(self):
        """Tongue comes last, because it needs a different pose."""
        first = [t for t in self.models if t != "tongue"]
        return first if any(not self._enough(t) for t in first) else [t for t in self.models if t == "tongue"]

    def _enough(self, task):
        return min((len(v) for (t, _), v in self.scores.items() if t == task), default=0) >= GOOD_FRAMES

    @property
    def progress(self):
        if not self.models:
            return 1.0
        done = [min(1.0, min((len(v) for (t, _), v in self.scores.items() if t == k), default=0) / GOOD_FRAMES) for k in self.models]
        return sum(done) / len(done)

    def finished(self, t):
        return self.progress >= 1 or (self.started is not None and t - self.started > TIME_LIMIT_S)

    def step(self, bgr, p, t):
        self.started = t if self.started is None else self.started
        self.frames += 1
        self.boxes = []
        tasks = self._tasks_now()
        tongue = tasks == ["tongue"]
        problem = frame_problem(bgr, p, eyes_needed=not tongue)
        if not problem and tongue and mouth_openness(p) < 0.4:
            problem = "Now open your mouth and put your tongue out."
        if problem:
            self.message = problem
            return False
        self.message = "Good. Stay like this and look at the camera."
        if not tongue and facing_camera(p, 0.6) and np.linalg.norm(p[13] - p[14]) < 0.1 * np.linalg.norm(p[78] - p[308]):
            self.uneven.append(face_unevenness(p))
        for task in tasks:
            model = self.models[task]
            for name, (cx, cy, half, width) in BOXES[task](p).items():
                if width < MIN_WIDTH[task]:
                    self.message = "Come closer to the camera."
                    continue
                img, seen = crop(bgr, cx, cy, half)
                if img is None or seen < 0.9:
                    continue
                prob, maps = model.run(img)
                self.scores[task, name].append(prob)
                self.last[task, name] = img
                c = int(prob[1:].argmax()) + 1
                alarm = prob[c] >= model.info["limits"][c]
                self.boxes.append((cx, cy, half, alarm or 1 - prob[0] >= model.info.get("unsure_limit", 2.0)))
                if alarm and prob[c] > self.best.get((task, name, c), (0,))[0]:
                    self.best[task, name, c] = (float(prob[c]), img, maps[c])
        return True

    def means(self):
        return {f"{t}/{r}": np.mean(v, 0) for (t, r), v in self.scores.items()}

    def result(self, need=GOOD_FRAMES // 2):
        """Findings that held up over the whole session, strongest first."""
        found, unsure = {}, {}
        for (task, region), probs in self.scores.items():
            if len(probs) < need:
                continue
            model, mean = self.models[task], np.mean(probs, 0)
            for c in range(1, len(mean)):
                limit = model.info["limits"][c]
                steady = np.mean([q[c] >= limit * 0.8 for q in probs])
                if mean[c] >= limit and steady >= 0.6:
                    f = found.setdefault(model.classes[c], {"key": model.classes[c], "where": [], "score": 0.0, "limit": limit})
                    f["where"].append(region)
                    if mean[c] > f["score"]:
                        f["score"] = round(float(mean[c]), 3)
                        if (task, region, c) in self.best and not self.quick:
                            f["picture"] = evidence_picture(*self.best[task, region, c][1:])
            # Clearly not like a healthy one, but no single sign stands out.
            unlike, limit = 1 - mean[0], model.info.get("unsure_limit", 2.0)
            if unlike >= limit and not any(region in f["where"] for f in found.values()):
                f = unsure.setdefault(f"unsure_{task}", {"key": f"unsure_{task}", "where": [], "score": 0.0, "limit": limit})
                f["where"].append(region)
                if unlike > f["score"]:
                    f["score"] = round(float(unlike), 3)
                    if (task, region) in self.last and not self.quick:
                        f["picture"] = evidence_picture(self.last[task, region], np.zeros((5, 5)))
        if len(self.uneven) >= need and float(np.median(self.uneven)) > UNEVEN_LIMIT:
            found["uneven_face"] = {"key": "uneven_face", "where": ["mouth and brows"], "limit": UNEVEN_LIMIT,
                                    "score": round(float(np.median(self.uneven)), 3)}
        for key, f in unsure.items():
            if not set(self.models[key[7:]].classes) & set(found):      # a named sign says more
                found[key] = f
        checked = sorted({t for (t, _), v in self.scores.items() if len(v) >= need})
        return {"findings": [describe(f, self.models) for f in sorted(found.values(), key=lambda f: -f["score"])],
                "checked": checked, "good_frames": max((len(v) for v in self.scores.values()), default=0)}


def describe(f, models):
    s = SIGNS.get(f["key"], {"name": f["key"].replace("_", " ").capitalize(), "like": "the photos it was trained on",
                             "level": "soon", "advice": "Show it to a doctor.", "test": f["key"].replace("_", " ").capitalize(), "ask": []})
    out = {**f, "name": s["name"], "like": s["like"], "questions": [q for q, _, _ in s["ask"]]}
    for m in models.values():
        if f["key"] in m.classes:
            r = m.info.get("report", {})
            out["tested"] = {"found": r.get("signs", {}).get(f["key"], {}).get("like_webcam", {}).get("raised_any_alarm"),
                             "false_alarm": r.get("everyday_faces", {}).get("by_sign", {}).get(f["key"])}
    return out


def conclude(key, yes):
    """Combines a finding with the answers. yes = positions of the questions answered yes."""
    s = SIGNS.get(key)
    if not s:
        return {"key": key, "level": "soon", "advice": ["Show it to a doctor."], "test": key.replace("_", " ").capitalize()}
    level, steps = s["level"], []
    for i, (_, lv, text) in enumerate(s["ask"]):
        if i in yes:
            steps.append((RANK[lv], text))
            level = min(level, lv, key=RANK.get)
    advice = [text for _, text in sorted(steps, key=lambda x: x[0])]
    return {"key": key, "name": s["name"], "level": level, "test": s["test"],
            "advice": advice[:1] if level == "emergency" else advice + [s["advice"]]}


def evidence_picture(img, heat):
    """The crop with the area that counted most outlined. Kept in memory for the results page only."""
    big = cv2.resize(img, (240, 240), interpolation=cv2.INTER_CUBIC)
    h = cv2.resize(np.maximum(heat, 0).astype(np.float32), (240, 240), interpolation=cv2.INTER_CUBIC)
    if h.max() > 0:
        mask = (h > 0.6 * h.max()).astype(np.uint8)
        edges, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(big, edges, -1, (255, 255, 255), 4)
        cv2.drawContours(big, edges, -1, (48, 114, 244), 2)
    ok, jpg = cv2.imencode(".jpg", big, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return "data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode() if ok else None


def draw(bgr, agent):
    view = bgr.copy()
    for cx, cy, half, alarm in agent.boxes:
        a, b = (int(cx - half), int(cy - half)), (int(cx + half), int(cy + half))
        cv2.rectangle(view, a, b, (48, 114, 244) if alarm else (224, 125, 37), 2)
    h, w = view.shape[:2]
    ok, jpg = cv2.imencode(".jpg", cv2.flip(cv2.resize(view, (640, int(h * 640 / w))), 1), [cv2.IMWRITE_JPEG_QUALITY, 72])
    return jpg.tobytes() if ok else None


# Automatic daily check --------------------------------------------------------------
def repeated_signs(days, limits, need_days=2, need_looks=3):
    """Signs above their alarm level on at least two of the last three days with enough looks.

    days: newest first, each a list of {"eye/left eye": [probabilities]} from the quiet background looks.
    limits: {task: (classes, limits)}
    """
    counts = defaultdict(int)
    for looks in [d for d in days if len(d) >= need_looks][:3]:
        today = set()
        for region in {k for look in looks for k in look}:
            classes, lim = limits.get(region.split("/")[0], ((), ()))
            rows = [look[region] for look in looks if region in look and len(look[region]) == len(classes)]
            if len(rows) >= need_looks:
                mean = np.mean(rows, 0)
                today |= {classes[c] for c in range(1, len(classes)) if mean[c] >= lim[c]}
        for key in today:
            counts[key] += 1
    return sorted(k for k, n in counts.items() if n >= need_days)


def model_summary(models):
    """What each model looks for, and how it did in testing, per 100 people."""
    out = []
    for task, m in models.items():
        report, names, accuracy = m.info.get("report", {}), [], []
        for key, limit in zip(m.classes[1:], m.info["limits"][1:]):
            if limit > 1:
                continue
            name = SIGNS.get(key, {"name": key.replace("_", " ")})["name"]
            names.append(name)
            t = report.get("signs", {}).get(key)
            if t:
                calm = report.get("everyday_faces", {}).get("by_sign", {}).get(key)
                accuracy.append({"name": name, "flagged": round(t["like_webcam"]["raised_any_alarm"] * 100),
                                 "named": round(t["like_webcam"]["found_as_this_sign"] * 100),
                                 "false_alarms": None if calm is None else round(calm * 100, 1), "photos": t["test_images"]})
        calm = report.get("everyday_faces", {})
        out.append({"task": task, "signs": names, "accuracy": accuracy, "faces": calm.get("faces"),
                    "false_alarm_any": None if not calm else round(calm["false_alarm_any"] * 100, 1)})
    return out
