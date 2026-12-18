# T-rex walk, detailed version.
#
# Use: in Blender open the T-rex file, go to the Scripting tab,
# open this file and press Run Script. Then press the space bar.
# The animation goes into a new "action" called Camminata_TRex: the one you
# had before isn't deleted (you'll find it in the Action Editor).
#
# What it animates:
#   - LEGS: slow stance that pushes, fast swing with bent knee,
#     heel lifting before the foot leaves the ground.
#   - TOES (like chickens): the first time, the script rebuilds the toe
#     bones by measuring them on the model (the claws give the tip, the axis is
#     taken at the centre of the flesh), 3 phalanges per toe and 2 for the hallux, with
#     weights computed toe by toe. On the ground the toes stay flat while the
#     leg rotates above and the claws dig in; lifting off they curl one
#     phalanx after another; before landing again they stretch out in a fan.
#   - THIGHS: the skin of the back, chest and other side no longer follows the leg.
#   - BACK: S-shaped left-right and up-down wave travelling from the pelvis to the neck,
#     with the weight shifting onto the supporting leg.
#   - BREATHING: the chest inflates and deflates at its own rhythm (slower
#     than the steps); on each exhale the mouth opens slightly, now and then it snorts
#     opening it wider and snaps it shut.
#   - HEAD: stabilised like a bird's, but now and then it looks around.
#   - TAIL: counterweight with a wave that grows towards the tip and a final whip.
#   - LITTLE ARMS and HAND CLAWS: they swing and now and then clench.
#
# The step cycle repeats; breathing, gaze and snorts have their own rhythms,
# so the movement doesn't look like a mechanical loop.
#
# STORY (STORIA = True): instead of just walking, the T-rex
#   walks -> slows down and stops with its feet firmly planted -> looks
#   left and right, sniffs the air -> takes a breath, crouches and ROARS
#   (mouth wide open, head shaking, tail raised, claws clenched) ->
#   shakes its head -> sets off again and walks away.
#   The feet never slide: the body advances only as much as the steps do.
#
# Directions measured on the skeleton: +X moves thigh and arm backwards, bends the
# shin, lowers neck and head, raises the tail, digs the toes in;
# +Z goes towards the T-rex's right.

import bpy
import math
import re
from mathutils import Euler, Quaternion, Vector

# ------------------------------------------------------------------ settings
NOME_RIG = "Rig_TRex"
PASSI = 4                # complete cycles (each cycle = one step per leg)
FOTOGRAMMI_CICLO = 36    # length of one cycle: higher = slower and heavier
INIZIO = 1               # first frame
SUL_POSTO = False        # True = walks in place, False = moves forward
FALCATA = 1.0            # step amplitude (1 = normal)
BOCCA_CHIUSA = -25.0     # the model is sculpted with the mouth open: -25° closes it
RESPIRO_SECONDI = 2.4    # length of one breath
RESPIRO = 1.0            # how much the chest inflates (1 = normal, 0 = none)
PRESA = 1.0              # how much the claws dig into the ground
SGUARDO = 1.0            # how much it looks around
SBUFFI = True            # now and then opens the mouth and snaps it shut

STORIA = True            # True: walks, stops, looks around, roars, sets off again
PASSI_PRIMA = 3          # step cycles before stopping
SOSTA_SECONDI = 8.0      # how long it stays still (looking around + roar)
PASSI_DOPO = 3           # step cycles after the roar
# --------------------------------------------------------------------------------

TAU = 2 * math.pi
DURATA = 5.0             # seconds, computed in main()
RIPOSO = {}              # rest orientation of each bone and its parent, read in main()


def onda(fase, ritardo=0.0):
    """Cycle sine wave: 1 at phase 0, -1 halfway."""
    return math.cos(TAU * (fase - ritardo))


