"""Picks the well-annotated people from the COCO annotations and downloads only those photos.

Criteria: person not a "crowd", at least 10 of the 17 keypoints annotated, box large enough
(at least 64x64 pixels). This keeps the dataset small but clean.
Output: dati/coco/immagini/<split>/<id>.jpg and dati/coco/<split>.json (only the chosen people).
"""
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DATI = Path(__file__).resolve().parent.parent / "dati" / "coco"
MAX_IMMAGINI = {"train2017": 11000, "val2017": 1500}


def scegli(split):
    ann = json.load(open(DATI / "annotations" / f"person_keypoints_{split}.json"))
    immagini = {im["id"]: im for im in ann["images"]}
    per_img = {}
    for a in ann["annotations"]:
        x, y, w, h = a["bbox"]
        if a["iscrowd"] or a["num_keypoints"] < 10 or w < 64 or h < 64:
            continue
        per_img.setdefault(a["image_id"], []).append(
            {"bbox": a["bbox"], "keypoints": a["keypoints"], "area": a["area"]})
    ids = sorted(per_img)[: MAX_IMMAGINI[split]]
    scelte = [{"id": i, "file": immagini[i]["file_name"], "url": immagini[i]["coco_url"],
               "larghezza": immagini[i]["width"], "altezza": immagini[i]["height"],
               "persone": per_img[i]} for i in ids]
    json.dump(scelte, open(DATI / f"{split}.json", "w"))
    return scelte


def scarica(voce, cartella):
    dest = cartella / voce["file"]
    if dest.exists() and dest.stat().st_size > 0:
        return True
    try:
        req = urllib.request.Request(voce["url"], headers={"User-Agent": "dataset-download"})
        dest.write_bytes(urllib.request.urlopen(req, timeout=60).read())
        return True
    except Exception:
        return False


def main():
    for split in ("val2017", "train2017"):
        scelte = scegli(split)
        persone = sum(len(s["persone"]) for s in scelte)
        print(f"{split}: {len(scelte)} images, {persone} people", flush=True)
        cartella = DATI / "immagini" / split
        cartella.mkdir(parents=True, exist_ok=True)
        ok = 0
        with ThreadPoolExecutor(24) as ex:
            for i, r in enumerate(ex.map(lambda v: scarica(v, cartella), scelte)):
                ok += r
                if (i + 1) % 1000 == 0:
                    print(f"  {split}: {i + 1}/{len(scelte)}", flush=True)
        print(f"{split}: downloaded {ok}/{len(scelte)}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
