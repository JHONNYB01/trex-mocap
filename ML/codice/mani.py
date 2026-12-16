"""Rete che trova i 21 punti di ogni mano (polso + 4 punti per ognuna delle 5 dita), addestrata da noi
su COCO-WholeBody.

Ingresso: il ritaglio quadrato della mano (160x160). Le mani sinistre vengono specchiate così la rete
impara un solo tipo di mano; quando si usa, la mano sinistra si specchia prima e si rispecchia dopo.
Architettura: ResNet-18 (pesi di partenza ImageNet) + 3 deconvoluzioni -> 21 mappe di calore 40x40.

Uso:
  python mani.py addestra --minuti 30
  python mani.py valuta
"""
import sys as _sys
_sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))   # per 'comune' anche con python -I
import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torchvision
from PIL import Image, ImageEnhance

from comune import punti_dark

RADICE = Path(__file__).resolve().parent.parent
WB = RADICE / "dati" / "wholebody"
IMMAGINI = RADICE / "dati" / "coco" / "immagini" / "train2017"
MODELLI = RADICE / "modelli"
import os as _os
LATO = int(_os.environ.get("MANI_LATO", "192"))
MAPPA = LATO // 4
NOMI = ["polso",
        "pollice_1", "pollice_2", "pollice_3", "pollice_punta",
        "indice_1", "indice_2", "indice_3", "indice_punta",
        "medio_1", "medio_2", "medio_3", "medio_punta",
        "anulare_1", "anulare_2", "anulare_3", "anulare_punta",
        "mignolo_1", "mignolo_2", "mignolo_3", "mignolo_punta"]
MEDIA = np.array([0.485, 0.456, 0.406], dtype=np.float32)
DEV = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def trasformazione(cx, cy, lato, rot=0.0, flip=False):
    s = LATO / lato
    c, si = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    M = np.array([[s * c, s * si, 0], [-s * si, s * c, 0]], dtype=np.float64)
    M[:, 2] = np.array([LATO / 2, LATO / 2]) - M[:, :2] @ np.array([cx, cy])
    if flip:
        M = np.array([[-1, 0, LATO - 1], [0, 1, 0]]) @ np.vstack([M, [0, 0, 1]])
    return M


def ritaglia(img, M):
    inv = np.linalg.inv(np.vstack([M, [0, 0, 1]]))[:2]
    return img.transform((LATO, LATO), Image.AFFINE, data=tuple(inv.flatten()), resample=Image.BILINEAR)


class Mani(torch.utils.data.Dataset):
    def __init__(self, test, aumenta):
        self.voci = [m for m in json.load(open(WB / "mani.json")) if m["test"] == test]
        self.aumenta = aumenta

    def __len__(self):
        return len(self.voci)

    def __getitem__(self, i):
        m = self.voci[i]
        img = Image.open(IMMAGINI / m["file"]).convert("RGB")
        x, y, w, h = m["box"]
        cx, cy, lato = x + w / 2, y + h / 2, max(w, h) * 1.3
        rot = 0.0
        br = m.get("braccio")
        if self.aumenta and br and br[2] > 0 and br[5] > 0 and random.random() < 0.5:
            # ritaglio come lo fa l'APP: dal gomito e dal polso, senza conoscere il riquadro della mano
            fx, fy = br[3] - br[0], br[4] - br[1]
            av = math.hypot(fx, fy)
            if av > 8:
                o = random.uniform(0.15, 0.55)
                cx, cy = br[3] + o * fx, br[4] + o * fy
                lato = av * random.uniform(0.9, 1.7)
                lato = min(max(lato, max(w, h) * 1.1), max(w, h) * 4)
            rot = random.uniform(-30, 30)
        elif self.aumenta:
            lato *= random.uniform(0.85, 1.25)
            cx += random.uniform(-0.1, 0.1) * lato
            cy += random.uniform(-0.1, 0.1) * lato
            rot = random.uniform(-70, 70)
        M = trasformazione(cx, cy, lato, rot, flip=(m["lato"] == "L"))
        crop = ritaglia(img, M)
        if self.aumenta:
            crop = ImageEnhance.Brightness(crop).enhance(random.uniform(0.7, 1.3))
            crop = ImageEnhance.Contrast(crop).enhance(random.uniform(0.7, 1.3))
        t = (np.asarray(crop, dtype=np.float32) / 255 - MEDIA) / DEV
        k = np.array(m["kpts"], dtype=np.float64).reshape(21, 3)
        vis = (k[:, 2] > 0).astype(np.float32)
        pt = (M[:, :2] @ k[:, :2].T).T + M[:, 2]
        yy, xx = np.mgrid[0:MAPPA, 0:MAPPA].astype(np.float32)
        mappe = np.zeros((21, MAPPA, MAPPA), np.float32)
        for j in range(21):
            u, v = pt[j] / 4
            if vis[j] and 0 <= u < MAPPA and 0 <= v < MAPPA:
                mappe[j] = np.exp(-((xx - u) ** 2 + (yy - v) ** 2) / (2 * 1.5 ** 2))
            else:
                vis[j] = 0
        return (torch.from_numpy(t.transpose(2, 0, 1)), torch.from_numpy(mappe), torch.from_numpy(vis),
                torch.from_numpy(pt.astype(np.float32)), torch.tensor(LATO / lato * max(w, h), dtype=torch.float32))


