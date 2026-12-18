"""Downloads ALL the COCO train2017 photos that contain people annotated in COCO-WholeBody
(body, hands or face). Skips the ones already present."""
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
WB = RADICE / "dati" / "wholebody"
IMMAGINI = RADICE / "dati" / "coco" / "immagini" / "train2017"


def utile(p):
    return (p.get("num_keypoints", 0) >= 5 or p.get("lefthand_valid") or p.get("righthand_valid")
            or p.get("face_valid") or p.get("foot_valid"))


URL_WB = "https://huggingface.co/hngan/cocowholebody/resolve/main/coco_wholebody_train_v1.0.json"


def main():
    WB.mkdir(parents=True, exist_ok=True)
    IMMAGINI.mkdir(parents=True, exist_ok=True)
    ann = WB / "coco_wholebody_train_v1.0.json"
    if not ann.exists():
        print("downloading the COCO-WholeBody annotations (841 MB)...", flush=True)
        req = urllib.request.Request(URL_WB, headers={"User-Agent": "dataset-download"})
        with urllib.request.urlopen(req, timeout=120) as r, open(ann.with_suffix(".part"), "wb") as f:
            while blocco := r.read(1 << 20):
                f.write(blocco)
        ann.with_suffix(".part").rename(ann)
    d = json.load(open(ann))
    foto = [v for v in d.values() if any(utile(p) and not p.get("iscrowd") for p in v["person"])]
    gia = {p.name for p in IMMAGINI.glob("*.jpg")}
    nuove = [v for v in foto if v["file_name"] not in gia]
    print(f"photos with people: {len(foto)}, already present: {len(foto) - len(nuove)}, to download: {len(nuove)}", flush=True)

    def scarica(v):
        dest = IMMAGINI / v["file_name"]
        for _ in range(3):
            try:
                req = urllib.request.Request(v["coco_url"], headers={"User-Agent": "dataset-download"})
                dati = urllib.request.urlopen(req, timeout=60).read()
                if len(dati) > 1000:
                    tmp = dest.with_suffix(".part")
                    tmp.write_bytes(dati)
                    tmp.rename(dest)
                    return True
            except Exception:
                pass
        return False

    ok = 0
    with ThreadPoolExecutor(24) as ex:
        for n, r in enumerate(ex.map(scarica, nuove)):
            ok += r
            if (n + 1) % 2000 == 0:
                print(f"  photos: {n + 1}/{len(nuove)}", flush=True)
    print(f"DOWNLOADED: {ok}/{len(nuove)}", flush=True)


if __name__ == "__main__":
    main()
