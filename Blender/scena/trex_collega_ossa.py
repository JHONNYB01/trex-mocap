# Dà i nomi e collega le ossa dello scheletro del T-rex.
#
# Come si usa:
#   1. Salva il file .blend (così puoi sempre tornare indietro).
#   2. Seleziona lo scheletro (Armature) nell'Outliner.
#   3. Scheda Scripting -> Open -> questo file -> Run Script (triangolo ▶).
#
# Lo script capisce da solo dov'è ogni osso guardando la sua posizione:
# coda, colonna, collo, testa, mascella, gambe e braccine (.L / .R).
# Mette i padri con "Keep Offset" e gira le ossa che puntano al contrario.
# Non tocca il modello del dinosauro.

import bpy
import math
from mathutils import Vector
from statistics import median


def errore(msg):
    raise RuntimeError(msg)


def trova_armatura():
    ob = bpy.context.view_layer.objects.active
    if ob is not None and ob.type == 'ARMATURE':
        return ob
    arms = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
    if len(arms) == 1:
        return arms[0]
    errore("Seleziona lo scheletro (clic su Armature nell'Outliner) e riprova.")


def dist_punto_segmento(p, a, b):
    ab = b - a
    l2 = ab.length_squared
    if l2 == 0:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / l2))
    return (p - (a + ab * t)).length


