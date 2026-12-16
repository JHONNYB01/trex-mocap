# Camminata del T-rex, versione dettagliata.
#
# Uso: in Blender apri il file del T-rex, vai nella scheda Scripting,
# apri questo file e premi Run Script. Poi premi la barra spaziatrice.
# L'animazione va in una nuova "action" chiamata Camminata_TRex: quella che
# avevi prima non viene cancellata (la ritrovi nell'Action Editor).
#
# Cosa anima:
#   - ZAMPE: appoggio lento che spinge, volo veloce con ginocchio piegato,
#     tallone che si alza prima di staccare il piede.
#   - DITA DEI PIEDI (come le galline): la prima volta lo script rifà le ossa
#     delle dita misurandole sul modello (gli artigli danno la punta, l'asse è
#     preso al centro della carne), 3 falangi per dito e 2 per l'alluce, con i
#     pesi calcolati dito per dito. A terra le dita restano piatte mentre la
#     zampa ruota sopra e gli artigli affondano; staccandosi si arricciano una
#     falange dopo l'altra; prima di riatterrare si allungano a ventaglio.
#   - COSCE: la pelle di schiena, petto e dell'altro fianco non segue più la zampa.
#   - SCHIENA: onda a S destra-sinistra e su-giù che passa dal bacino al collo,
#     con il peso che si sposta sulla zampa d'appoggio.
#   - RESPIRO: il torace si gonfia e si sgonfia con un ritmo suo (più lento
#     dei passi); a ogni espirazione la bocca si socchiude, ogni tanto sbuffa
#     aprendola di più e la richiude di scatto.
#   - TESTA: stabilizzata come quella degli uccelli, ma ogni tanto si guarda intorno.
#   - CODA: contrappeso con un'onda che cresce verso la punta e una frustata finale.
#   - BRACCINE e ARTIGLI DELLE MANI: dondolano e ogni tanto si contraggono.
#
# Il ciclo dei passi si ripete; respiro, sguardo e sbuffi hanno ritmi propri,
# così il movimento non sembra un loop meccanico.
#
# STORIA (STORIA = True): invece di camminare e basta, il T-rex
#   cammina -> rallenta e si ferma con i piedi ben piantati -> si guarda a
#   sinistra e a destra, annusa l'aria -> prende fiato, si abbassa e RUGGISCE
#   (bocca spalancata, testa che trema, coda alzata, artigli stretti) ->
#   scuote la testa -> riparte e se ne va.
#   I piedi non scivolano mai: il corpo avanza solo quanto avanzano i passi.
#
# Versi misurati sullo scheletro: +X porta coscia e braccio indietro, piega lo
# stinco, abbassa collo e testa, alza la coda, affonda le dita dei piedi;
# +Z va verso la destra del T-rex.

import bpy
import math
import re
from mathutils import Euler, Quaternion, Vector

# ------------------------------------------------------------------ impostazioni
NOME_RIG = "Rig_TRex"
PASSI = 4                # cicli completi (ogni ciclo = un passo per zampa)
FOTOGRAMMI_CICLO = 36    # durata di un ciclo: più alto = più lento e pesante
INIZIO = 1               # primo fotogramma
SUL_POSTO = False        # True = cammina sul posto, False = avanza
FALCATA = 1.0            # ampiezza dei passi (1 = normale)
BOCCA_CHIUSA = -25.0     # il modello è scolpito a bocca aperta: -25° la chiude
RESPIRO_SECONDI = 2.4    # durata di un respiro
RESPIRO = 1.0            # quanto si gonfia il torace (1 = normale, 0 = niente)
PRESA = 1.0              # quanto gli artigli affondano nel terreno
SGUARDO = 1.0            # quanto si guarda intorno
SBUFFI = True            # ogni tanto apre la bocca e la richiude di scatto

STORIA = True            # True: cammina, si ferma, si guarda intorno, ruggisce, riparte
PASSI_PRIMA = 3          # cicli di passi prima di fermarsi
SOSTA_SECONDI = 8.0      # quanto resta fermo (guardarsi intorno + ruggito)
PASSI_DOPO = 3           # cicli di passi dopo il ruggito
# --------------------------------------------------------------------------------

