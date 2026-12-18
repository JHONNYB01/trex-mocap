# Biomechanical skeleton for the T-rex (Tyrant_King_2 model).
#
# What it does:
#   - removes old skeletons and the old skin binding
#   - builds a new skeleton with the joints placed where they are
#     in the real animal: jaw hinge behind the eye, hip,
#     knee forward, ankle backwards, foot resting on the toes
#   - every bone has its X axis sideways: rotating on X = bending (up/down, forward/back)
#   - computes the body weights with Blender, then fixes head and jaw by hand:
#     everything below the mouth line goes with the jaw,
#     everything above with the head, with a soft transition at the corners
#   - teeth, claws, eyes and tongue are separate pieces: attaches them rigidly
#     to the right bone (upper teeth -> Testa, lower -> Mascella, ...)
#   - the jaw can only open (from 0 to 60 degrees)
#
# The measurements are taken from this model: they won't work with another dinosaur.

import bpy
import bmesh
import math
from mathutils import Vector

NOME_MESH = "Tyrant_King_2"
NOME_RIG = "Rig_TRex"

# Anatomical points measured on the model (metres, world coordinates).
# The dinosaur faces -Y; +X is its left side.
CERNIERA = Vector((0.0, -1.17, 0.885))      # jaw joint
MENTO = Vector((0.0, -1.445, 0.70))         # tip of the lower jaw
MUSO = Vector((0.0, -1.50, 0.93))           # tip of the snout
NUCA = Vector((0.0, -1.08, 0.99))           # where the head joins the neck
DENTE_SU = Vector((0.0, -1.50, 0.85))       # first upper tooth
DENTE_GIU = Vector((0.0, -1.433, 0.705))    # first lower tooth
LINGUA = (Vector((0.0, -1.24, 0.80)), Vector((0.0, -1.40, 0.765)))

# Left leg (+X); the right one is mirrored.
ANCA = Vector((0.15, -0.06, 0.80))
GINOCCHIO = Vector((0.205, -0.13, 0.50))
CAVIGLIA = Vector((0.212, 0.075, 0.25))
BASE_DITA = Vector((0.212, 0.015, 0.065))
DITA = {  # tip of each toe (where the claw starts)
    "Dito.2": Vector((0.11, -0.05, 0.03)),   # inner
    "Dito.3": Vector((0.228, -0.12, 0.032)),  # middle
    "Dito.4": Vector((0.355, -0.035, 0.036)),  # outer
}
ALLUCE = (Vector((0.19, 0.07, 0.11)), Vector((0.157, 0.105, 0.062)))

SPALLA = Vector((0.13, -0.77, 0.78))
GOMITO = Vector((0.14, -0.75, 0.665))
POLSO = Vector((0.13, -0.81, 0.595))
DITA_MANO = {
    "DitoMano.1": Vector((0.133, -0.885, 0.562)),
    "DitoMano.2": Vector((0.121, -0.868, 0.51)),
}

LIMITE_MASCELLA = math.radians(60)


def errore(msg):
    raise RuntimeError(msg)


# ---------------------------------------------------------------- preparation

def prepara():
    if bpy.context.object is not None and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    mesh = bpy.data.objects.get(NOME_MESH)
    if mesh is None or mesh.type != 'MESH':
        errore(f"Can't find the object {NOME_MESH}.")
    mw = mesh.matrix_world.copy()
    mesh.parent = None
    mesh.matrix_world = mw
    for m in list(mesh.modifiers):
        if m.type == 'ARMATURE':
            mesh.modifiers.remove(m)
    mesh.vertex_groups.clear()
    for o in [o for o in bpy.data.objects if o.type == 'ARMATURE']:
        dati = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if dati.users == 0:
            bpy.data.armatures.remove(dati)
    return mesh


def isole(mesh):
    """Splits the mesh into separate pieces. Returns (index of the main piece, list of pieces)."""
    bm = bmesh.new()
    bm.from_mesh(mesh.data)
    bm.verts.ensure_lookup_table()
    gruppo = [-1] * len(bm.verts)
    pezzi = []
    for v in bm.verts:
        if gruppo[v.index] >= 0:
            continue
        k = len(pezzi)
        pila, comp = [v], []
        gruppo[v.index] = k
        while pila:
            x = pila.pop()
            comp.append(x.index)
            for e in x.link_edges:
                y = e.other_vert(x)
                if gruppo[y.index] < 0:
                    gruppo[y.index] = k
                    pila.append(y)
        pezzi.append(comp)
    bm.free()
    principale = max(range(len(pezzi)), key=lambda i: len(pezzi[i]))
    return principale, pezzi


# ------------------------------------------------------------ back line