def liscio(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def campana(x, a, b):
    """0 outside [a, b], rises and falls smoothly inside."""
    if x <= a or x >= b:
        return 0.0
    return math.sin(math.pi * (x - a) / (b - a)) ** 2


def rumore(t, seme):
    """Slow, irregular movement (sum of waves that don't repeat together)."""
    return (0.55 * math.sin(TAU * t / 6.7 + seme) + 0.3 * math.sin(TAU * t / 3.1 + 2.1 * seme)
            + 0.15 * math.sin(TAU * t / 1.7 + 3.7 * seme))


def zampa(fase, v=1.0):
    """Main angles of a leg (degrees). Phase 0 = the foot touches the ground in front.
    v = speed: when standing still the heel doesn't lift (both feet firmly planted)."""
    f = fase % 1.0
    if f < 0.6:                       # stance: the thigh moves back slowly
        coscia = -24 + 46 * (f / 0.6)
    else:                             # swing: comes forward quickly
        coscia = 22 - 46 * liscio((f - 0.6) / 0.4)
    coscia *= FALCATA
    volo = math.sin(math.pi * (f - 0.6) / 0.4) if f >= 0.6 else 0.0
    appoggio = math.sin(math.pi * f / 0.6) if f < 0.6 else 0.0
    stinco = 12 + 48 * volo + 6 * appoggio
    spinta = liscio((f - 0.45) / 0.15) * (1 - liscio((f - 0.6) / 0.1)) if f < 0.7 else 0.0
    spinta *= v
    metatarso = -0.75 * stinco + 20 * spinta - 10 * volo
    return coscia, stinco, metatarso, volo, spinta


def artigli_piede(fase, presa, v=1.0):
    """Foot toes like a chicken's. Returns:
    piatto  0..1: how much the toes stay flat on the ground (compensating for the leg)
    pieghe  (proximal, middle, distal) in degrees, +X = curl downwards
    ventaglio in degrees (+ = fan out)
    alluce  (base, tip)"""
    f = fase % 1.0
    # on the ground (0..0.6) the toes stay flat; they lift off last, after the heel
    piatto = 1.0 - liscio((f - 0.6) / 0.07)
    piatto = max(piatto, liscio((f - 0.86) / 0.12))          # before landing they go back parallel to the ground
    # grip: during stance the claws (distal phalanx) dig into the ground
    presa_k = presa * liscio((f - 0.03) / 0.08) * (1 - liscio((f - 0.5) / 0.1))
    # push: one last claw stroke before lifting off
    spinta = campana(f, 0.5, 0.66) * v
    # swing: they curl one phalanx after another, then straighten
    arriccia = campana(f, 0.6, 0.92)
    arriccia_tardi = campana(f, 0.63, 0.95)
    # landing: they stretch out and fan open
    allunga = campana(f, 0.84, 1.02) + campana(f, -0.02, 0.06)
    pieghe = (
        32 * arriccia - 8 * allunga,
        40 * arriccia_tardi + 6 * presa_k + 8 * spinta - 6 * allunga,
        46 * arriccia_tardi + 20 * presa_k + 16 * spinta - 4 * allunga,
    )
    ventaglio = 13 * allunga + 8 * presa_k - 7 * arriccia
    alluce = (10 * arriccia, 18 * arriccia_tardi)
    return piatto, pieghe, ventaglio, alluce


def sosta(s):
    """What it does while standing still, s = seconds since the start of the stop (outside the stop all 0)."""
    if s is None or s < -0.5 or s > SOSTA_SECONDI + 1.0:
        return None
    a = {}
    # looks left, then right, raising the snout a bit
    a["gira"] = 28 * campana(s, 0.3, 2.4) - 30 * campana(s, 2.0, 4.0)
    a["alza"] = 7 * campana(s, 2.0, 4.0)
    # sniffs: small upward jerks of the snout, nostrils (mouth slightly open)
    annusa = campana(s, 2.3, 3.7)
    a["alza"] += 2.5 * math.sin(TAU * s * 5) * annusa
    a["bocca"] = 3 * annusa * max(0.0, math.sin(TAU * s * 5))
    # takes a breath and crouches (anticipation)
    a["fiato"] = campana(s, 3.7, 4.8)
    a["chino"] = campana(s, 3.9, 4.75)
    # roar
    rug = liscio((s - 4.55) / 0.35) * (1 - liscio((s - 6.3) / 0.6))
    a["ruggito"] = rug
    a["bocca"] += 52 * rug
    a["tremito"] = rug * math.sin(TAU * s * 9)
    # shakes its head and relaxes
    a["scuote"] = campana(s, 6.7, 7.6) * math.sin(TAU * s * 3)
    return a


def posa(P, t, dettagli=True, v=1.0, s=None):
    """Rotations (degrees), scales and offsets. P = step cycles done
    (fractional too), t = seconds, v = speed 0..1, s = seconds of stop."""
    fase = P % 1.0
    k = t   # (compatibility)
    fermo = 1.0 - v
    az = sosta(s) if dettagli else None
    rot, scale = {}, {}

    def metti(osso, x=0.0, y=0.0, z=0.0):
        a = rot.get(osso, (0.0, 0.0, 0.0))
        rot[osso] = (a[0] + x, a[1] + y, a[2] + z)

    giu = (1 - onda(fase * 2, 0.08)) / 2          # 0..1, the pelvis drops at each footfall
    bacino_x = -2 * giu

    # ---- legs and toes
    da_appiattire = []   # toes that stay flat on the ground: computed at the end
    for lato, sfasa, segno in (("L", 0.0, 1.0), ("R", 0.5, -1.0)):
        f = fase + sfasa
        coscia, stinco, metatarso, volo, spinta = zampa(f, v)
        # when standing still the back leg shortens a bit and puts the whole foot down
        dietro = fermo * liscio(1 - abs((f % 1.0) - 0.55) / 0.25)
        coscia += -12 * dietro
        metatarso += 10 * dietro
        metti("Coscia." + lato, x=coscia, z=-segno * 2 * volo)   # during swing the leg passes slightly outwards
        metti("Stinco." + lato, x=stinco)
        metti("Metatarso." + lato, x=metatarso)
        piatto, pieghe, ventaglio, alluce = artigli_piede(f, PRESA if dettagli else 0.0, v)
        if not dettagli:                       # to measure the stance: flat toes only
            pieghe, ventaglio, alluce = (0.0, 0.0, 0.0), 0.0, (0.0, 0.0)
        for n, apri, quanto in ((3, 0.0, 1.0), (2, segno, 0.92), (4, -segno, 0.92)):
            da_appiattire.append((f"Dito.{n}.{lato}", piatto, pieghe[0] * quanto, apri * ventaglio))
            metti(f"Dito.{n}.2.{lato}", x=pieghe[1] * quanto)
            metti(f"Dito.{n}.3.{lato}", x=pieghe[2] * quanto)
        metti(f"Dito.1.{lato}", x=alluce[0])
        metti(f"Dito.1.2.{lato}", x=alluce[1])

        # little arms and hand claws
        metti("Braccio." + lato, x=-6 * onda(f), z=-segno * 2 * onda(f, 0.2))
        metti("Avambraccio." + lato, x=-12 - 4 * onda(f, 0.1))
        contrazione = max(0.0, rumore(t, 1.3 if lato == "L" else 2.9)) ** 2
        if az:                                  # during the roar: little arms forward and claws clenched
            contrazione = max(contrazione, az["ruggito"])
            metti("Braccio." + lato, x=-10 * az["ruggito"] - 4 * az["chino"])
        metti("Mano." + lato, x=4 * onda(f, 0.15))
        metti("DitoMano.1." + lato, x=10 + 30 * contrazione + 3 * onda(f, 0.2))
        metti("DitoMano.2." + lato, x=12 + 34 * contrazione + 3 * onda(f, 0.25))

    # ---- pelvis: drops at each footfall, rolls and turns towards the planted leg
    peso = onda(fase, 0.25)                       # + when the weight is on the left
    metti("Bacino", x=bacino_x, y=3.5 * peso, z=4.5 * onda(fase))
    quota = -0.025 * giu * FALCATA
    laterale = 0.012 * peso * FALCATA             # the pelvis shifts over the supporting leg

    # ---- breathing (its own rhythm)
    r = (1 - math.cos(TAU * t / RESPIRO_SECONDI)) / 2    # 0 = empty, 1 = full
    r *= 1 + 0.5 * fermo                                 # breathes deeper when standing still
    if az:                                               # big breath before the roar
        r = r * (1 - az["fiato"]) + 1.6 * az["fiato"] + 1.2 * az["ruggito"]
    gonfio = 0.035 * RESPIRO * r if dettagli else 0.0

    # ---- back: S-shaped wave rising towards the neck, plus breathing
    for i, osso in enumerate(("Colonna.1", "Colonna.2", "Colonna.3")):
        rit = 0.07 * (i + 1)
        metti(osso,
              x=0.9 * giu * (1 - 0.3 * i) - 1.2 * onda(fase * 2, 0.1 + rit) * 0.5 - 1.0 * r * RESPIRO * (i == 2),
              y=-1.3 * peso + 0.6 * onda(fase, rit + 0.1),
              z=-(1.6 + 0.4 * i) * onda(fase, rit) * (-1 if i == 1 else 1))   # S: the middle vertebrae in antiphase
    # chest inflating (scale on the sides), compensated on the bones above
    s1 = 1 + 0.4 * gonfio
    s2 = (1 + gonfio) / s1
    s3 = 1 / (1 + gonfio)
    scale["Colonna.1"] = (s1, 1.0, s1)
    scale["Colonna.2"] = (s2, 1.0, s2)
    scale["Colonna.3"] = (s3, 1.0, s3)

    # ---- head: stabilised, plus a wandering gaze
    gira = SGUARDO * (14 * rumore(t, 0.7)) if dettagli else 0.0
    alza = SGUARDO * (5 * rumore(t, 2.2)) if dettagli else 0.0
    chino = rug = trem = scuote = 0.0
    if az:
        quieto = 1 - min(1.0, abs(az["gira"]) / 20 + az["ruggito"] + az["chino"])
        gira = gira * max(0.0, quieto) + az["gira"]
        alza = alza * max(0.0, quieto) + az["alza"]
        chino, rug, trem, scuote = az["chino"], az["ruggito"], az["tremito"], az["scuote"]
    # anticipation: neck and chest down; roar: snout up and forward, head shaking
    for osso, cx in (("Colonna.3", 3 * chino - 2 * rug), ("Collo.1", 6 * chino + 5 * rug),
                     ("Collo.2", 4 * chino), ("Collo.3", -6 * rug)):
        metti(osso, x=cx)
    metti("Testa", x=6 * chino - 14 * rug, y=1.5 * trem, z=1.2 * trem + 7 * scuote)
    metti("Collo.3", z=4 * scuote)
    metti("Collo.1", x=1.5 * giu + 0.6 * r, z=-1.2 * onda(fase, 0.1) + 0.2 * gira)
    metti("Collo.2", x=1.0 * giu, z=-1.0 * onda(fase, 0.15) + 0.25 * gira)
    metti("Collo.3", x=-1.0 * giu + 0.3 * alza, z=-0.8 * onda(fase, 0.2) + 0.25 * gira)
    metti("Testa", x=-2.0 * giu - 0.7 * r + 0.7 * alza, y=0.08 * gira, z=0.6 * onda(fase, 0.3) + 0.3 * gira)

    # ---- mouth: slightly open on each exhale, a snort now and then
    espira = campana((t / RESPIRO_SECONDI) % 1.0, 0.5, 1.0)
    bocca = 4 * espira if dettagli else 0.0
    if az:
        bocca = bocca * (1 - az["ruggito"]) + az["bocca"] + 2.5 * trem
    if dettagli and SBUFFI and not az and fermo < 0.5:
        ogni = 3 * RESPIRO_SECONDI                 # then one every 3 breaths
        inizio = 0.55 * DURATA - 0.6 * RESPIRO_SECONDI   # the first one falls halfway through the animation
        u = ((t - inizio) % ogni) / RESPIRO_SECONDI + 1.5 if t >= inizio else 0.0
        if 1.5 < u < 2.4:                          # opens slowly...
            bocca += 26 * liscio((u - 1.5) / 0.6)
            bocca += 3 * math.sin(TAU * u * 4) * (u < 2.1)   # lip tremor
            if u > 2.1:                            # ...and snaps shut
                bocca *= 1 - liscio((u - 2.1) / 0.3)
    metti("Mascella", x=BOCCA_CHIUSA + bocca)
    metti("Lingua", x=-0.3 * bocca)

    # ---- tail: counterweight, wave growing towards the tip, final whip
    for i in range(1, 10):
        rit = 0.055 * i
        frusta = 1 + 0.6 * max(0, i - 6)
        metti(f"Coda.{i}",
              x=-1.2 * onda(fase * 2, 0.1 + rit) + 0.4 + 0.5 * rumore(t, 4.4 + i * 0.1),
              y=0.6 * onda(fase, rit + 0.1),
              z=-(1.5 + 0.35 * i) * onda(fase, rit) * frusta * 0.8 - 0.15 * i * rumore(t, 5.1))
        if az:                                  # tail raised and stiff during the roar, then a flick
            metti(f"Coda.{i}", x=1.6 * rug - 0.6 * chino, z=0.25 * i * trem + 0.4 * i * scuote)
    # ---- planted toes: real orientation of the pelvis-thigh-shin-metatarsus chain,
    #      so on the ground the toe stays flat whatever the leg above does
    memo = {}

    def orient(nome):
        if nome in memo:
            return memo[nome]
        riposo, padre = RIPOSO[nome]
        r = rot.get(nome, (0.0, 0.0, 0.0))
        base = Euler([math.radians(a) for a in r], 'XYZ').to_matrix()
        if padre is None:
            m = riposo @ base
        else:
            m = orient(padre) @ RIPOSO[padre][0].inverted() @ riposo @ base
        memo[nome] = m
        return m

    for nome, piatto, piega, apri in da_appiattire:
        if nome not in RIPOSO:
            continue
        riposo, padre = RIPOSO[nome]
        segue = orient(padre) @ RIPOSO[padre][0].inverted() @ riposo   # the toe if it does nothing
        q_piatto = (segue.inverted() @ riposo).to_quaternion()         # rotation that makes it flat again
        q = Quaternion().slerp(q_piatto, piatto)
        q = q @ Euler((math.radians(piega), 0.0, math.radians(apri)), 'XYZ').to_quaternion()
        e = q.to_euler('XYZ')
        rot[nome] = (math.degrees(e.x), math.degrees(e.y), math.degrees(e.z))

    return rot, scale, quota, laterale


# ------------------------------------------------------------- rebuilt legs
# The toe bones are derived from the real shape of the foot: the claws
# (separate pieces of the model) give the tip of each toe, the toe axis
# is measured on the skin. I compute the toe weights toe by toe,
# without one toe pulling the skin of the one next to it.
VERSIONE_ZAMPE = 2
GIUNTI = {2: (0.40, 0.72), 3: (0.42, 0.74), 4: (0.40, 0.72)}   # where each toe bends (fraction)
INIZIO_DITO = {2: 0.22, 3: 0.10, 4: 0.22}   # where the toe leaves the foot (fraction from the metatarsus)


def _isole(me):
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    visto, isole = set(), []
    for v in bm.verts:
        if v.index in visto:
            continue
        pila, comp = [v], []
        visto.add(v.index)
        while pila:
            a = pila.pop()
            comp.append(a.index)
            for e in a.link_edges:
                o = e.other_vert(a)
                if o.index not in visto:
                    visto.add(o.index)
                    pila.append(o)
        isole.append(comp)
    bm.free()
    return isole


def _vicino(p, catena):
    """Distance from a chain of points and position along the chain (in metres,
    negative if the point is behind the start)."""
    migliore, lung = (9e9, 0.0), 0.0
    for i in range(len(catena) - 1):
        a, b = catena[i], catena[i + 1]
        ab = b - a
        L = ab.length
        t = (p - a).dot(ab) / (L * L)
        tc = min(1.0, max(0.0, t))
        d = (p - (a + ab * tc)).length
        if d < migliore[0]:
            pos = lung + (t if i == 0 and t < 0 else tc) * L
            migliore = (d, pos)
        lung += L
    return migliore


def rifai_zampe(rig):
    """Rebuilds the toe bones on the real shape of the model and
    cleans up the leg and thigh weights. It does this only once."""
    if rig.get("zampe_versione", 0) >= VERSIONE_ZAMPE:
        return False
    pelle = max((o for o in rig.children if o.type == 'MESH'), key=lambda o: len(o.data.vertices), default=None)
    if pelle is None:
        return False
    da_pelle = rig.matrix_world.inverted() @ pelle.matrix_world
    P = [da_pelle @ v.co for v in pelle.data.vertices]
    isole = _isole(pelle.data)
    corpo = max(isole, key=len)
    piccole = [c for c in isole if 20 < len(c) < 400]
    centri = [sum((P[i] for i in c), Vector()) / len(c) for c in piccole]
    ossa = rig.data.bones
    nuove = {}      # name -> (head, tail, parent, connected)
    catene = {}     # (side, toe) -> (points, names)
    artigli = {}    # (side, toe) -> vertex indices

    for lato in "LR":
        meta = ossa.get(f"Metatarso.{lato}")
        if meta is None:
            continue
        A = meta.tail_local.copy()
        caviglia = meta.head_local.copy()
        for dito in (1, 2, 3, 4):
            vecchie = [b for b in ossa if re.fullmatch(rf"Dito\.{dito}(\.\d)?\.{lato}", b.name)]
            if not vecchie:
                continue
            punta_vecchia = max((b.tail_local for b in vecchie), key=lambda q: (q - A).length)
            j = min(range(len(piccole)), key=lambda j: (centri[j] - punta_vecchia).length)
            if (centri[j] - punta_vecchia).length > 0.08:
                continue
            pts = [P[i] for i in piccole[j]]
            if dito == 1:
                punta = min(pts, key=lambda q: q.z)
            else:
                punta = max(pts, key=lambda q: (q - caviglia).length)
            lontani = sorted(pts, key=lambda q: -(q - punta).length)[:15]
            base_artiglio = sum(lontani, Vector()) / len(lontani)
            artigli[(lato, dito)] = piccole[j]
            if dito == 1:
                h = min(vecchie, key=lambda b: (b.head_local - caviglia).length).head_local.copy()
                punti = [h, h.lerp(base_artiglio, 0.5), base_artiglio]
            else:
                h = A.lerp(base_artiglio, INIZIO_DITO[dito])
                g1, g2 = GIUNTI[dito]
                punti = [h, h.lerp(base_artiglio, g1), h.lerp(base_artiglio, g2), base_artiglio]
                # move each joint to the centre of the toe's flesh (not on the straight line)
                asse = base_artiglio - h
                corretti = [punti[0]]
                for q in punti[1:-1]:
                    anello = [P[i] for i in corpo
                              if abs((P[i] - q).dot(asse.normalized())) < 0.012
                              and (P[i] - q).length < 0.045]
                    if len(anello) >= 6:
                        c = sum(anello, Vector()) / len(anello)
                        q = q.lerp(c, 0.8)
                    corretti.append(q)
                corretti.append(punti[-1])
                punti = corretti
            nomi = [f"Dito.{dito}.{lato}"] + [f"Dito.{dito}.{n}.{lato}" for n in range(2, len(punti))]
            for n in range(len(punti) - 1):
                nuove[nomi[n]] = (punti[n], punti[n + 1],
                                  f"Metatarso.{lato}" if n == 0 else nomi[n - 1], n > 0)
            catene[(lato, dito)] = (punti, nomi)

    if not catene:
        return False

    # ---- bones: out with the old ones, in with the new ones
    prima = bpy.context.view_layer.objects.active
    if bpy.context.object is not None and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    eb = rig.data.edit_bones
    for b in list(eb):
        if re.fullmatch(r"Dito\.\d(\.\d)?\.[LR]", b.name):
            eb.remove(b)
    for nome, (h, t, padre, att) in nuove.items():     # in order: the parent already exists
        b = eb.new(nome)
        b.head, b.tail = h, t
        b.align_roll(Vector((0, 0, -1)))   # X axis sideways: +X curls the toe downwards
        b.parent = eb[padre]
        b.use_connect = att
        b.use_deform = True
    bpy.ops.object.mode_set(mode='OBJECT')
    for nome in nuove:
        rig.pose.bones[nome].rotation_mode = 'XYZ'

    # ---- foot weights: how much each point belongs to the foot (metatarsus + old toes)
    gruppi = pelle.vertex_groups
    nome_di = {g.index: g.name for g in gruppi}
    quota = {"L": {}, "R": {}}
    for v in pelle.data.vertices:
        for e in v.groups:
            n = nome_di[e.group]
            m = re.fullmatch(r"(?:Metatarso|Dito\.\d(?:\.\d)?)\.([LR])", n)
            if m and e.weight > 0:
                q = quota[m.group(1)]
                q[v.index] = q.get(v.index, 0.0) + e.weight
    for g in list(gruppi):
        if re.fullmatch(r"Dito\.\d(\.\d)?\.[LR]", g.name):
            gruppi.remove(g)
    for nome in nuove:
        gruppi.new(name=nome)
    corpo_set = set(corpo)
    for lato in "LR":
        g_meta = gruppi.get(f"Metatarso.{lato}")
        if g_meta is None:
            continue
        mie = [(k, catene[k]) for k in catene if k[0] == lato]
        lunghezze = {}
        for k, (punti, _) in mie:
            acc, L = [0.0], 0.0
            for i in range(len(punti) - 1):
                L += (punti[i + 1] - punti[i]).length
                acc.append(L)
            lunghezze[k] = acc
        for v in pelle.data.vertices:
            i = v.index
            if i not in corpo_set:
                continue
            quota_piede = quota[lato].get(i, 0.0)
            if quota_piede < 1e-4:
                continue
            p = P[i]
            info = {k: _vicino(p, punti) for k, (punti, _) in mie}
            dmin = min(d for d, _ in info.values())
            appart = {k: math.exp(-(d - dmin) / 0.005) for k, (d, _) in info.items()}
            somma = sum(appart.values())
            vicino_dita = liscio((0.07 - dmin) / 0.02)
            resto = 1.0
            nuovi = {}
            for k, (punti, nomi) in mie:
                d, pos = info[k]
                quanto_dito = appart[k] / somma * liscio((pos + 0.012) / 0.024) * vicino_dita
                if quanto_dito < 1e-4:
                    continue
                acc = lunghezze[k]
                tagli = [liscio((pos - acc[n] + 0.007) / 0.014) for n in range(1, len(acc) - 1)]
                quote = [1 - tagli[0]] + [tagli[n] - (tagli[n + 1] if n + 1 < len(tagli) else 0.0)
                                          for n in range(len(tagli))]
                for nome, q in zip(nomi, quote):
                    nuovi[nome] = nuovi.get(nome, 0.0) + quanto_dito * q
                resto -= quanto_dito
            g_meta.add([i], quota_piede * max(resto, 0.0), 'REPLACE')
            for nome, w in nuovi.items():
                if w * quota_piede > 1e-4:
                    gruppi[nome].add([i], w * quota_piede, 'REPLACE')
    # the claws rigidly follow the last phalanx of their toe
    for k, comp in artigli.items():
        ultima = catene[k][1][-1]
        for g in gruppi:
            g.remove(comp)
        gruppi[ultima].add(comp, 1.0, 'REPLACE')

    # ---- thighs: the skin of the back, chest and other side doesn't follow the leg
    g_bacino = gruppi.get("Bacino")
    for lato, s in (("L", 1), ("R", -1)):
        g = gruppi.get(f"Coscia.{lato}")
        b = ossa.get(f"Coscia.{lato}")
        if g is None or b is None or g_bacino is None:
            continue
        h, t = b.head_local, b.tail_local
        for v in pelle.data.vertices:
            w = next((e.weight for e in v.groups if e.group == g.index), 0.0)
            if w <= 0:
                continue
            p = P[v.index]
            ab = t - h
            tt = min(1.0, max(0.0, (p - h).dot(ab) / ab.length_squared))
            d = (p - (h + ab * tt)).length
            tieni = liscio((0.30 - d) / 0.10) * liscio((p.x * s + 0.01) / 0.07) * liscio((h.z + 0.14 - p.z) / 0.12)
            if tieni > 0.999:
                continue
            via = w * (1 - tieni)
            g.add([v.index], w * tieni, 'REPLACE')
            gb = next((e.weight for e in v.groups if e.group == g_bacino.index), 0.0)
            g_bacino.add([v.index], gb + via, 'REPLACE')

    rig["zampe_versione"] = VERSIONE_ZAMPE
    if prima is not None:
        bpy.context.view_layer.objects.active = prima
    return True


def main():
    scena = bpy.context.scene
    fps = scena.render.fps / scena.render.fps_base
    rig = bpy.data.objects.get(NOME_RIG)
    if rig is None or rig.type != 'ARMATURE':
        raise RuntimeError(f"Can't find the rig {NOME_RIG}")

    if rifai_zampe(rig):
        print("Legs rebuilt: toe bones measured on the model, toe and thigh weights cleaned up")

    RIPOSO.clear()
    for b in rig.data.bones:
        RIPOSO[b.name] = (b.matrix_local.to_3x3(), b.parent.name if b.parent else None)

    m = rig.pose.bones.get("Mascella")       # the jaw must be able to go up to close
    if m:
        for c in m.constraints:
            if c.type == 'LIMIT_ROTATION':
                c.min_x = min(c.min_x, math.radians(BOCCA_CHIUSA - 5))

    if rig.animation_data is None:           # new action, the old one stays saved
        rig.animation_data_create()
    if rig.animation_data.action is not None:
        rig.animation_data.action.use_fake_user = True
    rig.animation_data.action = bpy.data.actions.new("Camminata_TRex")

    for pb in rig.pose.bones:
        pb.rotation_mode = 'XYZ'
        pb.rotation_euler = (0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)

    def asse_locale(pb, v):                  # a world direction in the bone's space
        return pb.bone.matrix_local.to_3x3().inverted() @ Vector(v)
    bacino = rig.pose.bones["Bacino"]
    radice = rig.pose.bones["Radice"]
    scala = rig.matrix_world.to_scale().z or 1.0
    C = FOTOGRAMMI_CICLO
    # timeline: for each frame (cycles done P, speed v, seconds of stop s)
    tempi = []
    if STORIA:
        for k in range(PASSI_PRIMA * C):
            tempi.append((k / C, 1.0, None))
        P0 = PASSI_PRIMA
        T2 = round(2 * 1.05 * C)               # slows down: stops with both feet on the ground
        T3 = round(SOSTA_SECONDI * fps)
        for j in range(T2):
            u = j / T2
            tempi.append((P0 + 1.05 * (1 - (1 - u) ** 2), 1 - u, (j - T2) / fps))
        P1 = P0 + 1.05
        for j in range(T3):
            tempi.append((P1, 0.0, j / fps))
        T4 = round(2 * 0.95 * C)               # sets off again
        for j in range(T4):
            u = j / T4
            tempi.append((P1 + 0.95 * u * u, u, (T3 + j) / fps))
        P2 = P1 + 0.95
        for k in range(PASSI_DOPO * C + 1):
            tempi.append((P2 + k / C, 1.0, None))
    else:
        for k in range(PASSI * C + 1):
            tempi.append((k / C, 1.0, None))
    totale = len(tempi) - 1
    global DURATA
    DURATA = PASSI_PRIMA * C / fps if STORIA else totale / fps

    def chiavi(dettagli):
        for k in range(totale + 1 if dettagli else C + 1):
            frame = INIZIO + k
            if dettagli:
                P, v, s = tempi[k]
                rot, scale, quota, _ = posa(P, k / fps, True, v, s)
            else:
                rot, scale, quota, _ = posa((k % C) / C, k / fps, False)
            for osso, (x, y, z) in rot.items():
                pb = rig.pose.bones.get(osso)
                if pb is None:
                    continue
                pb.rotation_euler = (math.radians(x), math.radians(y), math.radians(z))
                pb.keyframe_insert("rotation_euler", frame=frame, group=osso)
            for osso, s in scale.items():
                pb = rig.pose.bones.get(osso)
                if pb is not None:
                    pb.scale = s
                    pb.keyframe_insert("scale", frame=frame, group=osso)
            bacino.location = asse_locale(bacino, (0, 0, 1)) * (quota / scala)
            bacino.keyframe_insert("location", frame=frame, group="Bacino")

    # 1) in place and without claws digging in: needed to measure the real stance
    chiavi(dettagli=False)   # (only uses the first cycle for the measurements)

    # 2) measure on the model: how far the foot is above the floor and how far it goes
    #    back while planted (so the foot neither slides nor floats)
    pelle = max((o for o in rig.children if o.type == 'MESH'), key=lambda o: len(o.data.vertices), default=None)
    alzo = [0.0] * FOTOGRAMMI_CICLO
    falcata = 0.0
    if pelle is not None:
        piede_y = {}
        polpastrello = None   # always the same point under the left foot
        inizio_m, fine_m = int(0.1 * FOTOGRAMMI_CICLO), int(0.5 * FOTOGRAMMI_CICLO)
        for k in range(FOTOGRAMMI_CICLO):
            scena.frame_set(INIZIO + k)
            ev = pelle.evaluated_get(bpy.context.evaluated_depsgraph_get())
            me = ev.to_mesh()
            M = ev.matrix_world
            punti = [M @ v.co for v in me.vertices]
            alzo[k] = -min(q.z for q in punti)
            if k == inizio_m:
                polpastrello = min((i for i, q in enumerate(punti) if q.x > 0.05), key=lambda i: punti[i].z)
            if k in (inizio_m, fine_m):
                piede_y[k] = punti[polpastrello].y
            ev.to_mesh_clear()
        # in that stretch the foot is on the ground: the body must advance as much as the foot goes back
        falcata = (piede_y[fine_m] - piede_y[inizio_m]) / ((fine_m - inizio_m) / FOTOGRAMMI_CICLO)

    # 3) now all the details (they overwrite the test keys), correct height and forward motion
    chiavi(dettagli=True)
    partenza = rig.location.copy()
    avanti = Vector((0, -1, 0))   # the T-rex faces -Y
    for k in range(totale + 1):
        frame = INIZIO + k
        P, v, s = tempi[k]
        _, _, _, laterale = posa(P, k / fps, True, v, s)
        i = int(round((P % 1.0) * C)) % C
        radice.location = (asse_locale(radice, (0, 0, 1)) * alzo[i]
                           + asse_locale(radice, (1, 0, 0)) * laterale) / scala
        radice.keyframe_insert("location", frame=frame, group="Radice")
        if not SUL_POSTO:
            rig.location = partenza + avanti * (falcata * P)
            rig.keyframe_insert("location", frame=frame, group="Oggetto")

    scena.frame_start = INIZIO
    scena.frame_end = INIZIO + totale
    scena.frame_set(INIZIO)
    print(f"Walk created: {'story with roar' if STORIA else f'{PASSI} cycles'}, "
          f"frames {INIZIO}-{INIZIO + totale} ({totale / fps:.1f} s), {falcata:.2f} m per cycle")


main()
