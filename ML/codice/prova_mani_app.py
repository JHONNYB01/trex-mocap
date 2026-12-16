"""Simula il ritaglio delle mani fatto dall'APP (dal gomito e dal polso della persona, non dal
riquadro vero della mano) e misura la precisione delle dita con uno o più passaggi.

  python prova_mani_app.py [--pesi file.pt] [--lato 160]
"""
import argparse
import json
import math

import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import numpy as np
import torch

import mani

ap = argparse.ArgumentParser()
ap.add_argument("--pesi", default=str(mani.MODELLI / "mani_21punti.pt"))
ap.add_argument("--lato", type=int, default=mani.LATO)
ap.add_argument("--quante", type=int, default=3000)
a = ap.parse_args()
mani.LATO = a.lato
dev = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
rete = mani.ReteMano(False).to(dev)
rete.load_state_dict(torch.load(a.pesi, map_location=dev))
rete.eval()
voci = [m for m in json.load(open(mani.WB / "mani.json")) if m["test"] and m["braccio"][2] > 0 and m["braccio"][5] > 0]
voci = voci[: a.quante]
print(f"mani di test con gomito e polso visibili: {len(voci)}")


@torch.no_grad()
def passa(img, cx, cy, lato, flip):
    M = mani.trasformazione(cx, cy, lato, 0.0, flip)
    crop = mani.ritaglia(img, M)
    t = (np.asarray(crop, dtype=np.float32) / 255 - mani.MEDIA) / mani.DEV
    pt, val = mani.punti_da_mappe(rete(torch.from_numpy(t.transpose(2, 0, 1))[None].to(dev)))
    inv = np.linalg.inv(np.vstack([M, [0, 0, 1]]))[:2]
    p = pt[0].numpy()
    return (inv[:, :2] @ p.T).T + inv[:, 2], val[0].numpy()


from PIL import Image
ris = {k: [0, 0] for k in ("riquadro vero (addestramento)", "app: 1 passaggio", "app: 2 passaggi", "app: 3 passaggi")}
for m in voci:
    img = Image.open(mani.IMMAGINI / m["file"]).convert("RGB")
    k = np.array(m["kpts"]).reshape(21, 3)
    v = k[:, 2] > 0
    x, y, w, h = m["box"]
    scala = max(w, h)
    flip = m["lato"] == "L"

    def conta(nome, p):
        d = np.linalg.norm(p - k[:, :2], axis=1) / scala
        ris[nome][0] += int(((d < 0.2) & v).sum())
        ris[nome][1] += int(v.sum())

    p, _ = passa(img, x + w / 2, y + h / 2, scala * 1.3, flip)
    conta("riquadro vero (addestramento)", p)
    ex, ey, _, wx, wy, _ = m["braccio"]
    fx, fy = wx - ex, wy - ey
    avamb = math.hypot(fx, fy)
    if avamb < 8:
        continue
    p, c = passa(img, wx + 0.33 * fx, wy + 0.33 * fy, avamb * 1.2, flip)     # come nell'app
    conta("app: 1 passaggio", p)
    for n in (2, 3):
        if (c > 0.08).sum() >= 10:
            wgt = np.clip(c, 0, None) + 1e-6
            c0 = (p * wgt[:, None]).sum(0) / wgt.sum()
            q = p[c > np.median(c)]
            if len(q) >= 3:
                l2 = max((q.max(0) - q.min(0)).max() * 1.4, avamb * 0.4)
                p2, c2 = passa(img, c0[0], c0[1], l2, flip)
                if c2.mean() > c.mean():
                    p, c = p2, c2
        conta(f"app: {n} passaggi", p)
for nome, (g, t) in ris.items():
    print(f"  {nome:32s} PCK@0.2 = {g / max(t, 1):.3f}")
