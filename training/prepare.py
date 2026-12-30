"""Step 1. Clean the raw photos and split them so no photo, or copy of a photo, is in two splits.

    python training/prepare.py eye  --data path/to/Eye-Disease-Detection/datasets/raw --work work
    python training/prepare.py skin --data path/to/Skin-Disease-Detection --work work

Public medical photo sets are full of flipped, rotated and recoloured copies. If copies of one photo sit in
both the training and the test set, the test score is a lie. So copies are found by name, and by matching fine
details between photos that look alike. Copies are joined into groups, and every group goes to one split only.
"""
import argparse
import json
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from healthguard.regions import BOXES, crop  # noqa: E402

TASKS = {
    "eye": {
        "classes": ["healthy", "red_eye", "cloudy_pupil", "growth", "lid_swelling", "yellow_deposit"],
        "folders": {"Healthy": "healthy", "Allergic Conjunctivitis": "red_eye", "Bacterial Conjunctivitis": "red_eye",
                    "Viral Conjunctivitis": "red_eye", "Uveitis": "red_eye", "Cataract": "cloudy_pupil",
                    "Pterygium": "growth", "Pinguecula": "growth", "Stye": "lid_swelling", "Blepharitis": "lid_swelling",
                    "Xanthelasma": "yellow_deposit"},
        # Left out: "Glaucoma" (it cannot be seen from outside, and the photos are mostly cataracts).
    },
    "skin": {
        "classes": ["clear", "acne", "redness", "dark_spots", "crusted_sores"],
        "folders": {"normal": "clear", "acne": "acne", "Rosacea": "redness", "Eczema": "redness",
                    "dark_spots or Hyperpigmentation": "dark_spots", "Impetigo": "crusted_sores"},
    },
}


def load(path, longest=420):
    im = cv2.imread(str(path))
    if im is None or min(im.shape[:2]) < 60:
        return None
    # Cut the black corners that rotated copies carry, so "black corner" cannot become a clue.
    k = longest / max(im.shape[:2])
    im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else im
    lit = im.max(2) > 12
    rows, cols = np.where(lit.mean(1) > 0.5)[0], np.where(lit.mean(0) > 0.5)[0]
    if len(rows) < 50 or len(cols) < 50:
        return None
    return im[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


def turned(im, angle):
    h, w = im.shape[:2]
    return cv2.warpAffine(im, cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.25), (w, h))


def features(images, model):
    """One vector per photo that changes little when the photo is mirrored or turned a few degrees."""
    out = []
    for i in range(0, len(images), 48):
        batch, total = images[i:i + 48], 0
        for angle in (-12, 0, 12):
            x = np.stack([cv2.resize(turned(im, angle), (128, 128)) for im in batch])[..., ::-1].copy()
            t = (torch.from_numpy(x).permute(0, 3, 1, 2).float() / 255 - 0.45) / 0.225
            with torch.no_grad():
                total = total + torch.nn.functional.normalize(model(t) + model(t.flip(3)), dim=1)
        out.append(torch.nn.functional.normalize(total, dim=1))
    return torch.cat(out)


SIFT = cv2.SIFT_create(nfeatures=220)
MATCH = cv2.BFMatcher(cv2.NORM_L2)


def details(im):
    k = 256 / max(im.shape[:2])
    g = cv2.cvtColor(cv2.resize(im, None, fx=k, fy=k), cv2.COLOR_BGR2GRAY)
    out = []
    for view in (g, cv2.flip(g, 1)):
        kp, d = SIFT.detectAndCompute(view, None)
        out.append((np.float32([q.pt for q in kp]), None if d is None else d.astype(np.uint8)))
    return out


def same_photo(a, b, needed=18):
    """True when enough fine details of b sit where a turned, shifted or mirrored copy of a would put them."""
    pts, desc = a[0]
    if desc is None or len(desc) < 8:
        return False
    for other_pts, other in b:
        if other is None or len(other) < 8:
            continue
        pairs = [m[0] for m in MATCH.knnMatch(desc.astype(np.float32), other.astype(np.float32), k=2)
                 if len(m) == 2 and m[0].distance < 0.78 * m[1].distance]
        if len(pairs) < needed:
            continue
        _, inside = cv2.estimateAffinePartial2D(pts[[m.queryIdx for m in pairs]], other_pts[[m.trainIdx for m in pairs]],
                                                method=cv2.RANSAC, ransacReprojThreshold=4)
        if inside is not None and inside.sum() >= needed:
            return True
    return False


def base_name(name):
    """Roboflow keeps the original name in front of '.rf.', so copies inside one folder can be joined by name.

    The folder is part of the name: '1.jpg' in two folders is usually two different photos.
    """
    return re.sub(r"\.rf\.[0-9a-f]+\.\w+$", "", name) if ".rf." in name else name


