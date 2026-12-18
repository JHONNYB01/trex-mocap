"""Network that finds 23 keypoints: the 17 body ones (COCO style) + 6 for the feet (big toe, small toe, heel),
trained by me on COCO-WholeBody.

"Top-down" scheme: the person is cropped (bounding box), the network outputs 17 heatmaps
(one per joint) and the hottest point of each heatmap is the joint.
Architecture: ResNet-18 (ImageNet starting weights, transfer learning) + 3
"deconvolution" layers that bring the resolution back to 1/4 of the input.

Usage:
  python corpo.py addestra --minuti 45
  python corpo.py valuta
"""
import sys as _sys
_sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))   # so 'comune' is found even with python -I
import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import torchvision
from PIL import Image, ImageEnhance

from comune import punti_dark

RADICE = Path(__file__).resolve().parent.parent
DATI = RADICE / "dati" / "coco"
WB = RADICE / "dati" / "wholebody"
MODELLI = RADICE / "modelli"

NOMI = ["naso", "occhio_sx", "occhio_dx", "orecchio_sx", "orecchio_dx",
        "spalla_sx", "spalla_dx", "gomito_sx", "gomito_dx", "polso_sx", "polso_dx",
        "fianco_sx", "fianco_dx", "ginocchio_sx", "ginocchio_dx", "caviglia_sx", "caviglia_dx",
        "alluce_sx", "mignolo_piede_sx", "tallone_sx", "alluce_dx", "mignolo_piede_dx", "tallone_dx"]
J = len(NOMI)
SCAMBIO = [0, 2, 1, 4, 3, 6, 5, 8, 7, 10, 9, 12, 11, 14, 13, 16, 15, 20, 21, 22, 17, 18, 19]   # left <-> right
SIGMA_OKS = np.array([.26, .25, .25, .35, .35, .79, .79, .72, .72, .62, .62,
                      1.07, 1.07, .87, .87, .89, .89, .68, .66, .66, .68, .66, .66]) / 10.0   # COCO / WholeBody tolerances
L, A = 192, 256          # input (width, height)
HL, HA = L // 4, A // 4  # heatmaps 48 x 64
MEDIA = np.array([0.485, 0.456, 0.406], dtype=np.float32)
DEV = np.array([0.229, 0.224, 0.225], dtype=np.float32)


# ------------------------------------------------------------------ data
def riquadro(bbox, allarga=1.25):
    """Centre and size of the crop, with 3:4 proportions like the input."""
    x, y, w, h = bbox
    cx, cy = x + w / 2, y + h / 2
    if w > h * L / A:
        h = w * A / L
    else:
        w = h * L / A
    return cx, cy, w * allarga, h * allarga


def trasformazione(cx, cy, w, h, rot=0.0, flip=False):
    """2x3 matrix that maps the original image into the L x A crop."""
    s = L / w
    c, si = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    # rotate and scale around the person's centre, then move that centre to the centre of the crop
    M = np.array([[s * c, s * si, 0], [-s * si, s * c, 0]], dtype=np.float64)
    M[:, 2] = np.array([L / 2, A / 2]) - M[:, :2] @ np.array([cx, cy])
    if flip:
        M = np.array([[-1, 0, L - 1], [0, 1, 0]]) @ np.vstack([M, [0, 0, 1]])
    return M


def ritaglia(img, M):
    inv = np.linalg.inv(np.vstack([M, [0, 0, 1]]))[:2]
    return img.transform((L, A), Image.AFFINE, data=tuple(inv.flatten()), resample=Image.BILINEAR)