def profilo_mediano(punti):
    """For each slice along Y: minimum and maximum body height on the centre line."""
    fette = {}
    for p in punti:
        if abs(p.x) < 0.03:
            k = round(p.y / 0.05)
            lo, hi = fette.get(k, (9e9, -9e9))
            fette[k] = (min(lo, p.z), max(hi, p.z))

    def at(y):
        k0 = math.floor(y / 0.05)
        a, b = fette.get(k0), fette.get(k0 + 1)
        if a is None or b is None:
            return a or b
        t = y / 0.05 - k0
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    return at


def z_spina(prof, y):
    lo, hi = prof(y)
    if y > 0.15:            # tail: vertebrae in the middle
        return lo + 0.55 * (hi - lo)
    if y > -0.7:            # trunk: vertebrae high up, under the back
        return hi - 0.32 * (hi - lo)
    return lo + 0.6 * (hi - lo)  # neck


# ------------------------------------------------------------------- skeleton

def crea_scheletro(mesh, punti_corpo):
    prof = profilo_mediano(punti_corpo)
    dati = bpy.data.armatures.new(NOME_RIG)
    rig = bpy.data.objects.new(NOME_RIG, dati)
    bpy.context.scene.collection.objects.link(rig)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    eb = dati.edit_bones

    def osso(nome, testa, coda, padre=None, attaccato=False, deform=True):
        b = eb.new(nome)
        b.head, b.tail = Vector(testa), Vector(coda)
        d = (b.tail - b.head).normalized()
        lato = Vector((1, 0, 0))
        if abs(d.dot(lato)) > 0.9:        # bone almost horizontal, sideways
            b.align_roll(Vector((0, 0, 1)))
        else:
            b.align_roll(lato.cross(d))    # so the bone's X axis points sideways
        if padre is not None:
            b.parent = eb[padre]
            b.use_connect = attaccato
        b.use_deform = deform
        return b

    def P(y):
        return Vector((0.0, y, z_spina(prof, y)))

    osso("Radice", (0, 0.0, 0.0), (0, -0.35, 0.0), deform=False)

    # spine: hip -> shoulders -> neck -> head
    ys = [0.0, -0.25, -0.40, -0.55, -0.70]
    osso("Bacino", P(ys[0]), P(ys[1]), "Radice")
    prec = "Bacino"
    for i in range(1, 4):
        osso(f"Colonna.{i}", P(ys[i]), P(ys[i + 1]), prec, True)
        prec = f"Colonna.{i}"
    yc = [-0.70, -0.83, -0.96]
    punti_collo = [P(y) for y in yc] + [NUCA]
    for i in range(3):
        osso(f"Collo.{i + 1}", punti_collo[i], punti_collo[i + 1], prec, True)
        prec = f"Collo.{i + 1}"
    osso("Testa", NUCA, MUSO, prec, True)
    osso("Mascella", CERNIERA, MENTO, "Testa")
    osso("Lingua", LINGUA[0], LINGUA[1], "Mascella")

    # tail: from the pelvis to the tip, bones getting shorter
    yt = [0.0, 0.25, 0.48, 0.70, 0.90, 1.08, 1.25, 1.42, 1.58, 1.78]
    prec = "Bacino"
    for i in range(len(yt) - 1):
        testa = P(yt[i]) if i else P(0.0)
        osso(f"Coda.{i + 1}", testa, P(yt[i + 1]), prec, i > 0)
        prec = f"Coda.{i + 1}"

    # legs and little arms, left (.L = +X) and right (.R = -X)
    for s, suf in ((1, ".L"), (-1, ".R")):
        def m(v):
            return Vector((v.x * s, v.y, v.z))
        osso("Coscia" + suf, m(ANCA), m(GINOCCHIO), "Bacino")
        osso("Stinco" + suf, m(GINOCCHIO), m(CAVIGLIA), "Coscia" + suf, True)
        osso("Metatarso" + suf, m(CAVIGLIA), m(BASE_DITA), "Stinco" + suf, True)
        for nome, punta in DITA.items():
            osso(nome + suf, m(BASE_DITA), m(punta), "Metatarso" + suf)
        osso("Dito.1" + suf, m(ALLUCE[0]), m(ALLUCE[1]), "Metatarso" + suf)

        osso("Braccio" + suf, m(SPALLA), m(GOMITO), "Colonna.3")
        osso("Avambraccio" + suf, m(GOMITO), m(POLSO), "Braccio" + suf, True)
        mano_fine = m(POLSO) + (m(DITA_MANO["DitoMano.1"]) - m(POLSO)) * 0.45
        osso("Mano" + suf, m(POLSO), mano_fine, "Avambraccio" + suf, True)
        for nome, punta in DITA_MANO.items():
            osso(nome + suf, mano_fine, m(punta), "Mano" + suf)

    bpy.ops.object.mode_set(mode='OBJECT')

    # the jaw can only open: X rotation from 0 to 60 degrees
    pb = rig.pose.bones["Mascella"]
    c = pb.constraints.new('LIMIT_ROTATION')
    c.owner_space = 'LOCAL'
    c.use_limit_x = c.use_limit_y = c.use_limit_z = True
    c.min_x, c.max_x = 0.0, LIMITE_MASCELLA
    c.min_y = c.max_y = c.min_z = c.max_z = 0.0

    for pb in rig.pose.bones:   # rotations in degrees, easier to read
        pb.rotation_mode = 'XYZ'
    dati.show_names = True
    dati.display_type = 'OCTAHEDRAL'
    rig.show_in_front = True
    return rig


