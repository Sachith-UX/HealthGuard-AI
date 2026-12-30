"""Builds healthguard/web/body.bin, the clothed 3D body on the dashboard, from the MakeHuman base mesh (CC0).

    python training/make_body.py FOLDER     FOLDER holds base.obj and the macrodetails *.target files

Six shapes (female and male, each thin, average and heavy) are stored, and the page blends between them.
"""
import json
import sys
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent.parent / "healthguard" / "web" / "body.bin"
KEEP = {"body": "skin", "helper-tights": "suit", "helper-l-eye": "eyes", "helper-r-eye": "eyes"}


def read_obj(path):
    verts, faces, group = [], {}, None
    for line in path.read_text().splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == "v":
            verts.append([float(x) for x in p[1:4]])
        elif p[0] == "g":
            group = p[1]
        elif p[0] == "f" and group in KEEP:
            i = [int(x.split("/")[0]) - 1 for x in p[1:]]
            faces.setdefault(KEEP[group], []).extend([i[0], i[k], i[k + 1]] for k in range(1, len(i) - 1))
    return np.array(verts), {k: np.array(v) for k, v in faces.items()}


def target(path, n):
    d = np.zeros((n, 3))
    for line in path.read_text().splitlines():
        p = line.split()
        if len(p) == 4 and p[0].isdigit():
            d[int(p[0])] = [float(x) for x in p[1:]]
    return d


def main(folder):
    folder = Path(folder)
    base, faces = read_obj(folder / "base.obj")
    shapes = []
    for sex in ("female", "male"):
        mean = sum(target(folder / f"{e}-{sex}-young.target", len(base)) for e in ("african", "asian", "caucasian")) / 3
        for w in ("minweight", "averageweight", "maxweight"):
            shapes.append(base + mean + target(folder / f"universal-{sex}-young-averagemuscle-{w}.target", len(base)))
    # The skin under the suit is never seen, so it is left out. Head, hands and feet stay.
    suit = np.unique(faces["suit"])
    mid = shapes[1]
    skin = np.unique(faces["skin"])
    seen = {}
    for f in faces["suit"]:
        for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            seen[tuple(sorted(e))] = seen.get(tuple(sorted(e)), 0) + 1
    rim = np.unique([e for e, n in seen.items() if n == 1])      # collar and cuffs, where skin must reach under the cloth
    near = np.array([np.min(np.linalg.norm(mid[suit] - mid[v], axis=1)) < 0.22
                     and np.min(np.linalg.norm(mid[rim] - mid[v], axis=1)) > 0.6 for v in skin])
    hidden = set(skin[near])
    faces["skin"] = np.array([f for f in faces["skin"] if not all(v in hidden for v in f)])
    blobs, head = [], {"parts": {}, "scale": 1000}
    for name, tri in faces.items():
        used, idx = np.unique(tri, return_inverse=True)
        head["parts"][name] = {"verts": len(used), "tris": len(tri)}
        for s in shapes:
            blobs.append(np.round(s[used] * 1000).astype("<i2").tobytes())
        blobs.append(idx.reshape(-1).astype("<u2").tobytes())
    text = json.dumps(head).encode()
    text += b" " * (-len(text) % 4)
    OUT.write_bytes(len(text).to_bytes(4, "little") + text + b"".join(blobs))
    print(OUT, OUT.stat().st_size, head)
    for i, s in enumerate(shapes):
        u = np.unique(faces["skin"])
        print(i, "height", np.ptp(s[u][:, 1]).round(2), "x", s[u].min(0).round(2), s[u].max(0).round(2))


if __name__ == "__main__":
    main(sys.argv[1])
