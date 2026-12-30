"""Camera and AI models. Frames live in memory only for the moment they are analysed."""
import logging
import sys
import threading
import time

import cv2
import numpy as np

from . import avatar, screening
from .config import MODEL_PATH
from .signals import CUPS, FOODS, LEFT_EYE, RIGHT_EYE, UTENSILS, Tracker, facing_camera, focal_px

log = logging.getLogger("healthguard.vision")

COCO = """person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,
parking meter,bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,tie,
suitcase,frisbee,skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,tennis racket,
bottle,wine glass,cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,cake,
chair,couch,potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,cell phone,microwave,oven,toaster,
sink,refrigerator,book,clock,vase,scissors,teddy bear,hair drier,toothbrush""".replace("\n", "").split(",")


class ObjectDetector:
    """YOLOX-Tiny (Apache 2.0), run by OpenCV on the CPU."""
    SIZE = 416

    def __init__(self, path=MODEL_PATH):
        self.net = cv2.dnn.readNetFromONNX(str(path))
        grids, strides = [], []
        for s in (8, 16, 32):
            n = self.SIZE // s
            yy, xx = np.mgrid[:n, :n]
            grids.append(np.stack([xx, yy], -1).reshape(-1, 2))
            strides.append(np.full((n * n, 1), s))
        self.grid, self.stride = np.concatenate(grids), np.concatenate(strides)

    def detect(self, bgr, min_score=0.35):
        h, w = bgr.shape[:2]
        k = min(self.SIZE / h, self.SIZE / w)
        small = cv2.resize(bgr, (int(w * k), int(h * k)))
        canvas = np.full((self.SIZE, self.SIZE, 3), 114, np.uint8)
        canvas[:small.shape[0], :small.shape[1]] = small
        self.net.setInput(cv2.dnn.blobFromImage(canvas))
        out = self.net.forward()[0]
        scores = out[:, 4:5] * out[:, 5:]
        cls, best = scores.argmax(1), scores.max(1)
        keep = best >= min_score
        if not keep.any():
            return []
        centre = (out[keep, :2] + self.grid[keep]) * self.stride[keep]
        size = np.exp(out[keep, 2:4]) * self.stride[keep]
        boxes = np.concatenate([centre - size / 2, size], 1) / k
        cls, best = cls[keep], best[keep]
        found = []
        for c in np.unique(cls):
            m = np.where(cls == c)[0]
            for i in np.array(cv2.dnn.NMSBoxes(boxes[m].tolist(), best[m].tolist(), min_score, 0.45)).flatten():
                x, y, bw, bh = boxes[m[i]]
                found.append((COCO[c], float(best[m[i]]), (float(x), float(y), float(x + bw), float(y + bh))))
        return found


class Models:
    def __init__(self):
        import mediapipe as mp   # slow to import, so only when the camera is first needed
        self.mesh = mp.solutions.face_mesh.FaceMesh(max_num_faces=4, refine_landmarks=True,
                                                    min_detection_confidence=0.5, min_tracking_confidence=0.5)
        self.body = mp.solutions.pose.Pose(model_complexity=1, min_detection_confidence=0.5)
        self.objects = ObjectDetector()
        self.faces, self.face3d = [], None       # everyone in the last frame, and the nearest face with depth

    def face(self, rgb):
        """The nearest (largest) face only. Other people in view are ignored."""
        h, w = rgb.shape[:2]
        res = self.mesh.process(rgb)
        self.faces, self.face3d = [], None
        if not res.multi_face_landmarks:
            return None
        full = [np.array([(q.x * w, q.y * h, q.z * w) for q in f.landmark]) for f in res.multi_face_landmarks]
        self.faces = [f[:, :2] for f in full]
        i = max(range(len(full)), key=lambda k: np.ptp(full[k][:, 0]) * np.ptp(full[k][:, 1]))
        self.face3d = full[i]
        return self.faces[i]

    def pose(self, rgb):
        h, w = rgb.shape[:2]
        res = self.body.process(rgb)
        if not res.pose_landmarks:
            return None
        lm = res.pose_landmarks.landmark
        parts = {"nose": lm[0], "left_shoulder": lm[11], "right_shoulder": lm[12]}
        if min(p.visibility for p in parts.values()) < 0.5:
            return None
        out = {k: (p.x * w, p.y * h) for k, p in parts.items()}
        out["hands"] = [(lm[i].x * w, lm[i].y * h) for i in (19, 20) if lm[i].visibility > 0.5]
        out["arms"] = [tuple((lm[i].x * w, lm[i].y * h) for i in arm) for arm in ((11, 13, 15), (12, 14, 16))
                       if min(lm[i].visibility for i in arm) > 0.5]
        return out


