"""Converte le nostre reti (PyTorch) in modelli Core ML che l'app per Mac usa dal vivo.

Ingresso dei modelli: un'immagine RGB (il ritaglio della persona 192x256 o della mano 160x160);
la normalizzazione (media/deviazione di ImageNet) è dentro il modello.
Uscita: le mappe di calore (17 per il corpo, 21 per la mano).

Uso: python esporta.py
"""
from pathlib import Path

import sys as _sys
_sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))   # per 'comune' anche con python -I
import coremltools as ct
import numpy as np
import torch
import torch.nn as nn

import corpo
import mani

RADICE = Path(__file__).resolve().parent.parent
DEST = RADICE.parent / "TRexMocap" / "ModelliNostri"
MEDIA = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
DEV = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)


class ConNormalizzazione(nn.Module):
    """Riceve pixel 0..255 e normalizza come in addestramento (per canale, esatto)."""
    def __init__(self, rete):
        super().__init__()
        self.rete = rete

    def forward(self, x):
        return self.rete((x / 255.0 - MEDIA) / DEV)


def converti(rete, pesi, larghezza, altezza, nome, descrizione, punti):
    rete.load_state_dict(torch.load(pesi, map_location="cpu"))
    m = ConNormalizzazione(rete).eval()
    esempio = torch.rand(1, 3, altezza, larghezza) * 255
    tracciata = torch.jit.trace(m, esempio)
    ml = ct.convert(tracciata,
                    inputs=[ct.ImageType(name="immagine", shape=esempio.shape, color_layout=ct.colorlayout.RGB)],
                    outputs=[ct.TensorType(name="mappe")],
                    minimum_deployment_target=ct.target.macOS14,
                    convert_to="mlprogram")
    ml.short_description = descrizione
    ml.author = "Progetto T-rex Mocap (addestrato da noi)"
    ml.user_defined_metadata["punti"] = ",".join(punti)
    DEST.mkdir(parents=True, exist_ok=True)
    out = DEST / f"{nome}.mlpackage"
    ml.save(str(out))
    # controllo: Core ML e PyTorch devono dare le stesse mappe
    from PIL import Image
    img = Image.fromarray(np.uint8(esempio[0].permute(1, 2, 0).numpy()))
    a = ml.predict({"immagine": img})["mappe"]
    b = m(torch.from_numpy(np.asarray(img, dtype=np.float32)).permute(2, 0, 1)[None]).detach().numpy()
    print(f"{nome}: salvato in {out}; differenza massima Core ML / PyTorch: {np.abs(a - b).max():.4f} "
          f"(mappe fino a {np.abs(b).max():.3f})")


if __name__ == "__main__":
    M = RADICE / "modelli"
    if (M / "corpo_23punti.pt").exists():
        converti(corpo.ReteCorpo(False), M / "corpo_23punti.pt", corpo.L, corpo.A, "CorpoNostro",
                 "Trova 23 punti (17 del corpo + 6 dei piedi) nel ritaglio della persona (192x256).", corpo.NOMI)
    if (M / "mani_21punti.pt").exists():
        converti(mani.ReteMano(False), M / "mani_21punti.pt", mani.LATO, mani.LATO, "ManoNostra",
                 "Trova i 21 punti della mano destra nel ritaglio della mano (160x160).", mani.NOMI)
    import viso
    if (M / "viso_68punti.pt").exists():
        converti(viso.ReteViso(False), M / "viso_68punti.pt", viso.LATO, viso.LATO, "VisoNostro",
                 "Trova i 68 punti del viso nel ritaglio del viso (160x160).", viso.NOMI)
