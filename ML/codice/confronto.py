"""Compares the first-version networks (modelli/v1) with the new ones on the SAME test set
(never-seen photos, id a multiple of 10). Writes modelli/confronto.json."""
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import json
from pathlib import Path

import corpo
import mani
import viso

M = corpo.MODELLI

def main():
    ris = {}
    corpo.valuta(pesi=M / "v1" / "corpo_23punti.pt", uscita="v1/corpo_nuovo_test.json")
    # the first hand network worked at 160 px: I evaluate it in a separate process, so the workers also see 160
    import os, subprocess
    subprocess.run([sys.executable, "-I", str(Path(__file__).resolve().parent / "mani.py"), "valuta",
                    "--pesi", str(M / "v1" / "mani_21punti.pt"), "--uscita", "v1/mani_nuovo_test.json"],
                   env={**os.environ, "MANI_LATO": "160"}, check=True)
    viso.valuta(pesi=M / "v1" / "viso_68punti.pt", uscita="v1/viso_nuovo_test.json")
    for nome, chiavi in (("corpo", ["AP_stima (media OKS>0.50..0.95)", "OKS>0.50", "PCK@0.1_totale", "PCK@0.1_piedi"]),
                         ("mani", ["PCK@0.2_totale (punto entro il 20% della grandezza della mano)", "errore_medio_rispetto_alla_mano"]),
                         ("viso", ["PCK@0.1_totale (punto entro il 10% della grandezza del viso)", "errore_medio_rispetto_al_viso"])):
        v1 = json.load(open(M / "v1" / f"{nome}_nuovo_test.json"))
        v2 = json.load(open(M / f"{nome}_risultati.json"))
        ris[nome] = {k: {"prima": round(v1[k], 4), "dopo": round(v2[k], 4)} for k in chiavi if k in v1 and k in v2}
    json.dump(ris, open(M / "confronto.json", "w"), indent=1, ensure_ascii=False)
    print("CONFRONTO", json.dumps(ris, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()