TAU = 2 * math.pi
DURATA = 5.0             # secondi, calcolata in main()
RIPOSO = {}              # orientamento a riposo di ogni osso e suo padre, letto in main()


def onda(fase, ritardo=0.0):
    """Sinusoide del ciclo: 1 a fase 0, -1 a metà."""
    return math.cos(TAU * (fase - ritardo))


def liscio(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def campana(x, a, b):
    """0 fuori da [a, b], sale e scende morbida dentro."""
    if x <= a or x >= b:
        return 0.0
    return math.sin(math.pi * (x - a) / (b - a)) ** 2


def rumore(t, seme):
    """Movimento lento e irregolare (somma di onde che non si ripetono insieme)."""
    return (0.55 * math.sin(TAU * t / 6.7 + seme) + 0.3 * math.sin(TAU * t / 3.1 + 2.1 * seme)
            + 0.15 * math.sin(TAU * t / 1.7 + 3.7 * seme))


def zampa(fase, v=1.0):
    """Angoli principali di una zampa (gradi). Fase 0 = il piede tocca terra davanti.
    v = velocità: da fermo il tallone non si alza (tutti e due i piedi ben piantati)."""
    f = fase % 1.0
    if f < 0.6:                       # appoggio: la coscia va indietro lentamente
        coscia = -24 + 46 * (f / 0.6)
    else:                             # volo: torna avanti veloce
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
    """Dita del piede come in una gallina. Restituisce:
    piatto  0..1: quanto le dita restano appoggiate al terreno (compensano la gamba)
    pieghe  (prossimale, media, distale) in gradi, +X = si arricciano verso il basso
    ventaglio in gradi (+ = si aprono)
    alluce  (base, punta)"""
    f = fase % 1.0
    # a terra (0..0.6) le dita restano piatte; si staccano per ultime, dopo il tallone
    piatto = 1.0 - liscio((f - 0.6) / 0.07)
    piatto = max(piatto, liscio((f - 0.86) / 0.12))          # prima di atterrare si rimettono parallele al suolo
    # presa: durante l'appoggio gli artigli (falange distale) affondano nel terreno
    presa_k = presa * liscio((f - 0.03) / 0.08) * (1 - liscio((f - 0.5) / 0.1))
    # spinta: un ultimo colpo d'artiglio prima di staccarsi
    spinta = campana(f, 0.5, 0.66) * v
    # volo: si arricciano una falange dopo l'altra, poi si stendono
    arriccia = campana(f, 0.6, 0.92)
    arriccia_tardi = campana(f, 0.63, 0.95)
    # atterraggio: si allungano e si aprono a ventaglio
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
    """Cosa fa da fermo, s = secondi dall'inizio della sosta (fuori sosta tutto 0)."""
    if s is None or s < -0.5 or s > SOSTA_SECONDI + 1.0:
        return None
    a = {}
    # si guarda a sinistra, poi a destra alzando un po' il muso
    a["gira"] = 28 * campana(s, 0.3, 2.4) - 30 * campana(s, 2.0, 4.0)
    a["alza"] = 7 * campana(s, 2.0, 4.0)
    # annusa: piccoli scatti del muso verso l'alto, narici (bocca appena aperta)
    annusa = campana(s, 2.3, 3.7)
    a["alza"] += 2.5 * math.sin(TAU * s * 5) * annusa
    a["bocca"] = 3 * annusa * max(0.0, math.sin(TAU * s * 5))
    # prende fiato e si abbassa (anticipo)
    a["fiato"] = campana(s, 3.7, 4.8)
    a["chino"] = campana(s, 3.9, 4.75)
    # ruggito
    rug = liscio((s - 4.55) / 0.35) * (1 - liscio((s - 6.3) / 0.6))
    a["ruggito"] = rug
    a["bocca"] += 52 * rug
    a["tremito"] = rug * math.sin(TAU * s * 9)
    # scuote la testa e si rilassa
    a["scuote"] = campana(s, 6.7, 7.6) * math.sin(TAU * s * 3)
    return a


def posa(P, t, dettagli=True, v=1.0, s=None):
    """Rotazioni (gradi), scale e spostamenti. P = cicli di passi fatti
    (anche frazionari), t = secondi, v = velocità 0..1, s = secondi di sosta."""
    fase = P % 1.0
    k = t   # (compatibilità)
    fermo = 1.0 - v
    az = sosta(s) if dettagli else None
    rot, scale = {}, {}

    def metti(osso, x=0.0, y=0.0, z=0.0):
        a = rot.get(osso, (0.0, 0.0, 0.0))
        rot[osso] = (a[0] + x, a[1] + y, a[2] + z)

    giu = (1 - onda(fase * 2, 0.08)) / 2          # 0..1, il bacino scende a ogni appoggio
    bacino_x = -2 * giu

    # ---- zampe e dita dei piedi
    da_appiattire = []   # dita che a terra restano piatte: si calcolano alla fine
    for lato, sfasa, segno in (("L", 0.0, 1.0), ("R", 0.5, -1.0)):
        f = fase + sfasa
        coscia, stinco, metatarso, volo, spinta = zampa(f, v)
        # da fermo la zampa dietro si accorcia un po' e appoggia tutto il piede
        dietro = fermo * liscio(1 - abs((f % 1.0) - 0.55) / 0.25)
        coscia += -12 * dietro
        metatarso += 10 * dietro
        metti("Coscia." + lato, x=coscia, z=-segno * 2 * volo)   # in volo la zampa passa un po' all'esterno
        metti("Stinco." + lato, x=stinco)
        metti("Metatarso." + lato, x=metatarso)
        piatto, pieghe, ventaglio, alluce = artigli_piede(f, PRESA if dettagli else 0.0, v)
        if not dettagli:                       # per misurare l'appoggio: solo dita piatte
            pieghe, ventaglio, alluce = (0.0, 0.0, 0.0), 0.0, (0.0, 0.0)
        for n, apri, quanto in ((3, 0.0, 1.0), (2, segno, 0.92), (4, -segno, 0.92)):
            da_appiattire.append((f"Dito.{n}.{lato}", piatto, pieghe[0] * quanto, apri * ventaglio))
            metti(f"Dito.{n}.2.{lato}", x=pieghe[1] * quanto)
            metti(f"Dito.{n}.3.{lato}", x=pieghe[2] * quanto)
        metti(f"Dito.1.{lato}", x=alluce[0])
        metti(f"Dito.1.2.{lato}", x=alluce[1])

        # braccine e artigli delle mani
        metti("Braccio." + lato, x=-6 * onda(f), z=-segno * 2 * onda(f, 0.2))
        metti("Avambraccio." + lato, x=-12 - 4 * onda(f, 0.1))
        contrazione = max(0.0, rumore(t, 1.3 if lato == "L" else 2.9)) ** 2
        if az:                                  # nel ruggito: braccine avanti e artigli stretti
            contrazione = max(contrazione, az["ruggito"])
            metti("Braccio." + lato, x=-10 * az["ruggito"] - 4 * az["chino"])
        metti("Mano." + lato, x=4 * onda(f, 0.15))
        metti("DitoMano.1." + lato, x=10 + 30 * contrazione + 3 * onda(f, 0.2))
        metti("DitoMano.2." + lato, x=12 + 34 * contrazione + 3 * onda(f, 0.25))

    # ---- bacino: scende a ogni appoggio, rolla e ruota verso la zampa a terra
    peso = onda(fase, 0.25)                       # + quando il peso è sulla sinistra
    metti("Bacino", x=bacino_x, y=3.5 * peso, z=4.5 * onda(fase))
    quota = -0.025 * giu * FALCATA
    laterale = 0.012 * peso * FALCATA             # il bacino si sposta sopra la zampa d'appoggio

    # ---- respiro (ritmo suo)
    r = (1 - math.cos(TAU * t / RESPIRO_SECONDI)) / 2    # 0 = vuoto, 1 = pieno
    r *= 1 + 0.5 * fermo                                 # da fermo respira più a fondo
    if az:                                               # grande respiro prima del ruggito
        r = r * (1 - az["fiato"]) + 1.6 * az["fiato"] + 1.2 * az["ruggito"]
    gonfio = 0.035 * RESPIRO * r if dettagli else 0.0

    # ---- schiena: onda a S che sale verso il collo, più il respiro
    for i, osso in enumerate(("Colonna.1", "Colonna.2", "Colonna.3")):
        rit = 0.07 * (i + 1)
        metti(osso,
              x=0.9 * giu * (1 - 0.3 * i) - 1.2 * onda(fase * 2, 0.1 + rit) * 0.5 - 1.0 * r * RESPIRO * (i == 2),
              y=-1.3 * peso + 0.6 * onda(fase, rit + 0.1),
              z=-(1.6 + 0.4 * i) * onda(fase, rit) * (-1 if i == 1 else 1))   # S: le vertebre centrali in controfase
    # torace che si gonfia (scala sui lati), compensato sulle ossa sopra
    s1 = 1 + 0.4 * gonfio
    s2 = (1 + gonfio) / s1
    s3 = 1 / (1 + gonfio)
    scale["Colonna.1"] = (s1, 1.0, s1)
    scale["Colonna.2"] = (s2, 1.0, s2)
    scale["Colonna.3"] = (s3, 1.0, s3)

    # ---- testa: stabilizzata, più sguardo che vaga
    gira = SGUARDO * (14 * rumore(t, 0.7)) if dettagli else 0.0
    alza = SGUARDO * (5 * rumore(t, 2.2)) if dettagli else 0.0
    chino = rug = trem = scuote = 0.0
    if az:
        quieto = 1 - min(1.0, abs(az["gira"]) / 20 + az["ruggito"] + az["chino"])
        gira = gira * max(0.0, quieto) + az["gira"]
        alza = alza * max(0.0, quieto) + az["alza"]
        chino, rug, trem, scuote = az["chino"], az["ruggito"], az["tremito"], az["scuote"]
    # anticipo: collo e petto giù; ruggito: muso in alto e avanti, testa che trema
    for osso, cx in (("Colonna.3", 3 * chino - 2 * rug), ("Collo.1", 6 * chino + 5 * rug),
                     ("Collo.2", 4 * chino), ("Collo.3", -6 * rug)):
        metti(osso, x=cx)
    metti("Testa", x=6 * chino - 14 * rug, y=1.5 * trem, z=1.2 * trem + 7 * scuote)
    metti("Collo.3", z=4 * scuote)
    metti("Collo.1", x=1.5 * giu + 0.6 * r, z=-1.2 * onda(fase, 0.1) + 0.2 * gira)
    metti("Collo.2", x=1.0 * giu, z=-1.0 * onda(fase, 0.15) + 0.25 * gira)
    metti("Collo.3", x=-1.0 * giu + 0.3 * alza, z=-0.8 * onda(fase, 0.2) + 0.25 * gira)
    metti("Testa", x=-2.0 * giu - 0.7 * r + 0.7 * alza, y=0.08 * gira, z=0.6 * onda(fase, 0.3) + 0.3 * gira)

    # ---- bocca: socchiusa a ogni espirazione, ogni tanto uno sbuffo
    espira = campana((t / RESPIRO_SECONDI) % 1.0, 0.5, 1.0)
    bocca = 4 * espira if dettagli else 0.0
    if az:
        bocca = bocca * (1 - az["ruggito"]) + az["bocca"] + 2.5 * trem
    if dettagli and SBUFFI and not az and fermo < 0.5:
        ogni = 3 * RESPIRO_SECONDI                 # poi uno ogni 3 respiri
        inizio = 0.55 * DURATA - 0.6 * RESPIRO_SECONDI   # il primo cade a metà animazione
        u = ((t - inizio) % ogni) / RESPIRO_SECONDI + 1.5 if t >= inizio else 0.0
        if 1.5 < u < 2.4:                          # apre lentamente...
            bocca += 26 * liscio((u - 1.5) / 0.6)
            bocca += 3 * math.sin(TAU * u * 4) * (u < 2.1)   # tremito del labbro
            if u > 2.1:                            # ...e richiude di scatto
                bocca *= 1 - liscio((u - 2.1) / 0.3)
    metti("Mascella", x=BOCCA_CHIUSA + bocca)
    metti("Lingua", x=-0.3 * bocca)

    # ---- coda: contrappeso, onda che cresce verso la punta, frustata finale
    for i in range(1, 10):
        rit = 0.055 * i
        frusta = 1 + 0.6 * max(0, i - 6)
        metti(f"Coda.{i}",
              x=-1.2 * onda(fase * 2, 0.1 + rit) + 0.4 + 0.5 * rumore(t, 4.4 + i * 0.1),
              y=0.6 * onda(fase, rit + 0.1),
              z=-(1.5 + 0.35 * i) * onda(fase, rit) * frusta * 0.8 - 0.15 * i * rumore(t, 5.1))
        if az:                                  # coda alzata e tesa nel ruggito, poi un colpo
            metti(f"Coda.{i}", x=1.6 * rug - 0.6 * chino, z=0.25 * i * trem + 0.4 * i * scuote)
    # ---- dita appoggiate: orientamento vero della catena bacino-coscia-stinco-metatarso,
    #      così a terra il dito resta piatto qualunque cosa faccia la zampa sopra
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
        segue = orient(padre) @ RIPOSO[padre][0].inverted() @ riposo   # il dito se non fa niente
        q_piatto = (segue.inverted() @ riposo).to_quaternion()         # rotazione che lo rimette piatto
        q = Quaternion().slerp(q_piatto, piatto)
        q = q @ Euler((math.radians(piega), 0.0, math.radians(apri)), 'XYZ').to_quaternion()
        e = q.to_euler('XYZ')
        rot[nome] = (math.degrees(e.x), math.degrees(e.y), math.degrees(e.z))

    return rot, scale, quota, laterale


# ------------------------------------------------------------- zampe rifatte
# Le ossa delle dita vengono ricavate dalla forma vera del piede: gli artigli
# (pezzi separati del modello) danno la punta di ogni dito, l'asse del dito
# viene misurato sulla pelle. I pesi delle dita li calcolo dito per dito,
# senza che un dito tiri la pelle di quello accanto.
VERSIONE_ZAMPE = 2
GIUNTI = {2: (0.40, 0.72), 3: (0.42, 0.74), 4: (0.40, 0.72)}   # dove si piega ogni dito (frazione)
INIZIO_DITO = {2: 0.22, 3: 0.10, 4: 0.22}   # dove il dito si stacca dal piede (frazione dal metatarso)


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
    """Distanza da una catena di punti e posizione lungo la catena (in metri,
    negativa se il punto sta dietro l'inizio)."""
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
    """Ricostruisce le ossa delle dita dei piedi sulla forma vera del modello e
    ripulisce i pesi di zampe e cosce. Lo fa una volta sola."""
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
    nuove = {}      # nome -> (testa, coda, padre, attaccato)
    catene = {}     # (lato, dito) -> (punti, nomi)
    artigli = {}    # (lato, dito) -> indici dei vertici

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
                # porta ogni giunto al centro della carne del dito (non sulla linea dritta)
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

    # ---- ossa: via quelle vecchie, dentro quelle nuove
    prima = bpy.context.view_layer.objects.active
    if bpy.context.object is not None and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    eb = rig.data.edit_bones
    for b in list(eb):
        if re.fullmatch(r"Dito\.\d(\.\d)?\.[LR]", b.name):
            eb.remove(b)
    for nome, (h, t, padre, att) in nuove.items():     # in ordine: il padre esiste già
        b = eb.new(nome)
        b.head, b.tail = h, t
        b.align_roll(Vector((0, 0, -1)))   # asse X di lato: +X arriccia il dito verso il basso
        b.parent = eb[padre]
        b.use_connect = att
        b.use_deform = True
    bpy.ops.object.mode_set(mode='OBJECT')
    for nome in nuove:
        rig.pose.bones[nome].rotation_mode = 'XYZ'

    # ---- pesi del piede: quanto ogni punto appartiene al piede (metatarso + dita vecchie)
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
    # gli artigli seguono rigidi l'ultima falange del loro dito
    for k, comp in artigli.items():
        ultima = catene[k][1][-1]
        for g in gruppi:
            g.remove(comp)
        gruppi[ultima].add(comp, 1.0, 'REPLACE')

    # ---- cosce: la pelle della schiena, del petto e dell'altro lato non segue la zampa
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
        raise RuntimeError(f"Non trovo lo scheletro {NOME_RIG}")

    if rifai_zampe(rig):
        print("Zampe rifatte: ossa delle dita misurate sul modello, pesi di dita e cosce ripuliti")

    RIPOSO.clear()
    for b in rig.data.bones:
        RIPOSO[b.name] = (b.matrix_local.to_3x3(), b.parent.name if b.parent else None)

    m = rig.pose.bones.get("Mascella")       # la mascella deve poter salire per chiudersi
    if m:
        for c in m.constraints:
            if c.type == 'LIMIT_ROTATION':
                c.min_x = min(c.min_x, math.radians(BOCCA_CHIUSA - 5))

    if rig.animation_data is None:           # nuova action, quella vecchia resta salvata
        rig.animation_data_create()
    if rig.animation_data.action is not None:
        rig.animation_data.action.use_fake_user = True
    rig.animation_data.action = bpy.data.actions.new("Camminata_TRex")

    for pb in rig.pose.bones:
        pb.rotation_mode = 'XYZ'
        pb.rotation_euler = (0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)

    def asse_locale(pb, v):                  # una direzione del mondo nello spazio dell'osso
        return pb.bone.matrix_local.to_3x3().inverted() @ Vector(v)
    bacino = rig.pose.bones["Bacino"]
    radice = rig.pose.bones["Radice"]
    scala = rig.matrix_world.to_scale().z or 1.0
    C = FOTOGRAMMI_CICLO
    # linea del tempo: per ogni fotogramma (cicli fatti P, velocità v, secondi di sosta s)
    tempi = []
    if STORIA:
        for k in range(PASSI_PRIMA * C):
            tempi.append((k / C, 1.0, None))
        P0 = PASSI_PRIMA
        T2 = round(2 * 1.05 * C)               # rallenta: si ferma con i due piedi a terra
        T3 = round(SOSTA_SECONDI * fps)
        for j in range(T2):
            u = j / T2
            tempi.append((P0 + 1.05 * (1 - (1 - u) ** 2), 1 - u, (j - T2) / fps))
        P1 = P0 + 1.05
        for j in range(T3):
            tempi.append((P1, 0.0, j / fps))
        T4 = round(2 * 0.95 * C)               # riparte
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

    # 1) sul posto e senza artigli che affondano: serve per misurare l'appoggio vero
    chiavi(dettagli=False)   # (usa solo il primo ciclo per le misure)

    # 2) misura sul modello: quanto il piede sta sopra il pavimento e quanto va
    #    indietro mentre è appoggiato (così il piede non scivola e non galleggia)
    pelle = max((o for o in rig.children if o.type == 'MESH'), key=lambda o: len(o.data.vertices), default=None)
    alzo = [0.0] * FOTOGRAMMI_CICLO
    falcata = 0.0
    if pelle is not None:
        piede_y = {}
        polpastrello = None   # sempre lo stesso punto sotto il piede sinistro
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
        # in quel tratto il piede è a terra: il corpo deve avanzare quanto il piede va indietro
        falcata = (piede_y[fine_m] - piede_y[inizio_m]) / ((fine_m - inizio_m) / FOTOGRAMMI_CICLO)

    # 3) ora tutti i dettagli (sovrascrivono le chiavi di prova), altezza giusta e avanzamento
    chiavi(dettagli=True)
    partenza = rig.location.copy()
    avanti = Vector((0, -1, 0))   # il T-rex guarda verso -Y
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
    print(f"Camminata creata: {'storia con ruggito' if STORIA else f'{PASSI} cicli'}, "
          f"fotogrammi {INIZIO}-{INIZIO + totale} ({totale / fps:.1f} s), {falcata:.2f} m per ciclo")


main()
