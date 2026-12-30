"""Turns face, body and object positions into wellness signals.

Pure maths with no camera or model code, so every rule here is unit tested.
"""
import math
from collections import deque

import numpy as np

RIGHT_EYE = (33, 160, 158, 133, 153, 144)
LEFT_EYE = (362, 385, 387, 263, 373, 380)
RIGHT_IRIS, LEFT_IRIS = (469, 471), (474, 476)
IRIS_MM = 11.7   # the human iris is close to this width in nearly all adults

BLINK_MAX_S = 0.5
YAWN_S = 2.0
DRINK_S = 0.8
DRINK_COOLDOWN_S = 45
FOOD_COOLDOWN_S = 1800
BITES, BITE_SPAN_S = 3, 90        # hand to mouth this often, within this time, looks like eating
EAT_COOLDOWN_S, MAYBE_COOLDOWN_S = 2400, 240

CUPS = {"bottle", "cup", "wine glass"}
FRESH_FOOD = {"banana", "apple", "orange", "broccoli", "carrot"}
TREAT_FOOD = {"hot dog", "pizza", "donut", "cake"}
UTENSILS = {"fork", "knife", "spoon", "bowl"}
FOODS = FRESH_FOOD | TREAT_FOOD | {"sandwich", "bowl"}


def _dist(a, b):
    return float(math.hypot(a[0] - b[0], a[1] - b[1]))


def eye_openness(p, idx):
    a, b, c, d, e, f = (p[i] for i in idx)
    width = _dist(a, d)
    return (_dist(b, f) + _dist(c, e)) / (2 * width) if width else 0.0


def mouth_openness(p):
    width = _dist(p[78], p[308])
    return _dist(p[13], p[14]) / width if width else 0.0


def focal_px(frame_width, fov_deg):
    return frame_width / (2 * math.tan(math.radians(fov_deg) / 2))


def distance_cm(p, focal):
    px = (_dist(p[RIGHT_IRIS[0]], p[RIGHT_IRIS[1]]) + _dist(p[LEFT_IRIS[0]], p[LEFT_IRIS[1]])) / 2
    return focal * IRIS_MM / px / 10 if px > 1 else None


def facing_camera(p, strict=0.35):
    """False when the head is turned far enough that eye measurements are unreliable."""
    left, right = abs(p[1][0] - p[234][0]), abs(p[454][0] - p[1][0])
    return min(left, right) / max(left, right, 1e-6) > strict


def head_tilt_deg(p):
    return abs(math.degrees(math.atan2(p[263][1] - p[33][1], p[263][0] - p[33][0])))


def posture_reading(pose):
    """neck = nose height above the shoulders, relative to shoulder width. It shrinks in a slouch."""
    nose, ls, rs = pose["nose"], pose["left_shoulder"], pose["right_shoulder"]
    width = _dist(ls, rs)
    if width < 20:
        return None
    lean = math.degrees(math.atan2(ls[1] - rs[1], abs(ls[0] - rs[0]) + 1e-6))
    return {"neck": ((ls[1] + rs[1]) / 2 - nose[1]) / width, "shoulder_tilt": lean}


def posture_is_bad(reading, head_tilt, calibration):
    if head_tilt is not None and head_tilt > 15:
        return True
    # Camera angle and clothing shift these numbers, so they only count against a saved good posture.
    if reading is None or not calibration or not calibration.get("neck"):
        return False
    return (abs(reading["shoulder_tilt"] - calibration.get("shoulder_tilt", 0)) > 12
            or reading["neck"] < 0.82 * calibration["neck"])


def box_near_mouth(box, p):
    """Is a cup or bottle touching the area around the mouth?"""
    face_w = _dist(p[234], p[454])
    mx, my = (p[13][0] + p[14][0]) / 2, (p[13][1] + p[14][1]) / 2
    r = face_w * 0.28
    x1, y1, x2, y2 = box
    big = (x2 - x1) > 3 * face_w      # something huge in the foreground is not at the mouth
    return not big and x1 < mx + r and x2 > mx - r and y1 < my + r and y2 > my - r


def hand_at_mouth(hands, p):
    """Is a fingertip close to the mouth? A chin resting on a hand stays there, so only repeats count as bites."""
    face_w = _dist(p[234], p[454])
    mouth = ((p[13][0] + p[14][0]) / 2, (p[13][1] + p[14][1]) / 2)
    return any(_dist(h, mouth) < face_w * 0.45 for h in hands)