# ----------------------------------------------------------------------- weights

def pesi_automatici(rig, mesh, indici_corpo):
    """Blender weights computed only on the body (without teeth, claws, eyes)."""
    sc = bpy.context.scene
    bm = bmesh.new()
    bm.from_mesh(mesh.data)
    tieni = set(indici_corpo)
    strato = bm.verts.layers.int.new("orig")
    for v in bm.verts:
        v[strato] = v.index
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.index not in tieni], context='VERTS')
    tmp_me = bpy.data.meshes.new("_corpo_tmp")
    bm.to_mesh(tmp_me)
    orig = [v[strato] for v in bm.verts]
    bm.free()
    tmp_me.transform(mesh.matrix_world)

    deform = [b.name for b in rig.data.bones if b.use_deform]
    risultato, mancanti = None, deform
    for f in (1.0, 10.0, 100.0):
        corpo = bpy.data.objects.new("_corpo_tmp", tmp_me.copy())
        arm = bpy.data.objects.new("_rig_tmp", rig.data.copy())
        sc.collection.objects.link(corpo)
        sc.collection.objects.link(arm)
        if f != 1.0:
            S = __import__("mathutils").Matrix.Scale(f, 4)
            corpo.data.transform(S)
            arm.data.transform(S)
        for o in bpy.context.selected_objects:
            o.select_set(False)
        corpo.select_set(True)
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.parent_set(type='ARMATURE_AUTO')
        nomi = {vg.index: vg.name for vg in corpo.vertex_groups}
        pesi = [dict() for _ in corpo.data.vertices]
        for v in corpo.data.vertices:
            for g in v.groups:
                if g.weight > 0.001:
                    pesi[v.index][nomi[g.group]] = g.weight
        usati = {n for p in pesi for n in p}
        mancanti = [n for n in deform if n not in usati and n not in ("Lingua",)
                    and not n.startswith(("Dito", "DitoMano"))]
        d_arm, d_corpo = arm.data, corpo.data
        bpy.data.objects.remove(corpo, do_unlink=True)
        bpy.data.objects.remove(arm, do_unlink=True)
        bpy.data.meshes.remove(d_corpo)
        bpy.data.armatures.remove(d_arm)
        risultato = pesi
        if not mancanti:
            break
    bpy.data.meshes.remove(tmp_me)
    return {orig[i]: risultato[i] for i in range(len(orig))}, mancanti