class Persone(torch.utils.data.Dataset):
    def __init__(self, test, aumenta):
        self.cartella = DATI / "immagini" / "train2017"
        self.voci = []
        for im in json.load(open(WB / "corpo23.json")):
            if im["test"] != test:
                continue
            for p in im["persone"]:
                self.voci.append((im["file"], im["img"], p))
        self.aumenta = aumenta

    def __len__(self):
        return len(self.voci)

    def __getitem__(self, i):
        file, img_id, p = self.voci[i]
        img = Image.open(self.cartella / file).convert("RGB")
        cx, cy, w, h = riquadro(p["bbox"])
        rot, flip = 0.0, False
        if self.aumenta and random.random() < 0.3:
            kk = np.array(p["kpts"]).reshape(J, 3)
            sopra = [j for j in range(11) if kk[j, 2] > 0]
            sotto = [j for j in range(11, J) if kk[j, 2] > 0]
            scelta = sopra if (random.random() < 0.6 and len(sopra) >= 3) or len(sotto) < 3 else sotto
            if len(scelta) >= 3:
                q = kk[scelta, :2]
                x0, y0 = q.min(0)
                x1, y1 = q.max(0)
                cx, cy, w, h = riquadro((x0, y0, max(x1 - x0, 1), max(y1 - y0, 1)), allarga=1.5)
        if self.aumenta:
            f = random.uniform(0.75, 1.25)
            w, h = w * f, h * f
            cx += random.uniform(-0.08, 0.08) * w
            cy += random.uniform(-0.08, 0.08) * h
            if random.random() < 0.5:
                rot = random.uniform(-35, 35)
            flip = random.random() < 0.5
        M = trasformazione(cx, cy, w, h, rot, flip)
        crop = ritaglia(img, M)
        if self.aumenta:
            crop = ImageEnhance.Brightness(crop).enhance(random.uniform(0.7, 1.3))
            crop = ImageEnhance.Contrast(crop).enhance(random.uniform(0.7, 1.3))
        x = (np.asarray(crop, dtype=np.float32) / 255 - MEDIA) / DEV
        k = np.array(p["kpts"], dtype=np.float64).reshape(J, 3)
        vis = (k[:, 2] > 0).astype(np.float32)
        pt = (M[:, :2] @ k[:, :2].T).T + M[:, 2]
        if flip:
            pt, vis = pt[SCAMBIO], vis[SCAMBIO]
        # Gaussian heatmaps (sigma 2 heatmap pixels)
        yy, xx = np.mgrid[0:HA, 0:HL].astype(np.float32)
        mappe = np.zeros((J, HA, HL), np.float32)
        for j in range(J):
            u, v = pt[j] / 4
            if vis[j] and 0 <= u < HL and 0 <= v < HA:
                mappe[j] = np.exp(-((xx - u) ** 2 + (yy - v) ** 2) / (2 * 2.0 ** 2))
            else:
                vis[j] = 0
        info = np.concatenate([M.flatten(), [img_id, p["area"]]]).astype(np.float64)
        return torch.from_numpy(x.transpose(2, 0, 1)), torch.from_numpy(mappe), \
            torch.from_numpy(vis), torch.from_numpy(info), torch.from_numpy(k.astype(np.float64))


# ------------------------------------------------------------------ network
class ReteCorpo(nn.Module):
    def __init__(self, pesi_imagenet=True):
        super().__init__()
        r = torchvision.models.resnet18(weights="IMAGENET1K_V1" if pesi_imagenet else None)
        self.base = nn.Sequential(r.conv1, r.bn1, r.relu, r.maxpool, r.layer1, r.layer2, r.layer3, r.layer4)
        strati, c = [], 512
        for _ in range(3):
            strati += [nn.ConvTranspose2d(c, 256, 4, 2, 1, bias=False), nn.BatchNorm2d(256), nn.ReLU(True)]
            c = 256
        self.su = nn.Sequential(*strati)
        self.testa = nn.Conv2d(256, J, 1)

    def forward(self, x):
        return self.testa(self.su(self.base(x)))


def punti_da_mappe(m):
    """Keypoints in the L x A crop (DARK method, see comune.py) and confidence."""
    p, val = punti_dark(m, 2.0)
    return p * 4, val


# ------------------------------------------------------------------ training
def addestra(minuti, lotto=48):
    dev = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
    ds = Persone(test=False, aumenta=True)
    dl = torch.utils.data.DataLoader(ds, batch_size=lotto, shuffle=True, num_workers=6, timeout=120,
                                     drop_last=True, persistent_workers=True)
    rete = ReteCorpo().to(dev)
    if (MODELLI / "corpo_23punti.pt").exists():          # resumes from where it stopped
        rete.load_state_dict(torch.load(MODELLI / "corpo_23punti.pt", map_location=dev))
        print("resuming from the already trained weights", flush=True)
    ottim = torch.optim.AdamW(rete.parameters(), lr=1e-3, weight_decay=1e-4)
    passi_epoca = len(dl)
    print(f"training: {len(ds)} people, {passi_epoca} batches per epoch, {minuti} minutes", flush=True)
    t0 = time.time()
    fine = t0 + minuti * 60
    passo, epoca, storia = 0, 0, []
    stima_passi = None
    while time.time() < fine:
        epoca += 1
        rete.train()
        somma, n = 0.0, 0
        for x, mappe, vis, _, _ in dl:
            if stima_passi is None and passo == 30:
                al_passo = (time.time() - t0) / 30
                stima_passi = int(minuti * 60 / al_passo)
                print(f"  {al_passo:.2f} s per batch -> about {stima_passi} batches in total", flush=True)
            totale = stima_passi or 10 ** 9
            lr = 1e-3 * (min(1.0, passo / 300)) * (0.5 * (1 + math.cos(math.pi * min(1.0, passo / totale))))
            for g in ottim.param_groups:
                g["lr"] = max(lr, 1e-5)
            x, mappe, vis = x.to(dev), mappe.to(dev), vis.to(dev)
            pred = rete(x)
            perdita = (((pred - mappe) ** 2).mean((2, 3)) * vis).mean() * 1000
            ottim.zero_grad()
            perdita.backward()
            ottim.step()
            somma += perdita.item()
            n += 1
            passo += 1
            if time.time() > fine:
                break
        storia.append({"giro": epoca, "perdita": somma / max(n, 1), "minuti": (time.time() - t0) / 60})
        print(f"epoch {epoca}: loss {somma / max(n, 1):.3f}  ({(time.time() - t0) / 60:.1f} min)", flush=True)
        torch.save(rete.state_dict(), MODELLI / "corpo_23punti.pt")
    json.dump(storia, open(MODELLI / "corpo_storia.json", "w"), indent=1)