class Tracker:
    """Collects signals over one sample. Personal references are kept between samples."""

    def __init__(self):
        self.open_ref = deque(maxlen=600)
        self.last_drink = -1e9
        self.last_food = {}
        self.bites = deque(maxlen=20)
        self.hand_up = False
        self.food_near = (-1e9, "")      # when food or cutlery was last seen, and what
        self.last_meal = self.last_maybe = -1e9
        self.last_objects = []
        self.ear = None
        self.begin()

    def begin(self):
        self.t0 = self.t = None
        self.face_s = self.long_closed_s = 0.0
        self.blinks = self.yawns = 0
        self.closed_since = self.mouth_since = self.cup_since = None
        self.yawn_counted = False
        self.distances, self.posture_flags, self.phone_flags = [], [], []
        self.necks, self.leans, self.events = [], [], []
        self.points = None
        self.tilt = None

    def face(self, t, p, focal):
        dt = 0.0 if self.t is None else min(max(t - self.t, 0), 0.5)
        if self.t0 is None:
            self.t0 = t
        self.t = t
        self.points = p
        if p is None:
            self.closed_since = self.mouth_since = None
            self.tilt = None
            return
        self.tilt = head_tilt_deg(p)
        if not facing_camera(p):
            self.closed_since = None
            return
        self.face_s += dt
        d = distance_cm(p, focal)
        if d:
            self.distances.append(d)
        self._eyes(t, dt, (eye_openness(p, RIGHT_EYE) + eye_openness(p, LEFT_EYE)) / 2)
        self._mouth(t, mouth_openness(p))

    def _eyes(self, t, dt, ear):
        self.open_ref.append(ear)
        self.ear = ear
        if len(self.open_ref) < 15:
            return
        # "Open" is this person's own usual openness, so eye shape does not matter.
        closed = ear < 0.7 * float(np.percentile(self.open_ref, 80))
        if closed:
            if self.closed_since is None:
                self.closed_since = t
            elif t - self.closed_since > BLINK_MAX_S:
                self.long_closed_s += dt
        elif self.closed_since is not None:
            if t - self.closed_since <= BLINK_MAX_S:
                self.blinks += 1
            self.closed_since = None

    def _mouth(self, t, openness):
        if openness > 0.6:
            if self.mouth_since is None:
                self.mouth_since, self.yawn_counted = t, False
            if t - self.mouth_since >= YAWN_S and not self.yawn_counted:
                self.yawns += 1
                self.yawn_counted = True
        else:
            self.mouth_since = None

    def hands(self, t, hands):
        """Counts moves of a hand to the mouth, and decides whether this looks like eating."""
        if self.points is None:
            return
        up = bool(hands) and hand_at_mouth(hands, self.points)
        if up and not self.hand_up:
            self.bites.append(t)
        self.hand_up = up
        if sum(t - b <= BITE_SPAN_S for b in self.bites) < BITES or t - self.last_meal < EAT_COOLDOWN_S:
            return
        if t - self.food_near[0] <= 60:
            self.last_meal = t
            self.events.append(("eating", self.food_near[1]))
        elif t - self.last_maybe > MAYBE_COOLDOWN_S:
            self.last_maybe = t
            self.events.append(("maybe_eating", ""))

    @property
    def eating(self):
        return self.t is not None and self.t - self.last_meal < 120

    def pose(self, pose, calibration):
        reading = posture_reading(pose) if pose else None
        if reading:
            self.necks.append(reading["neck"])
            self.leans.append(reading["shoulder_tilt"])
        if reading or self.tilt is not None:
            self.posture_flags.append(posture_is_bad(reading, self.tilt, calibration))

    def objects(self, t, found):
        """found = [(label, score, (x1, y1, x2, y2)), ...]"""
        self.last_objects = found
        for n, s, _ in found:
            if (n in FOODS or n in UTENSILS) and s >= 0.4:
                self.food_near = (t, n if n not in UTENSILS else self.food_near[1] if t - self.food_near[0] < 60 else "")
        self.phone_flags.append(any(n == "cell phone" and s >= 0.45 for n, s, _ in found))
        cup = self.points is not None and any(
            n in CUPS and s >= 0.4 and box_near_mouth(b, self.points) for n, s, b in found)
        if cup:
            if self.cup_since is None:
                self.cup_since = t
            if t - self.cup_since >= DRINK_S and t - self.last_drink > DRINK_COOLDOWN_S:
                self.last_drink = t
                self.events.append(("drink", ""))
        else:
            self.cup_since = None
        for n, s, _ in found:
            if n in FOODS and n != "bowl" and s >= 0.55 and t - self.last_food.get(n, -1e9) > FOOD_COOLDOWN_S:
                self.last_food[n] = t
                self.events.append(("food_seen", n))

    def moment(self):
        """Readings of the last seconds, for the live picture."""
        return {"face": self.points is not None, "distance_cm": round(float(np.median(self.distances[-20:]))) if self.distances else None,
                "blinks": self.blinks, "face_s": round(self.face_s, 1), "eyes_closed": self.closed_since is not None,
                "posture_bad": bool(np.mean(self.posture_flags[-5:]) > 0.5) if self.posture_flags else None,
                "phone": bool(self.phone_flags and self.phone_flags[-1]), "drinking": self.cup_since is not None, "eating": self.eating}

    def result(self):
        return {
            "watched_s": round((self.t - self.t0) if self.t is not None else 0, 1),
            "face_s": round(self.face_s, 1),
            "blinks": self.blinks, "yawns": self.yawns, "long_closed_s": round(self.long_closed_s, 2),
            "distance_cm": round(float(np.median(self.distances)), 1) if self.distances else None,
            "posture_bad": round(float(np.mean(self.posture_flags)), 2) if self.posture_flags else None,
            "phone_frac": round(float(np.mean(self.phone_flags)), 2) if self.phone_flags else 0.0,
            "neck": round(float(np.median(self.necks)), 3) if self.necks else None,
            "shoulder_tilt": round(float(np.median(self.leans)), 1) if self.leans else None,
            "events": list(self.events),
        }