class ReteMano(nn.Module):
    def __init__(self, pesi_imagenet=True):
        super().__init__()
        r = torchvision.models.resnet18(weights="IMAGENET1K_V1" if pesi_imagenet else None)
        self.base = nn.Sequential(r.conv1, r.bn1, r.relu, r.maxpool, r.layer1, r.layer2, r.layer3, r.layer4)
        strati, c = [], 512
        for _ in range(3):
            strati += [nn.ConvTranspose2d(c, 256, 4, 2, 1, bias=False), nn.BatchNorm2d(256), nn.ReLU(True)]
            c = 256
        self.su = nn.Sequential(*strati)
        self.testa = nn.Conv2d(256, 21, 1)

    def forward(self, x):
        return self.testa(self.su(self.base(x)))


def punti_da_mappe(m):
    """Punti nel ritaglio (metodo DARK, vedi comune.py) e fiducia."""
    p, val = punti_dark(m, 1.5)
    return p * 4, val


def addestra(minuti, lotto=64):
    dev = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
    ds = Mani(test=False, aumenta=True)
    dl = torch.utils.data.DataLoader(ds, batch_size=lotto, shuffle=True, num_workers=6, timeout=120,
                                     drop_last=True, persistent_workers=True)
    rete = ReteMano().to(dev)
    if (MODELLI / "mani_21punti.pt").exists():          # riprende da dove era arrivato
        rete.load_state_dict(torch.load(MODELLI / "mani_21punti.pt", map_location=dev))
        print("riparto dai pesi già addestrati", flush=True)
    ottim = torch.optim.AdamW(rete.parameters(), lr=1e-3, weight_decay=1e-4)
    print(f"addestramento dita: {len(ds)} mani, {minuti} minuti", flush=True)
    t0 = time.time()
    fine = t0 + minuti * 60
    passo, giro, stima, storia = 0, 0, None, []
    while time.time() < fine:
        giro += 1
        rete.train()
        somma = n = 0
        for x, mappe, vis, _, _ in dl:
            if stima is None and passo == 30:
                stima = int(minuti * 60 / ((time.time() - t0) / 30))
                print(f"  circa {stima} lotti in tutto", flush=True)
            tot = stima or 10 ** 9
            lr = 1e-3 * min(1.0, passo / 300) * 0.5 * (1 + math.cos(math.pi * min(1.0, passo / tot)))
            for g in ottim.param_groups:
                g["lr"] = max(lr, 1e-5)
            x, mappe, vis = x.to(dev), mappe.to(dev), vis.to(dev)
            perdita = (((rete(x) - mappe) ** 2).mean((2, 3)) * vis).mean() * 1000
            ottim.zero_grad()
            perdita.backward()
            ottim.step()
            somma += perdita.item()
            n += 1
            passo += 1
            if time.time() > fine:
                break
        storia.append({"giro": giro, "perdita": somma / max(n, 1)})
        print(f"giro {giro}: perdita {somma / max(n, 1):.3f}  ({(time.time() - t0) / 60:.1f} min)", flush=True)
        torch.save(rete.state_dict(), MODELLI / "mani_21punti.pt")
    json.dump(storia, open(MODELLI / "mani_storia.json", "w"), indent=1)


@torch.no_grad()
def valuta(pesi=None, uscita="mani_risultati.json"):
    dev = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
    rete = ReteMano(False).to(dev)
    rete.load_state_dict(torch.load(pesi or MODELLI / "mani_21punti.pt", map_location=dev))
    rete.eval()
    ds = Mani(test=True, aumenta=False)
    dl = torch.utils.data.DataLoader(ds, batch_size=128, num_workers=8)
    giusti, contati, errori = np.zeros(21), np.zeros(21), []
    for x, _, vis, vero, lato in dl:
        pt, _ = punti_da_mappe(rete(x.to(dev)).float().cpu())
        d = torch.linalg.norm(pt - vero, dim=-1)                       # pixel del ritaglio
        rel = (d / lato[:, None]).numpy()                              # rispetto alla grandezza della mano
        v = vis.numpy() > 0
        giusti += ((rel < 0.2) & v).sum(0)
        contati += v.sum(0)
        errori += list(rel[v])
    ris = {"mani_di_test": len(ds),
           "PCK@0.2_totale (punto entro il 20% della grandezza della mano)": float(giusti.sum() / contati.sum()),
           "errore_medio_rispetto_alla_mano": float(np.mean(errori)),
           "PCK@0.2_per_punto": {NOMI[j]: float(giusti[j] / max(contati[j], 1)) for j in range(21)}}
    json.dump(ris, open(MODELLI / uscita, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(ris, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cosa", choices=["addestra", "valuta"])
    ap.add_argument("--minuti", type=float, default=30)
    ap.add_argument("--pesi", default=None)
    ap.add_argument("--uscita", default=None)
    a = ap.parse_args()
    MODELLI.mkdir(exist_ok=True)
    if a.cosa == "addestra":
        addestra(a.minuti)
    else:
        valuta(pesi=a.pesi, **({"uscita": a.uscita} if a.uscita else {}))
