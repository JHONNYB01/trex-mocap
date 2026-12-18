# Blender add-on for T-rex Mocap.
# Receives movements from the Mac app and moves the Rig_TRex skeleton.
#
# Install: Edit -> Preferences -> Add-ons -> small arrow at the top right
#   -> Install from Disk... -> choose this file -> enable it.
# Use: in the 3D view press N -> "T-rex" tab -> Connect.

bl_info = {
    "name": "T-rex Mocap",
    "author": "T-rex Mocap",
    "version": (0, 2, 0),
    "blender": (4, 2, 0),
    "location": "3D View > Sidebar (N) > T-rex",
    "description": "Animates the T-rex with body movements captured by the webcam",
    "category": "Animation",
}

import bpy
import json
import math
import socket
import time
from mathutils import Euler, Matrix, Vector

NOME_RIG = "Rig_TRex"

# how much of the head movement goes to each neck bone (sum = 1)
COLLO = [("Collo.1", 0.20), ("Collo.2", 0.25), ("Collo.3", 0.25), ("Testa", 0.30)]
COLONNA = ["Colonna.1", "Colonna.2", "Colonna.3"]
CODA = [f"Coda.{i}" for i in range(1, 10)]

# Rotation directions in the skeleton (measured):
#   +X: neck/head/spine down, jaw opens, tail up, thigh/arm backwards,
#       shin bends more
#   +Z: the bone tip moves towards the dinosaur's RIGHT

STATO = {
    "sock": None, "ultimo": None, "ok": False, "ricevuti": 0, "al_secondo": 0,
    "conta_t0": 0.0, "t_prec": None,
    "reg": False, "reg_t0": 0.0, "reg_inizio": 1, "reg_ultimo": None,
    "coda_z": [0.0] * 9, "coda_x": [0.0] * 9,
}


def _lim(x, lo, hi):
    return max(lo, min(hi, x))


