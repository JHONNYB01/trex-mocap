"""Converts my networks (PyTorch) into Core ML models that the Mac app uses live.

Model input: an RGB image (the person crop 192x256 or the hand crop 192x192, the face crop 160x160);
the normalization (ImageNet mean/std) is inside the model.
Output: the heatmaps (17 for the body, 21 for the hand).

Usage: python esporta.py
"""
from pathlib import Path

import sys as _sys
_sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))   # so 'comune' is found even with python -I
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
    """Takes 0..255 pixels and normalizes them as in training (per channel, exact)."""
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
    ml.author = "T-rex Mocap project (trained by me)"
    ml.user_defined_metadata["punti"] = ",".join(punti)
    DEST.mkdir(parents=True, exist_ok=True)
    out = DEST / f"{nome}.mlpackage"
    ml.save(str(out))
    # check: Core ML and PyTorch must give the same heatmaps
    from PIL import Image
    img = Image.fromarray(np.uint8(esempio[0].permute(1, 2, 0).numpy()))
    a = ml.predict({"immagine": img})["mappe"]
    b = m(torch.from_numpy(np.asarray(img, dtype=np.float32)).permute(2, 0, 1)[None]).detach().numpy()
    print(f"{nome}: saved to {out}; max difference Core ML / PyTorch: {np.abs(a - b).max():.4f} "
          f"(heatmaps up to {np.abs(b).max():.3f})")


if __name__ == "__main__":
    M = RADICE / "modelli"
    if (M / "corpo_23punti.pt").exists():
        converti(corpo.ReteCorpo(False), M / "corpo_23punti.pt", corpo.L, corpo.A, "CorpoNostro",
                 "Finds 23 points (17 body + 6 feet) in the person crop (192x256).", corpo.NOMI)
    if (M / "mani_21punti.pt").exists():
        converti(mani.ReteMano(False), M / "mani_21punti.pt", mani.LATO, mani.LATO, "ManoNostra",
                 "Finds the 21 points of a right hand in the hand crop (192x192).", mani.NOMI)
    import viso
    if (M / "viso_68punti.pt").exists():
        converti(viso.ReteViso(False), M / "viso_68punti.pt", viso.LATO, viso.LATO, "VisoNostro",
                 "Finds the 68 face points in the face crop (160x160).", viso.NOMI)
