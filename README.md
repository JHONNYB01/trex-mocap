# T-rex Mocap

**Move in front of your webcam, and a T-rex in Blender moves with you — live.**

T-rex Mocap is a webcam motion-capture system built around three neural networks I trained myself (body, hands, face). A macOS app finds 133 keypoints in every frame, turns them into a 3D skeleton and joint angles, and streams them to a Blender add-on that drives a rigged T-rex.

![The rigged T-rex in Blender](docs/images/walk_pose.png)

- **No suit, no markers:** just a webcam (or an iPhone via Continuity Camera).
- **Three custom networks:** 23 body + foot points, 21 points per hand, 68 face points, trained with PyTorch on COCO-WholeBody.
- **Runs live:** about 35 ms per frame on an Apple-silicon Mac, with Core ML.
- **Retargeting, not copying:** your joint *angles* drive the dinosaur's bones, so its very different proportions still look right.
- **Natural walking:** when you walk, the T-rex switches to a real dinosaur gait at your pace and walks across the floor.

> The app and the Blender panel are in Italian. This guide gives the English meaning of every button you need.

---

## Contents

1. [What's in the repo](#whats-in-the-repo)
2. [Requirements](#requirements)
3. [Quick start (5 steps)](#quick-start-5-steps)
4. [The Blender panel, explained](#the-blender-panel-explained)
5. [Recording an animation](#recording-an-animation)
6. [Tips for accurate tracking](#tips-for-accurate-tracking)
7. [Troubleshooting](#troubleshooting)
8. [How it works](#how-it-works)
9. [Retraining the networks](#retraining-the-networks)
10. [Credits and licences](#credits-and-licences)

---

## What's in the repo

| Folder | What it is |
|---|---|
| `TRexMocap/` + `TRexMocap.xcodeproj` | The macOS app (Swift / SwiftUI). The trained networks are in `TRexMocap/ModelliNostri/`. |
| `Blender/trex_mocap_addon.py` | The Blender add-on that receives the movements and drives the T-rex. |
| `Blender/scena/dinosauro_rig.blend` | The rigged T-rex, ready to use, with its textures in `Blender/scena/textures/`. |
| `Blender/scena/trex_*.py` | Extra Blender scripts: a procedural walk cycle, realistic skin, lighting from a 360° photo, compositing on a video. |
| `ML/` | Training code (`codice/`), trained weights and results (`modelli/`). |
| `Foto360/` | A small iPhone app that shoots a 360° panorama of your room, to light the T-rex like your real space. |
| `Articolo/` | Technical write-ups (English and Italian). |

---

## Requirements

- A **Mac with Apple silicon** (M1 or newer) and **macOS 26** or newer.
- **Xcode** (free from the Mac App Store), to build the app.
- **Blender 5.x** (tested with 5.3), from [blender.org](https://www.blender.org/download/).
- A webcam. The built-in one works; an iPhone via Continuity Camera works too.
- About 2–3 metres of free space in front of the camera, so it can see you from head to toe.

You **don't** need Python or the training data to use the app: the trained networks are already included.

---

## Quick start (5 steps)

### 1. Download the project

```bash
git clone https://github.com/JHONNYB01/trex-mocap.git
```

Or click **Code → Download ZIP** at the top of this page and unzip it.

> The repo is about 300 MB because it includes the trained networks and the T-rex model.

### 2. Build and run the Mac app

1. Open `TRexMocap.xcodeproj` in Xcode.
2. At the top, make sure the target is **TRexMocap** and the destination is **My Mac**.
3. If Xcode complains about signing: click the project → **Signing & Capabilities** → pick your own Apple ID as **Team** (a free account is fine).
4. Press **▶ Run** (or `⌘R`).
5. The first time, macOS asks for **camera access**: click **Allow**.

If you clicked "Don't Allow" by mistake: **System Settings → Privacy & Security → Camera** → turn on **T-rex Mocap**.

### 3. Install the add-on in Blender

1. Open Blender.
2. **Edit → Preferences → Add-ons**.
3. Click the small **arrow (⌄)** in the top-right corner → **Install from Disk…**
4. Choose `Blender/trex_mocap_addon.py` from the repo.
5. Make sure the checkbox next to **T-rex Mocap** is ticked.

### 4. Open the T-rex and connect

1. In Blender, **File → Open** → `Blender/scena/dinosauro_rig.blend`.
2. With the mouse over the 3D view, press **`N`** to open the sidebar, then click the **T-rex** tab.
3. Click **Collega** (*Connect*).

![Blender with the T-rex Mocap panel](docs/images/blender_panel.png)

The panel tells you what's happening:

| Message | Meaning |
|---|---|
| *Collegato, ma l'app non manda niente* | Connected, but the app isn't sending anything yet: check step 5. |
| *…/s – l'app non ti vede tutto* | Receiving, but the app can't see your whole body: step back. |
| *…/s – ricevo i movimenti* | ✅ Receiving movements (the number is messages per second). |

### 5. Calibrate and move

In the app:

1. Under **Webcam**, choose your camera.
2. Under **Chi trova il corpo** (*Who finds the body*), choose **La nostra rete** (*our network*), the custom networks. **Apple Vision** is there for comparison.
3. Make sure **Invia i movimenti** (*Send movements*) is on.
4. Step back until the green skeleton covers you **from head to feet**.
5. Click **Calibra (3 secondi)** (*Calibrate, 3 seconds*). You have 3 seconds to stand straight, arms by your sides, mouth closed, looking at the camera.

That's it: move, and the T-rex moves with you. Open your mouth, turn your head, lean, raise a leg, walk on the spot.

---

## The Blender panel, explained

![The T-rex Mocap panel](docs/images/addon_panel.png)

**Buttons**

| Italian | English | What it does |
|---|---|---|
| Porta | Port | Network port the add-on listens on. Leave it at **9100**. |
| Collega / Scollega | Connect / Disconnect | Start or stop receiving movements from the app. |
| Registra | Record | Record the movement as keyframes, starting from the current frame. |
| Carica registrazione | Load recording | Load a recording saved by the app (`.json`) as an animation. |
| Rimetti in posa di riposo | Reset to rest pose | Put every bone back in its neutral position. |
| Torna al punto di partenza | Back to start | Move the T-rex back to where it started walking. |

**Quanto si muove** (*How much it moves*). Each slider scales one body part: 0 = still, 1 = as much as you, more than 1 = exaggerated.

| Italian | English |
|---|---|
| Bocca chiusa / Bocca aperta (°) | Jaw angle when your mouth is closed / fully open |
| Testa e collo | Head and neck |
| Busto | Torso |
| Giro del corpo | Body turn |
| Zampe | Legs |
| Braccine | Little arms |
| Dita | Fingers |
| Coda | Tail |
| Coda che dondola | Idle tail sway |

**Cammina sul pavimento** (*Walk on the floor*). When on, the T-rex actually moves through the scene as you walk: the supporting foot stays planted and the body travels forward.

- **Lunghezza del passo** (*Stride length*): how far it travels per step.
- **Sterzata** (*Steering*): how much turning your body makes it change direction.

**Biomeccanica** (*Biomechanics*)

| Italian | English | What it does |
|---|---|---|
| Peso e fluidità | Weight and smoothness | Spring-like inertia on every bone: higher = heavier, smoother motion. |
| Respiro | Breathing | Subtle breathing in the chest, neck and head. |
| Camminata naturale | Natural walking | Recognises when you walk and ignores hip and shoulder sway. |
| Passo da T-rex | T-rex step | While walking, how much the legs follow a real T-rex gait instead of copying yours. |
| Giro: ignora sotto (°) | Turn: ignore below (°) | Small body turns below this angle are ignored, so the T-rex doesn't wobble. |

**Se un movimento va al contrario** (*If a movement goes the wrong way*): tick **Inverti** (*Invert*) for head turn, head up/down or body turn.

---

## Recording an animation

There are two ways.

**A. Record live in Blender:** click **Registra** in the panel, move, then click it again (*Ferma la registrazione*, Stop recording). Every bone gets keyframes, and with *Cammina sul pavimento* on, the T-rex's position too. Press `Space` to play it back.

**B. Record in the app:** click **Registra** in the app, move, then **Ferma**. The app saves two files in `~/Desktop/TRexMocap/Registrazioni/`:

- a `.json` file: in Blender, **T-rex tab → Carica registrazione**;
- a `.py` file: in Blender, **Scripting** workspace → open the file → **Run Script**.

Option B also works without Blender running while you record.

---

## Tips for accurate tracking

- **Distance:** 2.5–3 m from the camera, with your whole body in frame, **feet included**, and some space above your head.
- **Camera height:** around your waist if you can. From above, the legs look shorter.
- **Light in front of you,** not behind you: no window at your back.
- **Clothes** that contrast with the background. Very baggy trousers hide the knees.
- **Hands:** from 3 m they're small, so make bigger gestures, palms towards the camera.
- **Calibrate again** whenever you change distance or camera.
- **iPhone as a camera:** it works via Continuity Camera. You can also add it as **Camera laterale** (*side camera*), placed at 90°, 2–3 m away, for better depth.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| The app shows a black image | Camera permission: System Settings → Privacy & Security → Camera → T-rex Mocap. |
| Blender says *l'app non manda niente* | In the app, turn on **Invia i movimenti**. Check the port is 9100 in both. |
| *Non trovo lo scheletro Rig_TRex* | The open file has no T-rex rig: open `Blender/scena/dinosauro_rig.blend`. |
| *Porta occupata* (port busy) when clicking **Collega** | Another Blender is already connected on port 9100: disconnect it, or change the port in both. |
| The T-rex turns the wrong way | Tick the matching **Inverti** box in the panel. |
| The legs go crazy | Step back so your feet are visible, then click **Calibra** again. |
| The T-rex wobbles while you stand still | Raise **Giro: ignora sotto** and **Peso e fluidità**. |
| The T-rex looks grey, without skin | Keep `dinosauro_rig.blend` next to its `textures/` folder (don't move it on its own). |
| The panel isn't in the sidebar | The add-on isn't enabled: Edit → Preferences → Add-ons → tick **T-rex Mocap**. |

---

## How it works

**1. Find the person.** At first the app doesn't know where you are, so it tries 16 crops of the frame and keeps the one where the body network is most confident. Then it tracks you, and only searches again if it loses you (or every 20 frames, as a check).

![How the app finds you: 16 crops](docs/images/crop_search.png)

**2. Three networks find 133 keypoints.** The body network finds 23 points. From the wrists the app crops each hand for the hand network (21 points each). From the head it crops the face for the face network (68 points).

![Keypoints found by the three networks on an unseen photo](ML/modelli/prova_motore_app_v2.png)

Each network is a **ResNet-18 pre-trained on ImageNet** (transfer learning) plus three deconvolution layers that output **one heatmap per joint**. The brightest spot on each heatmap is where the joint is.

| Network | Input | Output |
|---|---|---|
| Body + feet | 3 × 256 × 192 | 23 × 64 × 48 heatmaps |
| Hand | 3 × 192 × 192 | 21 × 48 × 48 heatmaps |
| Face | 3 × 160 × 160 | 68 × 40 × 40 heatmaps |

**3. From 2D to 3D.** The networks see in 2D. Depth comes from how short each bone looks compared with its real length (Taylor's method), normalised to your size in the frame so camera zoom doesn't fool it.

**4. From human to dinosaur.** The app computes joint angles (hip flexion, knee bend, head yaw, jaw opening, finger curl…) and sends them about 60 times a second over UDP to `127.0.0.1:9100` as small JSON messages. The add-on maps each angle to the matching T-rex bone, with a gain, a sign and limits so it never breaks:

| You | T-rex |
|---|---|
| Mouth | Jaw |
| Head | Neck (3 bones) + head, the movement shared across them |
| Torso | Spine (3 bones) |
| Body turn | Pelvis |
| Thighs, knees, feet | Thighs, shins, metatarsals |
| Arms, elbows, fingers | Little arms, forearms, fingers |
| Hip sway | Tail, as a delayed counterweight |

**Results** on photos the networks never saw (one in ten COCO images, held out):

| Part | Correct keypoints |
|---|---|
| Body | 86% (AP 0.74, my own estimate with ground-truth boxes, not the official COCO AP) |
| Feet | 81% |
| Fingers | 89% |
| Face | 99.5% |

The full technical write-up, with every training value, is in [`Articolo/tecnico/index.html`](Articolo/tecnico/index.html).

---

## Retraining the networks

Only needed if you want to train the networks yourself. You need [uv](https://docs.astral.sh/uv/), about 20 GB of free disk space, and a few hours.

```bash
cd ML
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
```

Download the data (about 14 GB: COCO-WholeBody annotations and all COCO photos with people), then prepare it:

```bash
.venv/bin/python -I codice/scarica_tutto.py
.venv/bin/python -I codice/prepara_wholebody.py
```

Train (the number is the time budget in minutes; weights go to `modelli/`):

```bash
.venv/bin/python -I codice/corpo.py addestra --minuti 205
.venv/bin/python -I codice/mani.py addestra --minuti 160
.venv/bin/python -I codice/viso.py addestra --minuti 60
```

Convert them for the app:

```bash
.venv/bin/python -I codice/esporta.py
```

Then rebuild the app in Xcode. On an Apple-silicon Mac the scripts use the GPU (MPS); on a PC with an NVIDIA card they use CUDA.

---

## Credits and licences

- **Training data:** [COCO-WholeBody](https://github.com/jin-s13/COCO-WholeBody) annotations (CC BY 4.0) on [COCO](https://cocodataset.org/) images. The images keep their original Flickr licences.
- **Pre-trained backbone:** ResNet-18 ImageNet weights from [torchvision](https://pytorch.org/vision/).
- **T-rex model and textures:** ["Tyrant King - Tyrannosaurus"](https://sketchfab.com/mschanz/models) by **Marcel Schanz**, from Sketchfab, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: I added a skeleton (rig) with bone weights for animation and adjusted the materials.
- **Code, rig, add-on and trained networks:** by me, released under the [MIT License](LICENSE). The MIT License does **not** cover the T-rex model and textures (CC BY 4.0, Marcel Schanz) or the training data, which keep their own licences above.
