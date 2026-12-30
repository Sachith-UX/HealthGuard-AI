"""Cuts the parts of the face that the screening models look at.

Training and the live app use this same file, so the models see the same framing in both.
"""
import cv2
import numpy as np

SIZE = 192
EYES = {"right eye": (33, 133), "left eye": (362, 263)}     # outer and inner corners, the person's own right/left
SKIN = {"forehead": 151, "right cheek": 50, "left cheek": 280}     # not the chin: lips and collars look like a rash


def crop(bgr, cx, cy, half, size=SIZE):
    """A square crop. Returns (image, visible share) with edges repeated where it leaves the frame."""
    h, w = bgr.shape[:2]
    x1, y1, x2, y2 = (int(round(v)) for v in (cx - half, cy - half, cx + half, cy + half))
    ix1, iy1, ix2, iy2 = max(x1, 0), max(y1, 0), min(x2, w), min(y2, h)
    if ix2 - ix1 < 8 or iy2 - iy1 < 8:
        return None, 0.0
    part = bgr[iy1:iy2, ix1:ix2]
    if (x1, y1, x2, y2) != (ix1, iy1, ix2, iy2):
        part = cv2.copyMakeBorder(part, iy1 - y1, y2 - iy2, ix1 - x1, x2 - ix2, cv2.BORDER_REPLICATE)
    seen = (ix2 - ix1) * (iy2 - iy1) / max(1, (x2 - x1) * (y2 - y1))
    interp = cv2.INTER_AREA if part.shape[0] > size else cv2.INTER_LINEAR
    return cv2.resize(part, (size, size), interpolation=interp), seen


def eye_boxes(p):
    """{name: (centre x, centre y, half side, eye width in pixels)}"""
    out = {}
    for name, (a, b) in EYES.items():
        width = float(np.linalg.norm(p[a] - p[b]))
        cx, cy = (p[a] + p[b]) / 2
        out[name] = (cx, cy, width * 1.05, width)
    return out


def skin_boxes(p):
    face = float(np.linalg.norm(p[234] - p[454]))
    return {name: (*p[i], face * 0.22, face) for name, i in SKIN.items()}


def mouth_box(p):
    width = float(np.linalg.norm(p[78] - p[308]))
    cx, cy = (p[13] + p[14]) / 2
    return {"tongue": (cx, cy, width * 0.75, width)}


BOXES = {"eye": eye_boxes, "skin": skin_boxes, "tongue": mouth_box}