def calcola_posa(v, s, dt, t, stato):
    """From body values (degrees) to bone angles (degrees, X Y Z).
    v: dict of values, s: settings, dt: seconds since the last tick."""
    g = lambda k: float(v.get(k, 0.0))
    posa = {}

    def metti(osso, x=0.0, y=0.0, z=0.0):
        px, py, pz = posa.get(osso, (0.0, 0.0, 0.0))
        posa[osso] = (px + x, py + y, pz + z)

    # mouth: the model is sculpted with the mouth open, so to close it
    # the jaw goes up (negative X); jaw 0 = closed, 1 = fully open
    j = _lim(g("jaw"), 0, 1)
    if j < 0.04:   # almost closed = fully closed
        j = 0.0
    metti("Mascella", x=s.bocca_chiusa + j * (s.bocca_max - s.bocca_chiusa))

    # ---- walking: detected from the legs alternating forwards/backwards
    for k, d in (("energia", 0.0), ("diff_prec", None), ("yaw", 0.0),
                 ("sway_lento", None), ("cammino", 0.0)):
        stato.setdefault(k, d)
    nat = getattr(s, "camminata_naturale", True)
    diff_grezzo = g("hipFlexL") - g("hipFlexR")   # + = left forward
    # first remove jitter (above ~2 Hz), otherwise noise looks like a step
    if stato["diff_prec"] is None:
        stato["diff_prec"] = diff_grezzo
    diff = stato["diff_prec"] + (diff_grezzo - stato["diff_prec"]) * (1.0 - math.exp(-max(dt, 0.0) / 0.08))
    vel = min(abs(diff - stato["diff_prec"]) / dt, 400.0) if dt > 0 else 0.0
    stato["diff_prec"] = diff
    stato["energia"] += (vel - stato["energia"]) * (1.0 - math.exp(-max(dt, 0.0) * 1.5))
    # below 20°/s you are standing still, above 60°/s you are walking
    w = _lim((stato["energia"] - 20.0) / 40.0, 0.0, 1.0) if nat else 0.0
    stato["cammino"] = w

    # body turn: with only a webcam the hip line swings a lot while
    # you walk. A dead zone ignores small rotations and a slow filter makes
    # the T-rex turn only if you really turn and stay turned.
    yaw = g("bodyYaw")
    if nat:
        zm = s.giro_zona_morta + 20.0 * w
        m = abs(yaw)
        # below zm nothing; from zm to 2*zm ramps up to the real angle; beyond, full angle
        m = 0.0 if m < zm else (2.0 * (m - zm) if m < 2.0 * zm else m)
        yaw = math.copysign(m, yaw)
        tc = 0.35 + 0.9 * w
        stato["yaw"] += (yaw - stato["yaw"]) * (1.0 - math.exp(-max(dt, 0.0) / tc))
        yaw = stato["yaw"]
    # hip shift: only counts relative to where you usually are,
    # so crossing the room doesn't make the tail swerve
    sway = g("sway")
    if nat:
        if stato["sway_lento"] is None:
            stato["sway_lento"] = sway
        stato["sway_lento"] += (sway - stato["sway_lento"]) * (1.0 - math.exp(-max(dt, 0.0) / 1.5))
        sway = sway - stato["sway_lento"]
    # while walking the shoulders rotate to balance the arms: it's not a torso turn
    twist = g("torsoTwist") * (1.0 - 0.75 * w)
    # rhythm of your steps -> phase of the T-rex walk cycle
    fase, falcata = _segui_passo(stato, diff, dt)
    wp = w * getattr(s, "passo_trex", 1.0)        # how much the T-rex step counts

    # head and neck: the movement is split over the 4 bones
    gira = g("headYaw") * s.testa * (-1 if s.inv_testa_gira else 1)
    su = g("headPitch") * s.testa * (-1 if s.inv_testa_su else 1)
    incl = g("headRoll") * s.testa
    for osso, quota in COLLO:
        metti(osso, x=_lim(su * quota, -30, 30), z=_lim(-gira * quota, -35, 35))
    metti("Testa", y=_lim(incl * 0.6, -25, 25))

    # torso -> spine, body turn -> pelvis
    for osso in COLONNA:
        metti(osso,
              x=_lim(g("torsoPitch") * s.busto / 3, -15, 15),
              y=_lim(g("torsoSide") * s.busto / 3, -12, 12),
              z=_lim(-twist * s.busto / 3, -15, 15))
    giro = yaw * s.corpo * (-1 if s.inv_corpo else 1)
    stato["giro"] = giro
    if getattr(s, "sul_piano", False):
        # while walking on the floor the body turn is used for steering:
        # the pelvis shows only part of it
        giro_bacino = giro * (1.0 - 0.7 * w)
    else:
        giro_bacino = giro
    metti("Bacino", z=_lim(-giro_bacino, -90, 90))

    # bird-like stabilised head: if the torso bends, the neck
    # compensates part of it, so the gaze stays forward
    piega_busto = _lim(g("torsoPitch") * s.busto, -45, 45)
    metti("Collo.1", x=-0.25 * piega_busto)
    metti("Collo.3", x=-0.15 * piega_busto)

    # standing still: if you lift a leg the weight goes onto the other; pelvis and back
    # lean towards the supporting leg (+ = weight on the left)
    peso = _lim((g("kneeR") - g("kneeL")) / 60.0, -1.0, 1.0) * (1.0 - w)
    metti("Bacino", y=4.0 * peso)
    for osso in COLONNA:
        metti(osso, y=-1.5 * peso)

    # breathing: the chest rises and falls, head and neck compensate
    if getattr(s, "respiro", True):
        r = (1 - math.cos(2 * math.pi * t / 2.6)) / 2 * (1.0 - 0.5 * w)
        metti("Colonna.3", x=-1.2 * r)
        metti("Collo.1", x=0.7 * r)
        metti("Testa", x=-0.6 * r)

    # legs (the dinosaur's left is your left)
    for lato, segno in (("L", 1.0), ("R", -1.0)):
        avanti = g("hipFlex" + lato) * s.gambe
        # when walking, the leg moving forward towards the webcam seems to "open":
        # sideways opening counts less
        apre = g("hipAbd" + lato) * s.gambe * (1.0 - 0.6 * w)
        ginocchio = max(0.0, g("knee" + lato)) * s.gambe
        metti("Coscia." + lato, x=_lim(-avanti, -70, 50), z=_lim(-segno * apre, -30, 30))
        metti("Stinco." + lato, x=_lim(ginocchio, -10, 90))
        # dinosaur foot: when the knee bends, the metatarsus compensates
        metti("Metatarso." + lato, x=_lim(-0.7 * ginocchio, -70, 10))
        # foot (our network, big toe and heel): toes up/down relative to the neutral pose
        metti("Metatarso." + lato, x=_lim(g("piede" + lato) * 0.6 * s.gambe, -30, 30))

        b_av = g("shFlex" + lato) * s.braccia
        b_ap = g("shAbd" + lato) * s.braccia
        gomito = max(0.0, g("elbow" + lato)) * s.braccia
        metti("Braccio." + lato, x=_lim(-b_av, -60, 60), z=_lim(-segno * b_ap, -40, 40))
        metti("Avambraccio." + lato, x=_lim(-gomito, -80, 10))
        # hand fingers: +X closes the claw
        metti("DitoMano.1." + lato, x=_lim(g("dita1" + lato), 0, 1) * 70 * s.mani)
        metti("DitoMano.2." + lato, x=_lim(g("dita2" + lato), 0, 1) * 70 * s.mani)

    # tail: acts as a counterweight and follows with a little delay, like a wave
    bersaglio_z = s.coda * (sway * 80.0 + twist * 0.6 + giro * 0.3 - 6.0 * peso)
    # if the torso goes forward the tail rises to balance
    bersaglio_x = s.coda * piega_busto * 0.5
    a = 1.0 - math.exp(-max(dt, 0.0) * 8.0)
    cz, cx = stato["coda_z"], stato["coda_x"]
    for i in range(len(CODA)):
        prima_z = bersaglio_z if i == 0 else cz[i - 1]
        prima_x = bersaglio_x if i == 0 else cx[i - 1]
        cz[i] += (prima_z - cz[i]) * a
        cx[i] += (prima_x - cx[i]) * a
    for i, osso in enumerate(CODA):
        z = cz[i] * 1.5 / len(CODA)
        if s.coda_viva:   # slight sway even when standing still
            z += 2.0 * math.sin(2 * math.pi * 0.3 * t - i * 0.45)
        metti(osso, x=_lim(cx[i] * 1.5 / len(CODA), -12, 12), z=_lim(z, -15, 15))

    # T-rex step: while walking the legs follow the dinosaur's cycle
    # (at your rhythm and with your amplitude) instead of copying human legs;
    # pelvis, back, neck, tail and little arms add their own movement
    if wp > 0.001:
        for osso, (gx, gy, gz) in passo_trex(fase, falcata).items():
            px, py, pz = posa.get(osso, (0.0, 0.0, 0.0))
            if osso.startswith(("Coscia", "Stinco", "Metatarso")):
                posa[osso] = (px + (gx - px) * wp, py + (gy - py) * wp, pz + (gz - pz) * wp)
            else:
                posa[osso] = (px + gx * wp, py + gy * wp, pz + gz * wp)

    return molle(posa, s, dt, stato)