# ------------------------------------------------------------------ evaluation
@torch.no_grad()
def valuta(lotto=64, pesi=None, uscita="corpo_risultati.json"):
    dev = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
    rete = ReteCorpo(pesi_imagenet=False).to(dev)
    rete.load_state_dict(torch.load(pesi or MODELLI / "corpo_23punti.pt", map_location=dev))
    rete.eval()
    ds = Persone(test=True, aumenta=False)
    dl = torch.utils.data.DataLoader(ds, batch_size=lotto, num_workers=8)
    oks_tutti, giusti, contati = [], np.zeros(J), np.zeros(J)
    for x, _, _, info, k in dl:
        x = x.to(dev)
        m = rete(x)
        p1, _ = punti_da_mappe(m)
        p2, _ = punti_da_mappe(rete(torch.flip(x, [3])))   # also tries the mirrored image and averages
        p2[..., 0] = (L - 1) - p2[..., 0]
        pt = (p1 + p2[:, SCAMBIO]) / 2
        for i in range(len(x)):
            M = info[i, :6].numpy().reshape(2, 3)
            inv = np.linalg.inv(np.vstack([M, [0, 0, 1]]))[:2]
            p = pt[i].numpy()
            orig = (inv[:, :2] @ p.T).T + inv[:, 2]
            vero = k[i].numpy()
            v = vero[:, 2] > 0
            area = float(info[i, 7])
            d2 = ((orig - vero[:, :2]) ** 2).sum(1)
            e = d2 / (2 * (area + 1e-9) * (2 * SIGMA_OKS) ** 2)
            if v[:17].any():
                oks_tutti.append(float(np.exp(-e)[:17][v[:17]].mean()))   # official OKS: only the 17 body keypoints
            # keypoint is "correct" if within 10% of the diagonal of the person's box
            soglia = 0.1 * math.sqrt(area / 0.53 + 1e-9)
            ok = np.sqrt(d2) < soglia
            giusti += ok & v
            contati += v
    oks = np.array(oks_tutti)
    soglie = np.arange(0.5, 0.96, 0.05)
    ris = {
        "persone_di_test": int(len(oks)),
        "OKS_medio": float(oks.mean()),
        "AP_stima (media OKS>0.50..0.95)": float(np.mean([(oks > t).mean() for t in soglie])),
        "OKS>0.50": float((oks > 0.5).mean()),
        "OKS>0.75": float((oks > 0.75).mean()),
        "PCK@0.1_per_punto": {NOMI[j]: float(giusti[j] / max(contati[j], 1)) for j in range(J)},
        "PCK@0.1_piedi": float(giusti[17:].sum() / max(contati[17:].sum(), 1)),
        "PCK@0.1_totale": float(giusti.sum() / contati.sum()),
    }
    json.dump(ris, open(MODELLI / uscita, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(ris, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cosa", choices=["addestra", "valuta"])
    ap.add_argument("--minuti", type=float, default=45)
    ap.add_argument("--pesi", default=None)
    ap.add_argument("--uscita", default=None)
    a = ap.parse_args()
    MODELLI.mkdir(exist_ok=True)
    if a.cosa == "addestra":
        addestra(a.minuti)
    else:
        valuta(pesi=a.pesi, **({"uscita": a.uscita} if a.uscita else {}))