def appearance(bgr, p):
    """Eye-white redness and yellowness and cheek redness (LAB colour). Only ever compared with this person's own earlier scans."""
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    h, w = bgr.shape[:2]
    whites, yellows = [], []
    for eye, iris in ((RIGHT_EYE, (469, 471, 468)), (LEFT_EYE, (474, 476, 473))):
        mask = np.zeros((h, w), np.uint8)
        cv2.fillConvexPoly(mask, cv2.convexHull(p[list(eye)].astype(np.int32)), 255)
        radius = int(np.linalg.norm(p[iris[0]] - p[iris[1]]) / 2 * 1.2) + 1
        cv2.circle(mask, tuple(int(v) for v in p[iris[2]]), radius, 0, -1)
        px = lab[mask > 0]
        if len(px) >= 12:
            bright = px[px[:, 0] >= np.percentile(px[:, 0], 50)]   # drop lashes and lid shadow
            whites.append(float(bright[:, 1].mean() - 128))
            yellows.append(float(bright[:, 2].mean() - 128))
    r = max(3, int(np.linalg.norm(p[234] - p[454]) * 0.05))
    cheeks = []
    for i in (50, 280):
        x, y = p[i].astype(int)
        patch = lab[max(0, y - r):y + r, max(0, x - r):x + r]
        if patch.size:
            cheeks.append(patch.reshape(-1, 3).mean(0))
    if not whites or not cheeks:
        return None
    cheek = np.mean(cheeks, 0)
    return {"eye_redness": float(np.mean(whites)), "skin_redness": float(cheek[1] - 128),
            "eye_yellow": float(np.mean(yellows)),
            "brightness": float(cheek[0])}


BLUE, ORANGE, GREEN, WHITE = (241, 171, 106), (48, 114, 244), (150, 200, 40), (240, 240, 240)