# ------------------------------------------------------------- biomechanics
TAU = 2 * math.pi


def _onda(fase, ritardo=0.0):
    return math.cos(TAU * (fase - ritardo))


def _liscio(x):
    x = _lim(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _segui_passo(stato, diff, dt):
    """Follows the rhythm of the steps with an oscillator that locks onto your legs.
    diff = left thigh - right thigh (degrees, already filtered). Phase 0 = left fully forward.
    Returns (phase 0..1, stride)."""
    for k, d in (("p_fase", 0.0), ("p_freq", 0.8), ("p_amp", 0.0), ("p_d", None),
                 ("p_vel", 0.0), ("p_ultimo_su", None), ("p_t", 0.0)):
        stato.setdefault(k, d)
    if dt <= 0:
        stato["p_d"] = diff
        return stato["p_fase"], 0.0
    dt = min(dt, 0.1)
    stato["p_t"] += dt
    prec = diff if stato["p_d"] is None else stato["p_d"]
    stato["p_d"] = diff
    stato["p_vel"] += ((diff - prec) / dt - stato["p_vel"]) * (1.0 - math.exp(-dt / 0.06))
    # frequency: time between two upward zero crossings
    if prec < 0 <= diff:
        if stato["p_ultimo_su"] is not None:
            periodo = stato["p_t"] - stato["p_ultimo_su"]
            if 0.6 < periodo < 2.5:
                stato["p_freq"] += (1.0 / periodo - stato["p_freq"]) * 0.5
        stato["p_ultimo_su"] = stato["p_t"]
    om = TAU * stato["p_freq"]
    # measured phase: diff = A cos(phase) -> velocity = -A om sin(phase)
    # + the delay of the anti-jitter filter on diff (0.08 s), so the T-rex doesn't lag behind
    misura = (math.atan2(-stato["p_vel"] / om, diff) + math.atan(om * 0.08)) / TAU
    amp = math.hypot(diff, stato["p_vel"] / om)
    stato["p_amp"] += (amp - stato["p_amp"]) * (1.0 - math.exp(-dt / 0.5))
    # the oscillator advances by itself (continuous motion) and corrects towards the measurement
    stato["p_fase"] = (stato["p_fase"] + stato["p_freq"] * dt) % 1.0
    err = (misura - stato["p_fase"] + 0.5) % 1.0 - 0.5
    stato["p_fase"] = (stato["p_fase"] + err * (1.0 - math.exp(-dt / 0.25))) % 1.0
    return stato["p_fase"], _lim(stato["p_amp"] / 40.0, 0.4, 1.3)


def _zampa(f, falcata):
    """Angles of one leg (as in scena/trex_camminata.py). f = 0: foot on the ground in front."""
    f %= 1.0
    if f < 0.6:      # stance: the thigh moves back slowly, pushing
        coscia = -24 + 46 * (f / 0.6)
    else:            # swing: comes forward quickly
        coscia = 22 - 46 * _liscio((f - 0.6) / 0.4)
    coscia *= falcata
    volo = math.sin(math.pi * (f - 0.6) / 0.4) if f >= 0.6 else 0.0
    appoggio = math.sin(math.pi * f / 0.6) if f < 0.6 else 0.0
    stinco = 12 + 48 * volo * falcata + 6 * appoggio
    spinta = _liscio((f - 0.45) / 0.15) * (1 - _liscio((f - 0.6) / 0.1)) if f < 0.7 else 0.0
    metatarso = -0.75 * stinco + 20 * spinta - 10 * volo
    return coscia, stinco, metatarso, volo


def passo_trex(fase, falcata):
    """One instant of the T-rex walk cycle (degrees). Legs absolute, the rest is additive."""
    rot = {}

    def metti(osso, x=0.0, y=0.0, z=0.0):
        a = rot.get(osso, (0.0, 0.0, 0.0))
        rot[osso] = (a[0] + x, a[1] + y, a[2] + z)

    giu = (1 - _onda(fase * 2, 0.08)) / 2         # the pelvis drops at each footfall
    peso = _onda(fase, 0.25)                      # + = weight on the left leg
    for lato, sfasa, segno in (("L", 0.0, 1.0), ("R", 0.5, -1.0)):
        f = fase + sfasa
        coscia, stinco, metatarso, volo = _zampa(f, falcata)
        metti("Coscia." + lato, x=coscia, z=-segno * 2 * volo)
        metti("Stinco." + lato, x=stinco)
        metti("Metatarso." + lato, x=metatarso)
        metti("Braccio." + lato, x=-6 * _onda(f), z=-segno * 2 * _onda(f, 0.2))
        metti("Avambraccio." + lato, x=-4 * _onda(f, 0.1))
    metti("Bacino", x=-2 * giu, y=3.5 * peso, z=4.5 * _onda(fase))
    # back: S-shaped wave rising towards the neck
    for i, osso in enumerate(COLONNA):
        rit = 0.07 * (i + 1)
        metti(osso, x=0.9 * giu * (1 - 0.3 * i) - 0.6 * _onda(fase * 2, 0.1 + rit),
              y=-1.3 * peso + 0.6 * _onda(fase, rit + 0.1),
              z=-(1.6 + 0.4 * i) * _onda(fase, rit) * (-1 if i == 1 else 1))
    # neck and head compensate: the head stays almost still
    metti("Collo.1", x=1.5 * giu, z=-1.2 * _onda(fase, 0.1))
    metti("Collo.2", x=1.0 * giu, z=-1.0 * _onda(fase, 0.15))
    metti("Collo.3", x=-1.0 * giu, z=-0.8 * _onda(fase, 0.2))
    metti("Testa", x=-2.0 * giu, z=0.6 * _onda(fase, 0.3))
    # tail: counterweight, wave growing towards the tip
    for i, osso in enumerate(CODA, start=1):
        rit = 0.055 * i
        frusta = 1 + 0.6 * max(0, i - 6)
        metti(osso, x=-1.2 * _onda(fase * 2, 0.1 + rit) + 0.4,
              y=0.6 * _onda(fase, rit + 0.1),
              z=-(1.5 + 0.35 * i) * _onda(fase, rit) * frusta * 0.8)
    return rot


# Each body part has its own weight: frequency (Hz, lower = heavier and slower)
# and damping (1 = stops without bouncing, less than 1 = a small bounce).
MOLLE = (("Mascella", 9.0, 1.0), ("Testa", 4.5, 0.8), ("Collo", 3.5, 0.85),
         ("Colonna", 2.6, 0.9), ("Bacino", 2.2, 0.95),
         ("Coscia", 5.0, 0.9), ("Stinco", 5.5, 0.9), ("Metatarso", 6.0, 0.9),
         ("Braccio", 3.5, 0.55), ("Avambraccio", 3.5, 0.5), ("DitoMano", 6.0, 0.7),
         ("Coda", 2.4, 0.6))


def _molla_di(osso):
    for prefisso, f, z in MOLLE:
        if osso.startswith(prefisso):
            return f, z
    return 5.0, 0.9


def molle(posa, s, dt, stato):
    """Bones don't jump straight to the pose: they get there like masses on a spring,
    with inertia and (for tail and little arms) a small bounce."""
    fl = getattr(s, "fluidita", 1.0)
    if fl <= 0.01:
        return posa
    m = stato.setdefault("molle", {})
    if dt <= 0:
        for osso, p in posa.items():
            m[osso] = [list(p), [0.0, 0.0, 0.0]]
        return posa
    dt = min(dt, 0.1)
    passi = max(1, int(math.ceil(dt * 240)))
    h = dt / passi
    fuori = {}
    for osso, bers in posa.items():
        if osso not in m:
            m[osso] = [list(bers), [0.0, 0.0, 0.0]]
        x, v = m[osso]
        f, z = _molla_di(osso)
        om = TAU * f / fl
        for _ in range(passi):
            for a in range(3):
                acc = om * om * (bers[a] - x[a]) - 2 * z * om * v[a]
                v[a] += acc * h
                x[a] += v[a] * h
        fuori[osso] = (x[0], x[1], x[2])
    return fuori


def sblocca_mascella(rig, s):
    """The jaw limit started at 0: we lower it so the mouth can close."""
    pb = rig.pose.bones.get("Mascella")
    if pb is None:
        return
    for c in pb.constraints:
        if c.type == 'LIMIT_ROTATION':
            c.min_x = min(c.min_x, math.radians(s.bocca_chiusa - 5))


def applica_posa(rig, posa):
    for osso, (x, y, z) in posa.items():
        pb = rig.pose.bones.get(osso)
        if pb is None:
            continue
        pb.rotation_mode = 'XYZ'
        pb.rotation_euler = (math.radians(x), math.radians(y), math.radians(z))


def ossa_mosse():
    nomi = ["Mascella", "Bacino"] + [o for o, _ in COLLO] + COLONNA + CODA
    for lato in "LR":
        nomi += [f"Coscia.{lato}", f"Stinco.{lato}", f"Metatarso.{lato}",
                 f"Braccio.{lato}", f"Avambraccio.{lato}",
                 f"DitoMano.1.{lato}", f"DitoMano.2.{lato}"]
    return nomi


def leggi_pacchetti():
    sock = STATO["sock"]
    if sock is None:
        return
    for _ in range(500):
        try:
            dati, _ = sock.recvfrom(65535)
        except (BlockingIOError, InterruptedError):
            break
        except OSError:
            break
        try:
            p = json.loads(dati.decode("utf-8"))
        except ValueError:
            continue
        STATO["ultimo"] = p.get("v", {})
        STATO["ok"] = bool(p.get("ok", False))
        STATO["ricevuti"] += 1


# ------------------------------------------------------------- on the floor
# Chain of each leg, from the root to the tip of the middle toe.
def _catena(lato):
    return ["Radice", "Bacino", f"Coscia.{lato}", f"Stinco.{lato}", f"Metatarso.{lato}",
            f"Dito.3.{lato}", f"Dito.3.2.{lato}", f"Dito.3.3.{lato}"]


# points that can touch the ground: base of the toes (end of the metatarsus) and toe tip
_APPOGGI = ("Metatarso.", "Dito.3.", "Dito.3.3.")


def piedi(rig, posa=None, riposo=False):
    """Where the contact points of each foot are, in skeleton space.
    Forward kinematics: rotations from `posa` (degrees) for the bones we move,
    the current pose for the others; riposo=True uses the rest skeleton."""
    posa = posa or {}
    ossa, pbs = rig.data.bones, rig.pose.bones
    fuori = {}
    for lato in "LR":
        M, prec, punti = Matrix.Identity(4), None, []
        for nome in _catena(lato):
            b, pb = ossa.get(nome), pbs.get(nome)
            if b is None or pb is None:
                break
            locale = b.matrix_local if prec is None else prec.matrix_local.inverted() @ b.matrix_local
            if riposo:
                base = Matrix.Identity(4)
            elif nome in posa:
                base = Matrix.Translation(pb.location) @ \
                    Euler([math.radians(a) for a in posa[nome]], 'XYZ').to_matrix().to_4x4()
            else:
                base = pb.matrix_basis
            M = M @ locale @ base
            if nome.startswith(_APPOGGI):
                punti.append(M @ Vector((0.0, b.length, 0.0)))
            prec = b
        fuori[lato] = punti
    return fuori


def _piu_basso(punti):
    return min(punti, key=lambda p: p.z) if punti else None


def cammina_sul_piano(rig, posa, dt, stato, s):
    """Moves the T-rex on the floor: the supporting foot stays planted on the ground
    and the body advances by as much as that foot slides backwards; turning the body
    while walking steers; the lowest foot always touches the floor."""
    if "suolo" not in stato:
        bassi = [_piu_basso(p) for p in piedi(rig, riposo=True).values()]
        bassi = [p.z for p in bassi if p is not None]
        stato["suolo"] = min(bassi) if bassi else 0.0
        stato["quota"] = 0.0
        stato["pied_app"] = None
        stato["pied_pos"] = None
        stato.setdefault("partenza", (rig.location.copy(), rig.rotation_euler.copy()))
    if dt <= 0:
        return
    dt = min(dt, 0.1)
    tutti = piedi(rig, posa)
    if not tutti.get("L") or not tutti.get("R"):
        return
    # for height the lowest point of the foot counts (base or toe tip);
    # for advancing always the same point, the base of the toes, otherwise it would jump
    pts = {l: _piu_basso(p) for l, p in tutti.items()}
    base = {l: p[0] for l, p in tutti.items()}

    # supporting foot: the lowest one, but it only switches if the other is 1 cm lower
    app = stato["pied_app"]
    altro = {"L": "R", "R": "L"}
    if app is None or pts[altro[app]].z < pts[app].z - 0.01:
        nuovo = "L" if pts["L"].z <= pts["R"].z else "R"
        if nuovo != app:
            stato["pied_app"], stato["pied_pos"] = nuovo, None
            app = nuovo
    p = pts[app]

    # height: the supporting foot stands on the floor (the body drops if you bend the legs)
    bersaglio = stato["suolo"] - p.z
    stato["quota"] += (bersaglio - stato["quota"]) * (1.0 - math.exp(-dt / 0.05))

    # forward: how much the supporting foot has slid in skeleton space
    w = stato.get("cammino", 0.0)
    attivo = _liscio((w - 0.2) / 0.5)          # when standing still small jitters don't move it
    mossa = Vector((0.0, 0.0))
    b = base[app]
    if stato["pied_pos"] is not None:
        d = b.xy - stato["pied_pos"]
        if d.length < 0.05:                    # weird jumps: ignore them
            mossa = -d * attivo * getattr(s, "passo_lungo", 1.0)
    stato["pied_pos"] = b.xy.copy()

    # steering: while walking, rotating the body changes direction
    sterzo = math.radians(_lim(stato.get("giro", 0.0), -60, 60)) * getattr(s, "sterzo", 1.0) * w
    rig.rotation_euler.z += sterzo * dt

    # from skeleton space to the world (only on the plane)
    rz = rig.rotation_euler.z
    c, sn = math.cos(rz), math.sin(rz)
    sc = rig.scale.x
    rig.location.x += (c * mossa.x - sn * mossa.y) * sc
    rig.location.y += (sn * mossa.x + c * mossa.y) * sc
    rig.location.z = stato["partenza"][0].z + stato["quota"] * rig.scale.z


def giro(ora=None):
    """One tick: reads the packets, moves the skeleton, records if needed."""
    ora = time.time() if ora is None else ora
    scena = bpy.context.scene
    s = scena.trex_mocap
    leggi_pacchetti()

    if ora - STATO["conta_t0"] >= 1.0:
        STATO["al_secondo"] = STATO["ricevuti"]
        STATO["ricevuti"] = 0
        STATO["conta_t0"] = ora

    rig = bpy.data.objects.get(NOME_RIG)
    v = STATO["ultimo"]
    dt = 0.0 if STATO["t_prec"] is None else ora - STATO["t_prec"]
    STATO["t_prec"] = ora
    if rig is not None and v is not None:
        posa = calcola_posa(v, s, dt, ora, STATO)
        applica_posa(rig, posa)
        if s.sul_piano:
            cammina_sul_piano(rig, posa, dt, STATO, s)
        if STATO["reg"]:
            fps = scena.render.fps / scena.render.fps_base
            frame = STATO["reg_inizio"] + int((ora - STATO["reg_t0"]) * fps + 1e-6)
            if frame != STATO["reg_ultimo"]:
                for osso in posa:
                    pb = rig.pose.bones.get(osso)
                    if pb is not None:
                        pb.keyframe_insert("rotation_euler", frame=frame, group=osso)
                if s.sul_piano:   # also where it is and where it's facing
                    rig.keyframe_insert("location", frame=frame)
                    rig.keyframe_insert("rotation_euler", frame=frame)
                STATO["reg_ultimo"] = frame
                if frame > scena.frame_end:
                    scena.frame_end = frame
    return 1.0 / 60.0


def _timer():
    try:
        return giro()
    except Exception as e:   # don't block Blender if something goes wrong
        print("T-rex Mocap:", e)
        return 0.1


def _ridisegna():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == 'VIEW_3D':
                a.tag_redraw()
    return 0.5 if STATO["sock"] is not None else None


# ------------------------------------------------------------------ interface

class TrexMocapImpostazioni(bpy.types.PropertyGroup):
    porta: bpy.props.IntProperty(name="Port", default=9100, min=1024, max=65535)
    bocca_chiusa: bpy.props.FloatProperty(name="Jaw closed (°)", default=-25, min=-40, max=0,
                                          description="Jaw angle with the mouth closed (the model is sculpted open)")
    bocca_max: bpy.props.FloatProperty(name="Jaw open (°)", default=30, min=0, max=60,
                                       description="Jaw angle with the mouth fully open (0 = as sculpted)")
    mani: bpy.props.FloatProperty(name="Fingers", default=1.0, min=0, max=2)
    testa: bpy.props.FloatProperty(name="Head and neck", default=1.0, min=0, max=3)
    busto: bpy.props.FloatProperty(name="Torso", default=0.6, min=0, max=3)
    corpo: bpy.props.FloatProperty(name="Body turn", default=1.0, min=0, max=3)
    gambe: bpy.props.FloatProperty(name="Legs", default=0.8, min=0, max=3)
    braccia: bpy.props.FloatProperty(name="Little arms", default=0.6, min=0, max=3)
    coda: bpy.props.FloatProperty(name="Tail", default=1.0, min=0, max=3)
    coda_viva: bpy.props.BoolProperty(name="Idle tail sway", default=True)
    camminata_naturale: bpy.props.BoolProperty(
        name="Natural walking", default=True,
        description="When you walk, ignores hip swings and shoulder sway "
                    "and adds the dinosaur step")
    giro_zona_morta: bpy.props.FloatProperty(
        name="Turn: ignore below (°)", default=12, min=0, max=45,
        description="Body rotations smaller than this don't make the T-rex turn")
    fluidita: bpy.props.FloatProperty(
        name="Weight and smoothness", default=1.0, min=0, max=3,
        description="Bone inertia: higher = softer, heavier movements, 0 = none")
    passo_trex: bpy.props.FloatProperty(
        name="T-rex step", default=1.0, min=0, max=1,
        description="When you walk, the legs follow the dinosaur's cycle at your rhythm "
                    "(0 = they copy your legs)")
    respiro: bpy.props.BoolProperty(name="Breathing", default=True)
    sul_piano: bpy.props.BoolProperty(
        name="Walk on the floor", default=True,
        description="When you alternate your legs the T-rex moves forward, feet staying on the ground; "
                    "rotating your body while walking changes direction")
    passo_lungo: bpy.props.FloatProperty(
        name="Stride length", default=1.0, min=0, max=3,
        description="1 = the body advances exactly as much as the planted foot (no sliding)")
    sterzo: bpy.props.FloatProperty(
        name="Steering", default=1.0, min=0, max=3,
        description="How quickly it changes direction when you rotate your body while walking")
    inv_testa_gira: bpy.props.BoolProperty(name="Invert: head turn", default=False)
    inv_testa_su: bpy.props.BoolProperty(name="Invert: head up/down", default=False)
    inv_corpo: bpy.props.BoolProperty(name="Invert: body turn", default=False)


class TREX_OT_collega(bpy.types.Operator):
    bl_idname = "trex_mocap.collega"
    bl_label = "Connect"
    bl_description = "Start receiving movements from the app"

    def execute(self, context):
        if STATO["sock"] is not None:
            return {'FINISHED'}
        if bpy.data.objects.get(NOME_RIG) is None:
            self.report({'ERROR'}, f"Can't find the rig {NOME_RIG}")
            return {'CANCELLED'}
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", context.scene.trex_mocap.porta))
            sock.setblocking(False)
        except OSError as e:
            self.report({'ERROR'}, f"Port busy or invalid: {e}")
            return {'CANCELLED'}
        STATO["sock"] = sock
        STATO["t_prec"] = None
        STATO.update(energia=0.0, diff_prec=None, yaw=0.0, sway_lento=None, cammino=0.0)
        for k in [k for k in STATO if k in ("molle", "suolo", "partenza", "quota", "giro")
                  or k.startswith(("p_", "pied_"))]:
            del STATO[k]
        sblocca_mascella(bpy.data.objects[NOME_RIG], context.scene.trex_mocap)
        if not bpy.app.timers.is_registered(_timer):
            bpy.app.timers.register(_timer, persistent=True)
        bpy.app.timers.register(_ridisegna)
        return {'FINISHED'}


class TREX_OT_scollega(bpy.types.Operator):
    bl_idname = "trex_mocap.scollega"
    bl_label = "Disconnect"

    def execute(self, context):
        ferma_tutto()
        return {'FINISHED'}


class TREX_OT_registra(bpy.types.Operator):
    bl_idname = "trex_mocap.registra"
    bl_label = "Record"
    bl_description = "Save the movements as keyframes, starting from the current frame"

    def execute(self, context):
        if STATO["reg"]:
            STATO["reg"] = False
            self.report({'INFO'}, "Recording stopped")
        else:
            STATO["reg"] = True
            STATO["reg_t0"] = time.time()
            STATO["reg_inizio"] = context.scene.frame_current
            STATO["reg_ultimo"] = None
        return {'FINISHED'}


def _valori_a(fotogrammi, t, i):
    """Values at time t (interpolated between two frames). i: index to start searching from."""
    while i + 1 < len(fotogrammi) and fotogrammi[i + 1]["t"] <= t:
        i += 1
    a = fotogrammi[i]
    if i + 1 >= len(fotogrammi) or t <= a["t"]:
        return dict(a["v"]), i
    b = fotogrammi[i + 1]
    k = (t - a["t"]) / max(b["t"] - a["t"], 1e-6)
    v = {}
    for nome in set(a["v"]) | set(b["v"]):
        va, vb = a["v"].get(nome, b["v"].get(nome, 0.0)), b["v"].get(nome, a["v"].get(nome, 0.0))
        v[nome] = va + (vb - va) * k
    return v, i


def carica_clip(dati, scena, rig):
    """Turns a recording from the app into keyframes. Returns how many frames."""
    fotogrammi = [f for f in dati.get("fotogrammi", []) if f.get("v")]
    if not fotogrammi:
        return 0
    s = scena.trex_mocap
    sblocca_mascella(rig, s)
    fps = scena.render.fps / scena.render.fps_base
    inizio = scena.frame_current
    durata = fotogrammi[-1]["t"]
    stato = {"coda_z": [0.0] * len(CODA), "coda_x": [0.0] * len(CODA)}
    n = int(durata * fps) + 1
    i = 0
    for k in range(n):
        t = k / fps
        v, i = _valori_a(fotogrammi, t, i)
        posa = calcola_posa(v, s, 0.0 if k == 0 else 1.0 / fps, t, stato)
        applica_posa(rig, posa)
        for osso in posa:
            pb = rig.pose.bones.get(osso)
            if pb is not None:
                pb.keyframe_insert("rotation_euler", frame=inizio + k, group=osso)
    if inizio + n - 1 > scena.frame_end:
        scena.frame_end = inizio + n - 1
    return n


class TREX_OT_carica(bpy.types.Operator):
    bl_idname = "trex_mocap.carica"
    bl_label = "Load recording"
    bl_description = "Create the animation from a .json file saved by the app, starting from the current frame"

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})
    testo: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        rig = bpy.data.objects.get(NOME_RIG)
        if rig is None:
            self.report({'ERROR'}, f"Can't find the rig {NOME_RIG}")
            return {'CANCELLED'}
        try:
            if self.testo:
                dati = json.loads(self.testo)
            else:
                with open(bpy.path.abspath(self.filepath), encoding="utf-8") as f:
                    dati = json.load(f)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"Can't read the file: {e}")
            return {'CANCELLED'}
        n = carica_clip(dati, context.scene, rig)
        if n == 0:
            self.report({'WARNING'}, "The recording is empty")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Animation created: {n} frames")
        return {'FINISHED'}

    def invoke(self, context, event):
        if self.testo:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


