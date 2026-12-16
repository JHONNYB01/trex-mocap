# T-rex Mocap

Anima il T-rex in Blender con i movimenti del tuo corpo ripresi dalla webcam.

## Pezzi

- `TRexMocap/`: codice dell'app per Mac (Swift), con le mie reti in `ModelliNostri/`.
- `ML/`: addestramento delle reti (PyTorch): `codice/` gli script, `modelli/` i pesi addestrati e i risultati.
- `Blender/scena/`: il T-rex (`dinosauro_rig.blend`), le sue texture in `textures/` e gli script per camminata, pelle, luce e scrivania.
- `Foto360/`: l'app iPhone per i panorami 360°.
- `Articolo/`: le relazioni tecniche (italiano e inglese).

- `TRexMocap.xcodeproj`: l'app per Mac. Aprila con Xcode e premi ▶.
- `Blender/trex_mocap_addon.py`: il componente aggiuntivo per Blender.
- `project.yml`: da qui si rigenera il progetto con `xcodegen generate`.

## Uso

1. **Blender**: apri `Blender/scena/dinosauro_rig.blend` (oppure `Desktop/BLENDER/dinosauro_rig.blend` sul Mac originale). Installa il componente aggiuntivo da Edit → Preferences → Add-ons → freccina in alto a destra → Install from Disk… → `trex_mocap_addon.py`. Poi nella vista 3D premi `N`, apri la scheda **T-rex** e clicca **Collega**.
2. **App**: avviala e autorizza la webcam. Allontanati finché lo scheletro verde copre tutto il corpo, dalla testa ai piedi.
3. Premi **Calibra**. Hai 3 secondi per metterti dritto, con le braccia lungo i fianchi e la bocca chiusa.
4. Muoviti: il T-rex si muove in Blender.
5. Per salvare l'animazione: in Blender clicca **Registra**. Si registra a partire dal fotogramma attuale.

## Cosa muove cosa

| Tu | T-rex |
|---|---|
| Bocca | Mascella |
| Testa (gira, su/giù, inclina) | Collo.1–3 + Testa |
| Busto (avanti, di lato, ruota) | Colonna.1–3 |
| Giri tutto il corpo | Bacino |
| Fianchi e rotazione del busto | Coda, che fa da contrappeso con un leggero ritardo |
| Gambe e ginocchia | Coscia, Stinco; il Metatarso compensa da solo |
| Braccia e gomiti | Braccio, Avambraccio, con movimento ridotto |

Se un movimento va al contrario, nel pannello T-rex c'è **Inverti**. Gli slider regolano quanto si muove ogni parte.

## Su un altro Mac

Servono Xcode, Blender e [uv](https://docs.astral.sh/uv/) (per Python).

```bash
git clone https://github.com/JHONNYB01/trex-mocap.git
cd trex-mocap
```

**App:** apri `TRexMocap.xcodeproj` con Xcode e premi ▶. Se cambi `project.yml`, rigenera il progetto con `xcodegen generate`.

**Ambiente Python per l'addestramento:**

```bash
cd ML
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
```

**Dati (circa 14 GB, non sono nel repo):** il primo script scarica le annotazioni COCO-WholeBody e tutte le foto COCO con persone, il secondo prepara i file per corpo, mani e viso.

```bash
.venv/bin/python -I codice/scarica_tutto.py
.venv/bin/python -I codice/prepara_wholebody.py
```

**Addestramento** (i minuti sono il tempo a disposizione; i pesi finiscono in `modelli/`):

```bash
.venv/bin/python -I codice/corpo.py addestra --minuti 205
.venv/bin/python -I codice/mani.py addestra --minuti 160
.venv/bin/python -I codice/viso.py addestra --minuti 60
```

Poi `codice/esporta.py` converte i pesi per l'app. Su un Mac con più GPU puoi aumentare i minuti o la dimensione del lotto (`lotto` in `addestra`).