def draw_live(bgr, points, pose, tracker):
    """The picture for the dashboard: what the computer sees, mirrored like a mirror."""
    h, w = bgr.shape[:2]
    k = 720 / w
    view = cv2.flip(cv2.resize(bgr, (720, int(h * k)), interpolation=cv2.INTER_AREA), 1)

    def at(p):
        return 719 - int(p[0] * k), int(p[1] * k)
    if pose:
        for arm in pose["arms"]:
            cv2.polylines(view, [np.array([at(p) for p in arm], np.int32)], False, BLUE, 2, cv2.LINE_AA)
        cv2.line(view, at(pose["left_shoulder"]), at(pose["right_shoulder"]), BLUE, 2, cv2.LINE_AA)
        for p in (pose["left_shoulder"], pose["right_shoulder"], *pose["hands"]):
            cv2.circle(view, at(p), 5, WHITE, -1, cv2.LINE_AA)
    if points is not None:
        for i in range(0, 468, 3):
            cv2.circle(view, at(points[i]), 1, BLUE, -1)
        for eye in (LEFT_EYE, RIGHT_EYE):
            cv2.polylines(view, [np.array([at(points[i]) for i in eye], np.int32)], True, GREEN, 1, cv2.LINE_AA)
        cv2.polylines(view, [np.array([at(points[i]) for i in (78, 13, 308, 14)], np.int32)], True, GREEN, 1, cv2.LINE_AA)
    for name, score, (x1, y1, x2, y2) in tracker.last_objects:
        if name in CUPS or name in FOODS or name in UTENSILS or name == "cell phone":
            a, b = at((x2, y1)), at((x1, y2))
            cv2.rectangle(view, a, b, ORANGE, 2)
            cv2.putText(view, name, (a[0] + 4, max(16, a[1] - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, ORANGE, 2, cv2.LINE_AA)
    ok, jpg = cv2.imencode(".jpg", view, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return jpg.tobytes() if ok else None


class Vision:
    def __init__(self, source=None):
        self.source = source          # a video file path, for tests
        self.models = None
        self.tracker = Tracker()
        self.preview = None           # latest JPEG, only filled during a scan the person started
        self.state = "idle"
        self.viewer_at = -1e9         # when the dashboard last asked for the picture
        self.cap, self.cap_index = None, None
        self.snapshot = None          # the last frame with a face, for naming food
        self.now = {}                 # readings of this moment, for the dashboard

    @property
    def watched(self):
        return time.monotonic() - self.viewer_at < 6

    def close(self):
        """Lets go of the camera and forgets the last frame."""
        if self.cap is not None:
            self.cap.release()
        self.cap = self.preview = self.snapshot = None
        self.now = {}

    def food_picture(self):
        """A picture that may leave this computer: upper faces covered. None without a face from the last 3 seconds."""
        s = self.snapshot
        if not s or time.monotonic() - s[0] > 3:
            return None
        return avatar.food_picture(s[1], s[2])

    def _open(self, index):
        if self.cap is not None and self.cap_index == index:
            cap, self.cap = self.cap, None
            return cap
        self.close()
        self.cap_index = index
        if self.source:
            cap = cv2.VideoCapture(str(self.source))
        elif sys.platform == "win32":
            cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        else:
            cap = cv2.VideoCapture(index)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            return cap
        cap.release()
        return None

    def sample(self, seconds, settings, should_stop=lambda: False, scan=False, agent=None,
               emit=None, keep_open=False):
        """Watch for a few seconds, then let go of the camera. None if the camera is unavailable.

        agent: an optional quiet screening agent that gets about one frame a second.
        emit(kind, note): gets events at once, instead of with the result. keep_open: do not close the camera after.
        """
        if self.models is None:
            self.models = Models()
        cap = self._open(settings["camera_index"])
        if cap is None:
            self.state = "unavailable"
            return None
        self.state = "watching"
        tr, cal = self.tracker, settings.get("calibration") or {}
        tr.begin()
        looks, seen = [], []
        busy = threading.Event()
        body, last_view = None, -1e9
        last_pose = last_obj = last_look = -1e9

        def detect(frame, t):
            try:
                seen.append((t, self.models.objects.detect(frame)))
            except Exception:
                log.exception("object detection failed")
            finally:
                busy.clear()

        try:
            start = time.monotonic()
            misses = 0
            while (t := time.monotonic()) - start < seconds and not should_stop():
                ok, frame = cap.read()
                if not ok:
                    misses += 1
                    if misses > 30 or self.source:
                        break
                    time.sleep(0.05)
                    continue
                misses = 0
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                points = self.models.face(rgb)
                focal = focal_px(frame.shape[1], settings["camera_fov_deg"]) * cal.get("scale", 1)
                tr.face(t, points, focal)
                while seen:                       # object results come back from the helper thread
                    tr.objects(*seen.pop(0))
                if points is not None:
                    self.snapshot = (t, frame, self.models.faces)
                if t - last_pose > 0.3:
                    last_pose = t
                    body = self.models.pose(rgb)
                    tr.pose(body, cal)
                    tr.hands(t, body["hands"] if body else [])
                if emit:
                    while tr.events:
                        emit(*tr.events.pop(0))
                if not scan and self.watched and t - last_view > 0.1:
                    last_view = t
                    self.preview = draw_live(frame, points, body, tr)
                    self.now = tr.moment()
                if t - last_obj > 0.4 and not busy.is_set():
                    last_obj = t
                    busy.set()
                    threading.Thread(target=detect, args=(frame.copy(), t), daemon=True).start()
                if agent and t - last_look > 1:
                    last_look = t
                    agent.step(frame, points, t)
                if scan:
                    self._scan_frame(frame, points, looks)
                time.sleep(max(0, 0.04 - (time.monotonic() - t)))   # about 25 frames a second at most
            if misses > 30:
                self.state = "unavailable"
                return None
            deadline = time.monotonic() + 3
            while busy.is_set() and time.monotonic() < deadline:
                time.sleep(0.02)
            while seen:
                tr.objects(*seen.pop(0))
            if emit:
                while tr.events:
                    emit(*tr.events.pop(0))
        finally:
            if keep_open and self.state == "watching" and not should_stop():
                self.cap = cap
            else:
                cap.release()
                self.preview = self.snapshot = None
                self.now = {}
            if self.state == "watching":
                self.state = "idle"
        out = tr.result()
        if scan:
            out["looks"] = ({k: round(float(np.median([x[k] for x in looks])), 2) for k in looks[0]}
                            if len(looks) >= 5 else None)
        return out

    def live(self, settings, agent, should_stop=lambda: False):
        """Runs a screening session until the agent has seen enough. Returns colour readings, or None without a camera."""
        if self.models is None:
            self.models = Models()
        cap = self._open(settings["camera_index"])
        if cap is None:
            self.state = "unavailable"
            return None
        looks, misses = [], 0
        try:
            while not should_stop() and not agent.finished(time.monotonic()):
                ok, frame = cap.read()
                if not ok:
                    misses += 1
                    if misses > 30:
                        break
                    time.sleep(0.05)
                    continue
                points = self.models.face(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                if agent.step(frame, points, time.monotonic()):
                    look = appearance(frame, points)
                    if look:
                        looks.append(look)
                self.preview = screening.draw(frame, agent)
        finally:
            cap.release()
            self.preview = None
        if misses > 30 and not agent.frames:
            return None
        return {"looks": {k: round(float(np.median([x[k] for x in looks])), 2) for k in looks[0]} if len(looks) >= 5 else None}

    def portrait(self, settings, should_stop=lambda: False, seconds=25):
        """The sharpest of a few good frames, as an avatar. A text explains what went wrong, None means no camera."""
        if self.models is None:
            self.models = Models()
        cap = self._open(settings["camera_index"])
        if cap is None:
            self.state = "unavailable"
            return None
        best, good, problem, start = None, 0, "Your face was not in view.", time.monotonic()
        try:
            while good < 12 and time.monotonic() - start < seconds and not should_stop():
                ok, frame = cap.read()
                if not ok:
                    if self.source:
                        break
                    time.sleep(0.05)
                    continue
                points = self.models.face(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                trouble = screening.frame_problem(frame, points)
                if not trouble and not facing_camera(points, 0.7):
                    trouble = "Look straight at the camera."
                self.preview = draw_live(frame, None, None, Tracker())
                if trouble:
                    problem = trouble
                    continue
                good += 1
                x1, y1 = points.min(0).astype(int)
                x2, y2 = points.max(0).astype(int)
                sharp = cv2.Laplacian(cv2.cvtColor(frame[max(0, y1):y2, max(0, x1):x2], cv2.COLOR_BGR2GRAY), cv2.CV_32F).var()
                if best is None or sharp > best[0]:
                    best = (sharp, frame, self.models.face3d)
        finally:
            cap.release()
            self.preview = None
        return avatar.build(best[1], best[2]) if best else problem

    def _scan_frame(self, frame, points, looks):
        view = frame.copy()
        if points is not None:
            look = appearance(frame, points)
            if look:
                looks.append(look)
            for i in RIGHT_EYE + LEFT_EYE + (13, 14, 78, 308, 50, 280):
                cv2.circle(view, tuple(int(v) for v in points[i]), 2, (228, 168, 0), -1)
        ok, jpg = cv2.imencode(".jpg", cv2.flip(view, 1), [cv2.IMWRITE_JPEG_QUALITY, 75])
        self.preview = jpg.tobytes() if ok else None