class TREX_OT_riposo(bpy.types.Operator):
    bl_idname = "trex_mocap.riposo"
    bl_label = "Reset to rest pose"

    def execute(self, context):
        rig = bpy.data.objects.get(NOME_RIG)
        if rig:
            s = context.scene.trex_mocap
            sblocca_mascella(rig, s)
            for pb in rig.pose.bones:
                pb.rotation_mode = 'XYZ'
                pb.rotation_euler = (0, 0, 0)
            rig.pose.bones["Mascella"].rotation_euler.x = math.radians(s.bocca_chiusa)
        return {'FINISHED'}


class TREX_OT_partenza(bpy.types.Operator):
    bl_idname = "trex_mocap.partenza"
    bl_label = "Back to start"
    bl_description = "Puts the T-rex back where it was when you pressed Connect"

    def execute(self, context):
        rig = bpy.data.objects.get(NOME_RIG)
        if rig and "partenza" in STATO:
            loc, rot = STATO["partenza"]
            rig.location = loc
            rig.rotation_euler = rot
            STATO["pied_pos"] = None
            STATO["quota"] = 0.0
        return {'FINISHED'}


class TREX_PT_pannello(bpy.types.Panel):
    bl_label = "T-rex Mocap"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "T-rex"

    def draw(self, context):
        s = context.scene.trex_mocap
        col = self.layout.column()
        if STATO["sock"] is None:
            col.prop(s, "porta")
            col.operator("trex_mocap.collega", icon='LINKED')
        else:
            if STATO["al_secondo"] == 0:
                col.label(text="Connected, but the app isn't sending anything", icon='ERROR')
            elif not STATO["ok"]:
                col.label(text=f"{STATO['al_secondo']}/s - the app can't see your whole body", icon='HIDE_ON')
            else:
                col.label(text=f"{STATO['al_secondo']}/s - receiving movements", icon='CHECKMARK')
            col.operator("trex_mocap.scollega", icon='UNLINKED')
            if STATO["reg"]:
                col.operator("trex_mocap.registra", text="Stop recording", icon='PAUSE')
            else:
                col.operator("trex_mocap.registra", text="Record", icon='REC')
        col.operator("trex_mocap.carica", icon='FILE_FOLDER')
        col.operator("trex_mocap.riposo", icon='ARMATURE_DATA')

        box = self.layout.box()
        box.label(text="How much it moves")
        for k in ("bocca_chiusa", "bocca_max", "testa", "busto", "corpo", "gambe", "braccia", "mani", "coda"):
            box.prop(s, k, slider=True)
        box.prop(s, "coda_viva")

        box = self.layout.box()
        box.prop(s, "sul_piano")
        if s.sul_piano:
            box.prop(s, "passo_lungo", slider=True)
            box.prop(s, "sterzo", slider=True)
            box.operator("trex_mocap.partenza", icon='LOOP_BACK')

        box = self.layout.box()
        box.label(text="Biomechanics")
        box.prop(s, "fluidita", slider=True)
        box.prop(s, "respiro")
        box.prop(s, "camminata_naturale")
        if s.camminata_naturale:
            box.prop(s, "passo_trex", slider=True)
            box.prop(s, "giro_zona_morta", slider=True)
            if STATO["sock"] is not None:
                box.label(text=f"Walking: {int(STATO.get('cammino', 0) * 100)}%", icon='MOD_DYNAMICPAINT')

        box = self.layout.box()
        box.label(text="If a movement goes the wrong way")
        for k in ("inv_testa_gira", "inv_testa_su", "inv_corpo"):
            box.prop(s, k)


def ferma_tutto():
    STATO["reg"] = False
    if STATO["sock"] is not None:
        try:
            STATO["sock"].close()
        except OSError:
            pass
    STATO["sock"] = None
    STATO["ultimo"] = None
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)


CLASSI = (TrexMocapImpostazioni, TREX_OT_collega, TREX_OT_scollega,
          TREX_OT_registra, TREX_OT_carica, TREX_OT_riposo, TREX_OT_partenza, TREX_PT_pannello)


def register():
    for c in CLASSI:
        bpy.utils.register_class(c)
    bpy.types.Scene.trex_mocap = bpy.props.PointerProperty(type=TrexMocapImpostazioni)


def unregister():
    ferma_tutto()
    del bpy.types.Scene.trex_mocap
    for c in reversed(CLASSI):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
