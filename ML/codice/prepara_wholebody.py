"""Prepares the body+feet (23 keypoints) and face (68 keypoints) data from COCO-WholeBody,
only for the photos already downloaded. Test = photos whose id is a multiple of 10 (never seen in training),
the same rule used for the hands.

Output:
  dati/wholebody/corpo23.json  [{file, img, test, persone: [{bbox, area, kpts (23x3)}]}]
  dati/wholebody/viso.json     [{file, img, test, box, kpts (68x3)}]
"""
import json
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
WB = RADICE / "dati" / "wholebody"
IMMAGINI = RADICE / "dati" / "coco" / "immagini" / "train2017"


def main():
    d = json.load(open(WB / "coco_wholebody_train_v1.0.json"))
    presenti = {p.name for p in IMMAGINI.glob("*.jpg")}
    corpo, viso, mani = [], [], []
    for k, im in d.items():
        if im["file_name"] not in presenti:
            continue
        i = int(k)
        test = i % 10 == 0
        persone = []
        for p in im["person"]:
            x, y, w, h = p["bbox"]
            if p["iscrowd"] or p["num_keypoints"] < 10 or w < 64 or h < 64:
                pass
            else:
                piedi = p["foot_kpts"] if p.get("foot_valid") else [0.0] * 18
                persone.append({"bbox": p["bbox"], "area": p["area"], "kpts": p["keypoints"] + piedi})
            # hands (21 keypoints), with the person's elbow and wrist to simulate the app's crop
            for lato, chiave, ig, ip in (("L", "lefthand", 7, 9), ("R", "righthand", 8, 10)):
                if not p.get(f"{chiave}_valid"):
                    continue
                hx, hy, hw, hh = p[f"{chiave}_box"]
                hk = p[f"{chiave}_kpts"]
                if max(hw, hh) < 40 or sum(1 for j in range(21) if hk[3 * j + 2] > 0) < 15:
                    continue
                kk = p["keypoints"]
                braccio = [kk[3 * ig], kk[3 * ig + 1], kk[3 * ig + 2], kk[3 * ip], kk[3 * ip + 1], kk[3 * ip + 2]]
                mani.append({"file": im["file_name"], "img": i, "lato": lato, "box": [hx, hy, hw, hh],
                             "kpts": hk, "test": test, "braccio": braccio})
            if p.get("face_valid"):
                fx, fy, fw, fh = p["face_box"]
                fk = p["face_kpts"]
                visibili = sum(1 for j in range(68) if fk[3 * j + 2] > 0)
                if max(fw, fh) >= 48 and visibili >= 50:
                    viso.append({"file": im["file_name"], "img": i, "test": test,
                                 "box": p["face_box"], "kpts": fk})
        if persone:
            corpo.append({"file": im["file_name"], "img": i, "test": test, "persone": persone})
    json.dump(corpo, open(WB / "corpo23.json", "w"))
    json.dump(viso, open(WB / "viso.json", "w"))
    json.dump(mani, open(WB / "mani.json", "w"))
    print(f"hands: {sum(not m['test'] for m in mani)} in training, {sum(m['test'] for m in mani)} in test")
    n = lambda lista, t: sum(len(c["persone"]) for c in lista if c["test"] == t)
    con_piedi = sum(1 for c in corpo for p in c["persone"] if any(p["kpts"][51 + 3 * j + 2] > 0 for j in range(6)))
    print(f"body+feet: {n(corpo, False)} people in training, {n(corpo, True)} in test "
          f"({con_piedi} with annotated feet)")
    print(f"face: {sum(not v['test'] for v in viso)} in training, {sum(v['test'] for v in viso)} in test")


if __name__ == "__main__":
    main()