def group_copies(images, names, feats, neighbours=20):
    parent = list(range(len(images)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    first = {}
    for i, n in enumerate(names):
        parent[find(i)] = find(first.setdefault(base_name(n), i))
    detail = [details(im) for im in images]
    checked = 0
    for s in range(0, len(feats), 512):
        sims, idx = (feats[s:s + 512] @ feats.T).topk(min(neighbours + 1, len(feats)))
        for r in range(len(idx)):
            for sim, j in zip(sims[r].tolist(), idx[r].tolist()):
                i = s + r
                if sim < 0.6 or i == j or find(i) == find(j):
                    continue
                checked += 1
                if sim > 0.96 or same_photo(detail[i], detail[j]):
                    parent[find(i)] = find(j)
    print("  compared", checked, "pairs in detail")
    return [find(i) for i in range(len(images))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task", choices=TASKS)
    ap.add_argument("--data", type=Path)
    ap.add_argument("--work", type=Path, default=Path("work"))
    ap.add_argument("--weights", help="optional local ImageNet weights for efficientnet_lite0")
    ap.add_argument("--recut", action="store_true", help="only repeat the face cutting on photos already prepared")
    a = ap.parse_args()
    if a.recut:
        return cut_faces(a.work / a.task, a.task)
    if not a.data:
        ap.error("--data is needed")
    import timm
    task = TASKS[a.task]
    net = timm.create_model("efficientnet_lite0", pretrained=not a.weights, num_classes=0)
    if a.weights:
        net.load_state_dict(torch.load(a.weights, weights_only=True), strict=False)
    net.eval()

    shutil.rmtree(a.work / a.task, ignore_errors=True)
    images, items, dropped = [], [], Counter()
    for folder, label in task["folders"].items():
        for f in sorted((a.data / folder).iterdir()):
            im = load(f)
            if im is None:
                dropped["unreadable or too small"] += 1
            elif cv2.cvtColor(im, cv2.COLOR_BGR2HSV)[..., 1].mean() < 18:
                dropped["black and white"] += 1             # colour is the sign we look for
            else:
                images.append(im)
                items.append({"file": f"{folder}/{f.name}", "label": label})
    print(len(items), "photos", dict(dropped))
    groups = group_copies(images, [i["file"] for i in items], features(images, net))
    members = defaultdict(list)
    for i, g in enumerate(groups):
        members[g].append(i)
    keep = {}
    for g, idx in members.items():
        labels = Counter(items[i]["label"] for i in idx)
        top, n = labels.most_common(1)[0]
        if n / len(idx) < 0.8:                               # copies of one photo with different labels
            dropped["conflicting labels"] += len(idx)
        else:
            keep[g] = (top, [i for i in idx if items[i]["label"] == top])
    print(len(keep), "different photos,", "largest group", max(len(v[1]) for v in keep.values()), dict(dropped))

    rnd, by_label = random.Random(42), defaultdict(list)
    for g, (label, _) in sorted(keep.items()):
        by_label[label].append(g)
    split = {}
    for label, gs in by_label.items():
        rnd.shuffle(gs)
        n = len(gs)
        for k, g in enumerate(gs):
            split[g] = "test" if k < n * .18 else "val" if k < n * .33 else "train"

    out = a.work / a.task
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for g, (label, idx) in keep.items():
        for i in idx if split[g] == "train" else idx[:1]:    # one copy only in val and test
            cv2.imwrite(str(out / f"{i}_0.jpg"), images[i], [cv2.IMWRITE_JPEG_QUALITY, 93])
            rows.append({"image": f"{i}_0.jpg", "label": label, "group": g, "split": split[g], "view": "whole",
                         "source": items[i]["file"]})
    (out / "index.json").write_text(json.dumps({"classes": task["classes"], "rows": rows, "dropped": dropped}))
    cut_faces(out, a.task)


class FaceFinder:
    """Face points, but only where a second, separate detector agrees that there is a face.

    Given a close-up of one eye, the landmark model alone will happily imagine a whole face inside it.
    """

    def __init__(self):
        import mediapipe as mp
        self.mesh = mp.solutions.face_mesh.FaceMesh(static_image_mode=True, refine_landmarks=True, max_num_faces=1)
        self.find = mp.solutions.face_detection.FaceDetection(model_selection=1, min_detection_confidence=0.6)

    def __call__(self, bgr):
        h, w = bgr.shape[:2]
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        found = self.find.process(rgb).detections
        res = self.mesh.process(rgb) if found else None
        if not res or not res.multi_face_landmarks:
            return None
        p = np.array([(q.x * w, q.y * h) for q in res.multi_face_landmarks[0].landmark])
        a, b = p.min(0), p.max(0)
        for d in found:
            r = d.location_data.relative_bounding_box
            c, e = np.array([r.xmin * w, r.ymin * h]), np.array([(r.xmin + r.width) * w, (r.ymin + r.height) * h])
            inter = np.prod(np.clip(np.minimum(b, e) - np.maximum(a, c), 0, None))
            if inter / (np.prod(b - a) + np.prod(e - c) - inter) > 0.45:
                turned_away = min(abs(p[1] - p[234])[0], abs(p[454] - p[1])[0]) / np.ptp(p[:, 0]) < 0.2
                return None if turned_away else p
        return None


def cut_faces(out, task):
    """Where a whole face is visible, cut it exactly as the app does."""
    index = json.loads((out / "index.json").read_text())
    rows, finder = [r for r in index["rows"] if r["view"] == "whole"], FaceFinder()
    for old in out.glob("*_[1-9].jpg"):
        old.unlink()
    for r in list(rows):
        im = cv2.imread(str(out / r["image"]))
        p = finder(im)
        if p is None:
            continue
        for v, (name, (cx, cy, half, _)) in enumerate(BOXES[task](p).items(), 1):
            c, seen = crop(im, cx, cy, half)
            if c is not None and seen > 0.85 and half > 12:
                name_v = r["image"].replace("_0.jpg", f"_{v}.jpg")
                cv2.imwrite(str(out / name_v), c, [cv2.IMWRITE_JPEG_QUALITY, 93])
                rows.append({**r, "image": name_v, "view": "app:" + name})
    (out / "index.json").write_text(json.dumps({**index, "rows": rows}))
    print(sorted(Counter((r["split"], r["label"], r["view"].split(":")[0]) for r in rows).items()))


if __name__ == "__main__":
    main()
