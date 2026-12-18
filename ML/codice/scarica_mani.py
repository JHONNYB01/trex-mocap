"""Takes the well-annotated hands (21 keypoints) from the COCO-WholeBody annotations and downloads the missing photos.

Output: dati/wholebody/mani.json with one entry per hand:
  file, image id, side (L/R), hand box, 21 keypoints (x, y, visible), test (yes/no).
The test set is chosen per PHOTO (10%): no test photo is ever seen in training.
"""
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
WB = RADICE / "dati" / "wholebody"
IMMAGINI = RADICE / "dati" / "coco" / "immagini" / "train2017"
FOTO_IN_PIU = 8000
LATO_MINIMO = 40          # pixels: smaller hands have unreadable fingers


def main():
    # the mirror I use is organized by photo: {id: {file_name, coco_url, ..., person: [...]}}
    d = json.load(open(WB / "coco_wholebody_train_v1.0.json"))
    immagini = {int(k): v for k, v in d.items()}
    persone = [p for v in d.values() for p in v["person"]]
    print(f"annotations: {len(persone)} people, {len(immagini)} photos", flush=True)
    # consistency check against the official COCO annotations (same people, same 17 keypoints)
    uff = {a["id"]: a for a in json.load(open(RADICE / "dati" / "coco" / "annotations" /
                                             "person_keypoints_train2017.json"))["annotations"]}
    prova = [p for p in persone if p["id"] in uff][:5000]
    uguali = sum(p["keypoints"] == uff[p["id"]]["keypoints"] and p["image_id"] == uff[p["id"]]["image_id"]
                 for p in prova)
    print(f"consistency with official COCO: {uguali}/{len(prova)} identical people", flush=True)
    mani = []
    for a in persone:
        for lato, chiave in (("L", "lefthand"), ("R", "righthand")):
            if not a.get(f"{chiave}_valid"):
                continue
            x, y, w, h = a[f"{chiave}_box"]
            k = a[f"{chiave}_kpts"]
            visibili = sum(1 for i in range(21) if k[3 * i + 2] > 0)
            if max(w, h) < LATO_MINIMO or visibili < 15:
                continue
            mani.append({"img": a["image_id"], "lato": lato, "box": [x, y, w, h], "kpts": k})
    print(f"good hands: {len(mani)}", flush=True)
    gia = {p.name for p in IMMAGINI.glob("*.jpg")}
    per_foto = {}
    for m in mani:
        per_foto.setdefault(m["img"], []).append(m)
    nuove = [i for i in per_foto if immagini[i]["file_name"] not in gia]
    nuove.sort(key=lambda i: -len(per_foto[i]))
    da_scaricare = set(nuove[:FOTO_IN_PIU])
    tenute = [i for i in per_foto if immagini[i]["file_name"] in gia or i in da_scaricare]

    def scarica(i):
        im = immagini[i]
        dest = IMMAGINI / im["file_name"]
        if dest.exists() and dest.stat().st_size > 0:
            return True
        try:
            req = urllib.request.Request(im["coco_url"], headers={"User-Agent": "dataset-download"})
            dest.write_bytes(urllib.request.urlopen(req, timeout=60).read())
            return True
        except Exception:
            return False

    ok = 0
    with ThreadPoolExecutor(24) as ex:
        for n, r in enumerate(ex.map(scarica, sorted(da_scaricare))):
            ok += r
            if (n + 1) % 1000 == 0:
                print(f"  photos: {n + 1}/{len(da_scaricare)}", flush=True)
    print(f"new photos downloaded: {ok}/{len(da_scaricare)}", flush=True)

    uscita = []
    for i in tenute:
        if not (IMMAGINI / immagini[i]["file_name"]).exists():
            continue
        for m in per_foto[i]:
            uscita.append({"file": immagini[i]["file_name"], "img": i, "lato": m["lato"],
                           "box": m["box"], "kpts": m["kpts"], "test": i % 10 == 0})
    json.dump(uscita, open(WB / "mani.json", "w"))
    test = sum(u["test"] for u in uscita)
    print(f"HANDS READY: {len(uscita)} (training {len(uscita) - test}, test {test})", flush=True)


if __name__ == "__main__":
    main()
