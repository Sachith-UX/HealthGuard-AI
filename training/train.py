"""Step 2. Train one screening model, measure it honestly and export it for the app.

    python training/train.py eye --work work --faces path/to/everyday/face/photos

--faces is a folder of ordinary face photos from a different source. Half of them set the alarm level, and the
other half measure how often healthy people would get a false alarm.
Writes models/screening/<task>.onnx and <task>.json. The app picks both up at its next start.
"""
import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import torch
from torch import nn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from healthguard.regions import BOXES, crop  # noqa: E402
from training.prepare import FaceFinder  # noqa: E402

INPUT = 160
MEAN, STD = 0.45, 0.225
MIN_TEST = 20


# Pictures ---------------------------------------------------------------------
def like_a_webcam(im, r):
    """Small, soft, noisy, slightly wrong colours: what a laptop camera gives."""
    s = int(r.uniform(44, 150))
    im = cv2.resize(cv2.resize(im, (s, s), interpolation=cv2.INTER_AREA), (INPUT, INPUT))
    if r.random() < 0.5:
        im = cv2.GaussianBlur(im, (0, 0), r.uniform(0.4, 1.6))
    x = im.astype(np.float32) / 255
    x = np.clip(x, 0, 1) ** r.uniform(0.75, 1.35) * r.uniform(0.88, 1.12, 3).astype(np.float32)
    x += r.normal(0, r.uniform(0, 0.03), im.shape).astype(np.float32)
    im = (np.clip(x, 0, 1) * 255).astype(np.uint8)
    ok, j = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, int(r.uniform(45, 95))])
    return cv2.imdecode(j, 1)


def centre(im):
    h, w = im.shape[:2]
    s = min(h, w)
    y, x = (h - s) // 2, (w - s) // 2
    return cv2.resize(im[y:y + s, x:x + s], (INPUT, INPUT), interpolation=cv2.INTER_AREA)


def varied(im, whole, r):
    h, w = im.shape[:2]
    s = min(h, w) * (r.uniform(0.6, 1.0) if whole else r.uniform(0.82, 1.0))
    cx, cy = (r.uniform(s / 2, v - s / 2) if v > s else v / 2 for v in (w, h))
    m = cv2.getRotationMatrix2D((cx, cy), r.uniform(-15, 15), INPUT / s)
    m[:, 2] += INPUT / 2 - np.array([cx, cy])
    im = cv2.warpAffine(im, m, (INPUT, INPUT), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT)
    if r.random() < 0.5:
        im = im[:, ::-1].copy()
    return like_a_webcam(im, r) if r.random() < 0.65 else im


def tensor(ims):
    x = np.stack(ims)[..., ::-1].astype(np.float32).transpose(0, 3, 1, 2) / 255
    return torch.from_numpy((x - MEAN) / STD)


# Model ----------------------------------------------------------------------------
class Screener(nn.Module):
    """EfficientNet-Lite0. Returns class scores and, for each class, a map of where the evidence was."""

    def __init__(self, classes, weights=None):
        super().__init__()
        import timm
        self.net = timm.create_model("efficientnet_lite0", pretrained=not weights, drop_rate=0.3, num_classes=1000)
        if weights:
            self.net.load_state_dict(torch.load(weights, weights_only=True))
        self.net.reset_classifier(classes)

    def forward(self, x):
        f = self.net.forward_features(x)
        return self.net.forward_head(f), f