def main():
    arm = trova_armatura()
    vl = bpy.context.view_layer
    if bpy.context.object is not None and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in bpy.context.selected_objects:
        o.select_set(False)
    arm.select_set(True)
    vl.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')

    eb = arm.data.edit_bones
    ossa = list(eb)
    n = len(ossa)
    if n < 10:
        errore(f"Ho trovato solo {n} ossa: hai unito tutti gli scheletri con Ctrl+J?")

    M = arm.matrix_world
    seg = [(M @ b.head, M @ b.tail) for b in ossa]
    mid = [(a + b) / 2 for a, b in seg]
    L = median([(b - a).length for a, b in seg])

    def d(i, j):
        return min((p - q).length for p in seg[i] for q in seg[j])

    # --- Asse lungo (testa-coda) e asse laterale (fianco-fianco)
    # (direzione principale delle ossa viste dall'alto)
    pts = [p for s in seg for p in s]
    cx = sum(p.x for p in pts) / len(pts)
    cy = sum(p.y for p in pts) / len(pts)
    sxx = sum((p.x - cx) ** 2 for p in pts)
    syy = sum((p.y - cy) ** 2 for p in pts)
    sxy = sum((p.x - cx) * (p.y - cy) for p in pts)
    ang = 0.5 * math.atan2(2 * sxy, sxx - syy)
    U = Vector((math.cos(ang), math.sin(ang), 0.0))   # asse lungo
    W = Vector((-math.sin(ang), math.cos(ang), 0.0))  # asse laterale

    def plat(p):
        return p.dot(W)
    centro_lat = (max(plat(p) for p in pts) + min(plat(p) for p in pts)) / 2
    off = [abs(plat(m) - centro_lat) for m in mid]
    Moff = max(off)
    if Moff < 1e-6:
        errore("Tutte le ossa sono al centro: non trovo gambe e braccia.")

    centrali = [i for i in range(n) if off[i] < 0.25 * Moff]
    laterali = [i for i in range(n) if i not in centrali]
    lato_pos = [i for i in laterali if plat(mid[i]) > centro_lat]
    lato_neg = [i for i in laterali if plat(mid[i]) <= centro_lat]

    # --- Per ogni lato: separa gamba e braccio (gruppi di ossa vicine)
    def gruppi(indici, tol):
        padre = {i: i for i in indici}

        def radice(i):
            while padre[i] != i:
                i = padre[i]
            return i
        for a in indici:
            for b in indici:
                if a < b and d(a, b) < tol:
                    padre[radice(a)] = radice(b)
        g = {}
        for i in indici:
            g.setdefault(radice(i), []).append(i)
        return list(g.values())

    def gamba_e_braccio(indici, nome_lato):
        for f in [0.1 * k for k in range(1, 21)]:
            g = gruppi(indici, f * L)
            if len(g) == 2:
                g.sort(key=lambda gr: min(min(seg[i][0].z, seg[i][1].z) for i in gr))
                return g[0], g[1]  # gamba = la più bassa
        errore(f"Sul lato {nome_lato} non riesco a separare gamba e braccio. "
               "Controlla che ogni lato abbia una gamba e un braccio.")

    gamba_p, braccio_p = gamba_e_braccio(lato_pos, "+")
    gamba_n, braccio_n = gamba_e_braccio(lato_neg, "-")

    # --- Dove guarda il dinosauro: le braccine stanno davanti alle gambe
    def media(indici):
        return sum(mid[i].dot(U) for i in indici) / len(indici)
    segno = 1.0 if media(braccio_p + braccio_n) > media(gamba_p + gamba_n) else -1.0
    avanti = U * segno
    sinistra = Vector((0, 0, 1)).cross(avanti)  # sinistra del dinosauro

    def fc(p):  # quanto è avanti un punto
        return p.dot(avanti)

    suff_pos = ".L" if sinistra.dot(W) > 0 else ".R"
    suff_neg = ".R" if suff_pos == ".L" else ".L"

    # --- Testa e mascella: le due ossa centrali più avanti
    if len(centrali) < 5:
        errore("Ho trovato troppe poche ossa al centro del corpo (colonna, collo, testa, coda).")
    davanti = sorted(centrali, key=lambda i: max(fc(seg[i][0]), fc(seg[i][1])), reverse=True)
    a, b = davanti[0], davanti[1]
    testa, mascella = (a, b) if mid[a].z >= mid[b].z else (b, a)

    # --- Fianchi: dove partono le gambe
    def cima(gr):
        return max((p for i in gr for p in seg[i]), key=lambda p: p.z)
    anca = (cima(gamba_p) + cima(gamba_n)) / 2
    anca -= W * (plat(anca) - centro_lat)

    # --- Catena centrale: dalla testa si cammina di osso in osso fino alla coda
    resto = [i for i in centrali if i not in (testa, mascella)]
    ordine = [testa]
    while resto:
        j = min(resto, key=lambda r: d(ordine[-1], r))
        ordine.append(j)
        resto.remove(j)
    k = min(range(1, len(ordine)), key=lambda t: (mid[ordine[t]] - anca).length)
    bacino = ordine[k]
    colonna = list(reversed(ordine[1:k]))  # dal bacino verso la testa
    coda = ordine[k + 1:]

    def catena(gr, inizio):
        resto = list(gr)
        resto.remove(inizio)
        out = [inizio]
        while resto:
            j = min(resto, key=lambda r: d(out[-1], r))
            out.append(j)
            resto.remove(j)
        return out

    def catena_migliore(gr):
        # prova a partire da ogni osso e tiene la catena con i giunti più vicini
        return min((catena(gr, s) for s in gr),
                   key=lambda c: sum(d(c[t], c[t + 1]) for t in range(len(c) - 1)))

    def dist_da(i, gruppo):
        return min(dist_punto_segmento(p, *seg[s]) for p in seg[i] for s in gruppo)

    def gamba_ordinata(gr):
        c = catena_migliore(gr)
        alto = lambda i: max(seg[i][0].z, seg[i][1].z)
        return c if alto(c[0]) >= alto(c[-1]) else c[::-1]

    # --- Nomi e padri
    nomi, padri = {}, {}
    nomi[bacino] = "Bacino"
    padri[bacino] = None

    prec = bacino
    nc = len(colonna)
    n_collo = 2 if nc >= 3 else 0
    for t, i in enumerate(colonna):
        if t < nc - n_collo:
            nomi[i] = f"Colonna.{t + 1}"
        else:
            nomi[i] = f"Collo.{t - (nc - n_collo) + 1}"
        padri[i] = prec
        prec = i
    nomi[testa] = "Testa"
    padri[testa] = prec
    nomi[mascella] = "Mascella"
    padri[mascella] = testa

    prec = bacino
    for t, i in enumerate(coda):
        nomi[i] = f"Coda.{t + 1}"
        padri[i] = prec
        prec = i

    spina = [bacino] + colonna[:nc - n_collo]

    def braccio_ordinato(gr):
        c = catena_migliore(gr)
        return c if dist_da(c[0], spina) <= dist_da(c[-1], spina) else c[::-1]
    for gr_gamba, gr_braccio, suff in ((gamba_p, braccio_p, suff_pos), (gamba_n, braccio_n, suff_neg)):
        nomi_gamba = ["Coscia", "Stinco", "Metatarso", "Dita"]
        prec = bacino
        for t, i in enumerate(gamba_ordinata(gr_gamba)):
            base = nomi_gamba[t] if t < len(nomi_gamba) else f"Gamba.{t + 1}"
            nomi[i] = base + suff
            padri[i] = prec
            prec = i
        nomi_braccio = ["Braccio", "Avambraccio", "Mano"]
        br = braccio_ordinato(gr_braccio)
        prec = min(spina, key=lambda s: dist_da(br[0], [s]))
        for t, i in enumerate(br):
            base = nomi_braccio[t] if t < len(nomi_braccio) else f"DitoMano.{t - 2}"
            nomi[i] = base + suff
            padri[i] = prec
            prec = i

    if len(nomi) != n:
        errore("Qualche osso non è stato riconosciuto: nessuna modifica fatta.")

    # --- Applica: gira le ossa al contrario, poi nomi, poi padri
    for i, b in enumerate(ossa):
        h, t = seg[i]
        p = padri[i]
        if p is None or i == mascella:
            giusto = fc(h) <= fc(t)  # bacino e mascella partono da dietro
        else:
            pa, pb = seg[p]
            giusto = dist_punto_segmento(h, pa, pb) <= dist_punto_segmento(t, pa, pb)
        if not giusto:
            hl, tl = b.head.copy(), b.tail.copy()
            b.head, b.tail = tl, hl

    for i, b in enumerate(ossa):
        b.use_connect = False
        b.parent = None
        b.name = f"_tmp_{i}"
    for i, b in enumerate(ossa):
        b.name = nomi[i]
    for i, b in enumerate(ossa):
        if padri[i] is not None:
            b.parent = ossa[padri[i]]

    bpy.ops.object.mode_set(mode='OBJECT')
    arm.data.show_names = True
    arm.show_in_front = True

    righe = [f"{len(nomi)} ossa collegate.",
             f"Colonna {nc - n_collo}, collo {n_collo}, coda {len(coda)}.",
             f"Gambe {len(gamba_p)}+{len(gamba_n)}, braccine {len(braccio_p)}+{len(braccio_n)}.",
             "Controlla i nomi nella vista 3D."]
    print("\n".join(righe))
    return righe


def mostra(righe, titolo, icona):
    def disegna(self, context):
        for r in righe:
            self.layout.label(text=r)
    if bpy.app.background or bpy.context.window is None:
        return
    try:
        bpy.context.window_manager.popup_menu(disegna, title=titolo, icon=icona)
    except Exception:
        pass


try:
    mostra(main(), "Scheletro T-rex pronto", 'CHECKMARK')
except RuntimeError as e:
    if bpy.context.object is not None and bpy.context.object.mode == 'EDIT':
        bpy.ops.object.mode_set(mode='OBJECT')
    print("ERRORE:", e)
    mostra([str(e)], "Non ho modificato niente", 'ERROR')
