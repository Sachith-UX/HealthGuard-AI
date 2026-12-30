"""Makes the 3D face on the dashboard look like the person, from one good camera frame.

This is the only picture the app ever stores. It is made only when the person asks, stays in the local database,
and can be removed at any time.
"""
import base64

import cv2
import numpy as np

SIZE = 512


# The mesh has holes at the eyes and the mouth. These outlines close them, so the picture shows there too.
HOLES = ((33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7),
         (263, 466, 388, 387, 386, 385, 384, 398, 362, 382, 381, 380, 374, 373, 390, 249),
         (78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95))


def triangles(edges):
    """The face mesh as triangles, worked out from its edge list, with the holes closed."""
    near = {}
    for a, b in edges:
        if a != b:
            near.setdefault(a, set()).add(b)
            near.setdefault(b, set()).add(a)
    out = {tuple(sorted((a, b, c))) for a in near for b in near[a] for c in near[a] & near[b]}
    for loop in HOLES:                            # strips between the upper and the lower edge
        n = len(loop)
        for i in range(n // 2):
            a, b, c, d = loop[i], loop[i + 1], loop[-i - 1], loop[-i] if i else loop[0]
            out |= {tuple(sorted(t)) for t in ((a, b, c), (a, c, d)) if len(set(t)) == 3}
    return sorted(out)


def _colour(bgr, points):
    h, w = bgr.shape[:2]
    out = []
    for x, y in points:
        x, y = int(x), int(y)
        patch = bgr[max(0, y - 6):min(h, y + 6), max(0, x - 6):min(w, x + 6)]
        if patch.size:
            out.append(np.median(patch.reshape(-1, 3), 0))
    if not out:
        return None
    b, g, r = np.median(out, 0)
    return "#%02x%02x%02x" % (int(r), int(g), int(b))


def build(bgr, face3d):
    """face3d: 468 or more points in pixels, with depth on the same scale."""
    p = np.asarray(face3d, float)[:468]
    lo, hi = p[:, :2].min(0), p[:, :2].max(0)
    side = float((hi - lo).max() * 1.12)
    x0, y0 = (lo + hi) / 2 - side / 2
    grab = np.float32([[SIZE / side, 0, -x0 * SIZE / side], [0, SIZE / side, -y0 * SIZE / side]])
    ok, jpg = cv2.imencode(".jpg", cv2.warpAffine(bgr, grab, (SIZE, SIZE), borderMode=cv2.BORDER_REPLICATE), [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        return None
    face_h = np.linalg.norm(p[10] - p[152])
    up = (p[10] - p[152])[:2] / max(np.linalg.norm((p[10] - p[152])[:2]), 1e-6)
    from mediapipe.python.solutions.face_mesh_connections import FACEMESH_TESSELATION
    return {
        "points": [[round(float(v), 2) for v in q] for q in p],
        "uv": [[round(float((q[0] - x0) / side), 4), round(float((q[1] - y0) / side), 4)] for q in p],
        "triangles": [list(t) for t in triangles(FACEMESH_TESSELATION)],
        "picture": "data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode(),
        "skin": _colour(bgr, [p[i][:2] for i in (50, 280, 101, 330)]),
        "hair": _colour(bgr, [p[i][:2] + up * face_h * 0.2 for i in (10, 109, 338)]),
    }


def cover_faces(bgr, faces):
    """A copy with everything from the nose up hidden, for pictures that leave this computer."""
    out = bgr.copy()
    h, w = out.shape[:2]
    for p in faces:
        x1, x2 = p[:, 0].min(), p[:, 0].max()
        fw = x2 - x1
        a, b = int(max(0, x1 - fw * .25)), int(min(w, x2 + fw * .25))
        c, d = int(max(0, p[:, 1].min() - fw * .5)), int(min(h, max(p[2][1], p[4][1]) + 2))
        if b > a and d > c:
            out[c:d, a:b] = out[c:d, a:b].reshape(-1, 3).mean(0).astype(np.uint8)
    return out


def food_picture(bgr, faces):
    ok, jpg = cv2.imencode(".jpg", _fit(cover_faces(bgr, faces), 768), [cv2.IMWRITE_JPEG_QUALITY, 80])
    return jpg.tobytes() if ok else None


def _fit(img, width):
    h, w = img.shape[:2]
    return cv2.resize(img, (width, int(h * width / w)), interpolation=cv2.INTER_AREA) if w > width else img