class Export(nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model
        self.to_map = nn.Conv2d(model.net.num_features, model.net.classifier.out_features, 1)
        self.to_map.weight.data = model.net.classifier.weight.data[:, :, None, None].clone()
        self.to_map.bias.data = model.net.classifier.bias.data.clone()

    def forward(self, x):
        maps = self.to_map(self.model.net.forward_features(x))
        return maps.mean((2, 3)), maps


def predict(model, ims, temperature=1.0):
    model.eval()
    out = []
    with torch.no_grad():
        for i in range(0, len(ims), 64):
            out.append(torch.softmax(model(tensor(ims[i:i + 64]))[0] / temperature, 1))
    return torch.cat(out).numpy() if out else np.zeros((0, 1))


def auc(pos, neg):
    order = np.argsort(np.concatenate([neg, pos]), kind="stable")
    rank = np.empty(len(order))
    rank[order] = np.arange(1, len(order) + 1)
    return float((rank[len(neg):].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def everyday_faces(task, folders, limit=1500):
    """Crops from ordinary faces, cut by the app's own code. Returns one list of crops per face."""
    finder, faces = FaceFinder(), []
    for folder in folders:
        for f in sorted(Path(folder).iterdir()):
            im = cv2.imread(str(f)) if f.suffix.lower() in (".jpg", ".jpeg", ".png") else None
            if im is None or len(faces) >= limit:
                continue
            p = finder(im)
            if p is None or np.ptp(p[:, 0]) < 90:
                continue
            crops = [crop(im, x, y, half) for x, y, half, _ in BOXES[task](p).values()]
            crops = [c for c, seen in crops if c is not None and seen > 0.95]
            if crops:
                faces.append([centre(c) for c in crops])
    return faces


def by_photo(split, label, r):
    """App-cut crops of one class, grouped by the photo they came from."""
    out = defaultdict(list)
    for im, y, whole, _, photo in split:
        if y == label and not whole:
            out[photo].append(like_a_webcam(centre(im), r))
    return list(out.values())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--work", type=Path, default=Path("work"))
    ap.add_argument("--faces", type=Path, nargs="*", default=[])
    ap.add_argument("--weights")
    ap.add_argument("--epochs", type=int, default=10)
    ap.add_argument("--per-epoch", type=int, default=6000)
    ap.add_argument("--false-alarms", type=float, default=0.02, help="allowed share of healthy photos per sign")
    ap.add_argument("--measure", action="store_true", help="skip training, only test the model that is there")
    ap.add_argument("--out", type=Path, default=ROOT / "models" / "screening")
    a = ap.parse_args()
    torch.manual_seed(0)
    r = np.random.default_rng(0)
    folder = a.work / a.task
    index = json.loads((folder / "index.json").read_text())
    classes, rows = index["classes"], index["rows"]
    n = len(classes)
    data = defaultdict(list)
    for row in rows:
        im = cv2.imread(str(folder / row["image"]))
        k = 224 / min(im.shape[:2])
        if k < 1:
            im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        data[row["split"]].append((im, classes.index(row["label"]), row["view"] == "whole", row["group"], row["image"].split("_")[0]))
    train, val, test = data["train"], data["val"], data["test"]
    print({k: len(v) for k, v in data.items()}, flush=True)
    if a.measure:
        return measure(a, classes, data)

    # Each class is seen equally often, and within a class each photo group counts once however many copies it has.
    copies = Counter((g, w) for _, _, w, g, _ in train)
    per = Counter()
    for (_, y, w, g, _) in train:
        per[y, w] += 1 / copies[g, w]
    share = {(y, w): (0.7 if w else 0.3) if per[y, not w] > 25 else 1.0 for y, w in per}
    weight = np.array([share[y, w] / per[y, w] / copies[g, w] if share[y, w] < 1 or w or per[y, not w] <= 25 else 0
                       for _, y, w, g, _ in train])
    weight /= weight.sum()

    model = Screener(n, a.weights)
    head = [p for k, p in model.named_parameters() if "classifier" in k]
    body = [p for k, p in model.named_parameters() if "classifier" not in k]
    opt = torch.optim.AdamW([{"params": body, "lr": 4e-4}, {"params": head, "lr": 2e-3}], weight_decay=0.02)
    steps = a.epochs * a.per_epoch // 48
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, [4e-4, 2e-3], total_steps=steps + 1, pct_start=0.15)
    loss_fn = nn.CrossEntropyLoss(label_smoothing=0.05)
    fixed = np.random.default_rng(1)
    val_x, val_y = [like_a_webcam(centre(im), fixed) for im, *_ in val], np.array([y for _, y, *_ in val])
    best, best_state = -1, None
    for epoch in range(a.epochs):
        model.train()
        t, total = time.time(), 0
        pick = r.choice(len(train), a.per_epoch, p=weight)
        for s in range(0, len(pick) - 47, 48):
            b = [train[i] for i in pick[s:s + 48]]
            loss = loss_fn(model(tensor([varied(im, w, r) for im, _, w, *_ in b]))[0], torch.tensor([y for _, y, *_ in b]))
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            total += loss.item()
        p = predict(model, val_x)
        recall = [float((p[val_y == c].argmax(1) == c).mean()) for c in range(n)]
        score = float(np.mean(recall))
        print(f"epoch {epoch + 1} loss {total / (len(pick) // 48):.3f} balanced accuracy {score:.3f} "
              f"{dict(zip(classes, np.round(recall, 2)))} {time.time() - t:.0f}s", flush=True)
        if score > best:
            best, best_state = score, {k: v.clone() for k, v in model.state_dict().items()}
    model.load_state_dict(best_state)

    a.out.mkdir(parents=True, exist_ok=True)
    ex = Export(model).eval()
    x = tensor(val_x[:1])
    torch.onnx.export(ex, x, str(a.out / f"{a.task}.onnx"), input_names=["image"], output_names=["scores", "maps"],
                      opset_version=13, dynamo=False)
    gap = float(np.abs(Exported(a).scores(val_x[:1]) - ex(x)[0].detach().numpy()).max())
    assert gap < 0.02, f"the exported model differs from the trained one by {gap}"
    measure(a, classes, data)


class Exported:
    """The finished .onnx file, run the way the app runs it."""

    def __init__(self, a):
        self.net = cv2.dnn.readNetFromONNX(str(a.out / f"{a.task}.onnx"))

    def scores(self, ims):
        out = []
        for im in ims:
            self.net.setInput(tensor([im]).numpy())
            out.append(self.net.forward("scores")[0].copy())
        return np.array(out)


def measure(a, classes, data):
    """Sets the alarm levels on validation photos and everyday faces, then tests once on photos kept aside."""
    n, r, model = len(classes), np.random.default_rng(1), Exported(a)
    val, close = data["val"], [row for row in data["test"] if row[2]]
    val_x, val_y = [like_a_webcam(centre(im), r) for im, *_ in val], np.array([y for _, y, *_ in val])

    # Temperature: makes "80%" mean about 80% on photos like these.
    logits, temps = torch.from_numpy(model.scores(val_x)), np.linspace(0.6, 3, 49)
    t = float(temps[int(np.argmin([nn.functional.cross_entropy(logits / q, torch.tensor(val_y)).item() for q in temps]))])

    def predict(ims):
        return torch.softmax(torch.from_numpy(model.scores(ims)) / t, 1).numpy()

    faces = everyday_faces(a.task, a.faces) if a.faces else []
    r.shuffle(faces)
    setting, checking = faces[::2], faces[1::2]
    # At most --false-alarms of healthy people may reach the alarm level of a sign, on their worst region.
    calm = [[like_a_webcam(c, r) for c in f] for f in setting] or by_photo(val, 0, r) or [[x] for x, y in zip(val_x, val_y) if y == 0]
    p_calm = [predict(f) for f in calm]
    worst = np.array([p.max(0) for p in p_calm])
    ty = np.array([y for _, y, *_ in close])
    limits = [None] + [min(0.9, max(0.35, float(np.quantile(worst[:, c], 1 - a.false_alarms)))) for c in range(1, n)]
    # A sign that could not be tested on enough different photos stays switched off in the app.
    limits = [v if v and (ty == c).sum() >= MIN_TEST else None for c, v in enumerate(limits)]
    lim = np.array([v or 2.0 for v in limits])
    # "Something, but not sure what": how unlike healthy a region is, whichever sign it leans to.
    unsure = min(0.98, max(0.5, float(np.quantile([1 - p[:, 0].min() for p in p_calm], 1 - a.false_alarms))))

    def alarm(p):
        return bool((p >= lim).any() or (1 - p[:, 0]).max() >= unsure)

    report = {"train_photos": len({g for _, _, _, g, _ in data["train"]}), "test_photos": len(close), "signs": {}}
    variants = {"clear_photo": [centre(im) for im, *_ in close], "like_webcam": [like_a_webcam(centre(im), r) for im, *_ in close]}
    for name, xs in variants.items():
        p = predict(xs)
        report[name] = {"balanced_accuracy": round(float(np.mean([(p[ty == c].argmax(1) == c).mean() for c in range(n)])), 3),
                        "healthy_false_alarm": round(float(np.mean([alarm(q[None]) for q in p[ty == 0]])), 3)}
        for c in range(1, n):
            q = p[ty == c]
            s = report["signs"].setdefault(classes[c], {"test_images": int((ty == c).sum()), "active": limits[c] is not None})
            s[name] = {"found_as_this_sign": round(float((q[:, c] >= lim[c]).mean()), 3),
                       "raised_any_alarm": round(float(np.mean([alarm(v[None]) for v in q])), 3),
                       "auc_vs_healthy": round(auc(q[:, c], p[ty == 0][:, c]), 3)}
    # The most realistic test: whole-face photos, cut by the app's own code. There are few, so read it with care.
    report["whole_faces"] = {}
    for c in range(n):
        found = [alarm(predict(f)) for f in by_photo(data["test"], c, r)]
        if found:
            report["whole_faces"][classes[c]] = {"photos": len(found), "raised_any_alarm": round(float(np.mean(found)), 3)}
    if checking:
        p = [predict([like_a_webcam(c, r) for c in f]) for f in checking]
        report["everyday_faces"] = {
            "faces": len(checking), "false_alarm_any": round(float(np.mean([alarm(q) for q in p])), 3),
            "unsure": round(float(np.mean([(1 - q[:, 0]).max() >= unsure and not (q >= lim).any() for q in p])), 3),
            "by_sign": {classes[c]: round(float(np.mean([q[:, c].max() >= lim[c] for q in p])), 3) for c in range(1, n)}}
    (a.out / f"{a.task}.json").write_text(json.dumps(
        {"task": a.task, "input": INPUT, "mean": MEAN, "std": STD, "classes": classes, "temperature": round(t, 3),
         "limits": [v and round(v, 3) for v in limits], "unsure_limit": round(unsure, 3), "report": report}, indent=1))
    print(json.dumps({"limits": dict(zip(classes, limits)), "unsure": unsure, **report}, indent=1))


if __name__ == "__main__":
    main()