def smooth01(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def angolo(p):
    """Angle of the point seen from the hinge, in the profile plane (0 = straight ahead)."""
    return math.atan2(p.z - CERNIERA.z, -(p.y - CERNIERA.y))


ANG_SU = angolo(DENTE_SU)
ANG_GIU = angolo(DENTE_GIU)
ANG_BOCCA = (ANG_SU + ANG_GIU) / 2


def quota_mascella(p):
    """How much a point of the head should follow the jaw (0..1)."""
    sotto = smooth01((ANG_BOCCA + math.radians(3) - angolo(p)) / math.radians(6))
    # in front of the hinge everything counts; behind the hinge (throat, inside
    # of the mouth going into the neck) the jaw no longer pulls
    davanti = smooth01((CERNIERA.y + 0.01 - p.y) / 0.05)
    return sotto * davanti


def correggi_testa(pesi, punto):
    """Redoes the Testa/Mascella split using the mouth line."""
    for i, w in pesi.items():
        p = punto[i]
        if p.y > CERNIERA.y + 0.15:
            # far from the head the jaw and tongue must not pull
            # (Blender sometimes puts stray weights on the throat)
            pesi[i] = {n: x for n, x in w.items() if n not in ("Mascella", "Lingua")} \
                or {"Testa": 1.0}
            continue
        rigido = smooth01((CERNIERA.y + 0.02 - p.y) / 0.08)  # 1 = head/jaw only
        testa_tot = w.get("Testa", 0.0) + w.get("Mascella", 0.0) + w.get("Lingua", 0.0)
        altri = {n: x for n, x in w.items() if n not in ("Testa", "Mascella", "Lingua")}
        somma_altri = sum(altri.values())
        testa_tot = testa_tot + (somma_altri * rigido)
        scala_altri = 1.0 - rigido
        j = quota_mascella(p)
        nuovo = {n: x * scala_altri for n, x in altri.items()}
        nuovo["Mascella"] = testa_tot * j
        nuovo["Testa"] = testa_tot * (1 - j)
        pesi[i] = nuovo


def segmento_dist(p, a, b):
    ab = b - a
    t = max(0.0, min(1.0, (p - a).dot(ab) / max(ab.length_squared, 1e-12)))
    return (p - (a + ab * t)).length


def osso_per_pezzo(rig, centro):
    """Chooses the bone to attach a separate piece to (tooth, claw, eye...)."""
    if centro.y < CERNIERA.y + 0.05 and centro.z > 0.6:   # in the head
        if angolo(centro) < ANG_BOCCA and centro.y < CERNIERA.y:
            if segmento_dist(centro, *LINGUA) < 0.035 and abs(centro.x) < 0.04:
                return "Lingua"
            return "Mascella"
        return "Testa"
    migliore, dmin = None, 9e9
    for b in rig.data.bones:
        if not b.use_deform:
            continue
        d = segmento_dist(centro, b.head_local, b.tail_local)
        if d < dmin:
            migliore, dmin = b.name, d
    return migliore


def normalizza(w, max_ossa=4, soglia=0.01):
    w = {n: x for n, x in w.items() if x > soglia}
    w = dict(sorted(w.items(), key=lambda kv: -kv[1])[:max_ossa])
    s = sum(w.values())
    return {n: x / s for n, x in w.items()} if s > 0 else {}


def applica_pesi(rig, mesh):
    mw = mesh.matrix_world
    punto = [mw @ v.co for v in mesh.data.vertices]
    principale, pezzi = isole(mesh)
    corpo = pezzi[principale]
    pesi, mancanti = pesi_automatici(rig, mesh, corpo)
    correggi_testa(pesi, punto)

    pezzi_attaccati = {}
    for k, comp in enumerate(pezzi):
        if k == principale:
            continue
        centro = sum((punto[i] for i in comp), Vector()) / len(comp)
        nome = osso_per_pezzo(rig, centro)
        pezzi_attaccati[nome] = pezzi_attaccati.get(nome, 0) + 1
        for i in comp:
            pesi[i] = {nome: 1.0}

    gruppi = {}
    for b in rig.data.bones:
        if b.use_deform:
            gruppi[b.name] = mesh.vertex_groups.new(name=b.name)
    for i, w in pesi.items():
        for n, x in normalizza(w).items():
            gruppi[n].add([i], x, 'REPLACE')

    mod = mesh.modifiers.new("Armature", 'ARMATURE')
    mod.object = rig
    mod.use_deform_preserve_volume = True   # folds don't deflate
    mw_mesh = mesh.matrix_world.copy()
    mesh.parent = rig
    mesh.matrix_parent_inverse = rig.matrix_world.inverted()
    mesh.matrix_world = mw_mesh
    return mancanti, pezzi_attaccati, len(pezzi) - 1


def main():
    mesh = prepara()
    mw = mesh.matrix_world
    principale, pezzi = isole(mesh)
    punti_corpo = [mw @ mesh.data.vertices[i].co for i in pezzi[principale]]
    rig = crea_scheletro(mesh, punti_corpo)
    mancanti, attaccati, n_pezzi = applica_pesi(rig, mesh)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    righe = [f"Skeleton {NOME_RIG}: {len(rig.data.bones)} bones.",
             f"{n_pezzi} separate pieces attached rigidly (teeth, claws, eyes...)."]
    if mancanti:
        righe.append("Bones without weights on the body: " + ", ".join(mancanti))
    else:
        righe.append("All bones move the skin.")
    print("\n".join(righe))
    print("Pieces per bone:", dict(sorted(attaccati.items(), key=lambda kv: -kv[1])))
    return righe


if __name__ == "__main__":
    try:
        righe = main()
        titolo, icona = "Skeleton ready", 'CHECKMARK'
    except RuntimeError as e:
        righe, titolo, icona = [str(e)], "Error", 'ERROR'
        print("ERROR:", e)
    if not bpy.app.background and bpy.context.window is not None:
        def disegna(self, context):
            for r in righe:
                self.layout.label(text=r)
        bpy.context.window_manager.popup_menu(disegna, title=titolo, icon=icona)
