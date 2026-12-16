# Ricollega la pelle del T-rex allo scheletro, in modo pulito.
#
# PRIMA di lanciarlo: Edit -> Undo History e torna al punto in cui lo
# scheletro era dentro il dinosauro. Poi salva il file (Cmd+S).
#
# Come si usa: scheda Scripting -> Open -> questo file -> Run Script (▶).
#
# Cosa fa:
#   1. rimette lo scheletro in posa di riposo
#   2. stacca il dinosauro dallo scheletro e toglie il vecchio collegamento
#   3. azzera rotazione e scala di entrambi (senza spostare niente)
#   4. divide l'osso Colonna.1 in Colonna.1 + Collo.1 + Collo.2 (se manca il collo)
#   5. collega tutte le dita dei piedi al Metatarso e le chiama Dito.1/2/3
#   6. unisce i punti doppi del dinosauro
#   7. ricollega con "Automatic Weights"; se Blender fallisce, riprova
#      ingrandendo tutto x10 e x100 (il trucco della scala) e poi rimpicciolisce.

import bpy
import bmesh
import re
from mathutils import Matrix, Vector


def errore(msg):
    raise RuntimeError(msg)


def trova_oggetti():
    scena = bpy.context.scene
    arms = [o for o in scena.objects if o.type == 'ARMATURE']
    if len(arms) != 1:
        errore(f"Mi aspetto uno scheletro solo, ne ho trovati {len(arms)}.")
    arm = arms[0]
    meshes = [o for o in scena.objects if o.type == 'MESH']
    if not meshes:
        errore("Non trovo il modello del dinosauro.")
    legati = [o for o in meshes if o.parent == arm or
              any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)]
    if len(legati) == 1:
        return arm, legati[0]
    if "Tyrant_King_2" in scena.objects:
        return arm, scena.objects["Tyrant_King_2"]
    return arm, max(meshes, key=lambda o: len(o.data.vertices))


def controlla_scheletro_dentro(arm, mesh):
    mw = mesh.matrix_world
    pts = [mw @ v.co for v in mesh.data.vertices]
    lo = Vector((min(p[k] for p in pts) for k in range(3)))
    hi = Vector((max(p[k] for p in pts) for k in range(3)))
    marg = (hi - lo) * 0.05
    lo, hi = lo - marg, hi + marg
    aw = arm.matrix_world
    estremi = [aw @ p for b in arm.data.bones for p in (b.head_local, b.tail_local)]
    dentro = sum(all(lo[k] <= p[k] <= hi[k] for k in range(3)) for p in estremi)
    if dentro < 0.85 * len(estremi):
        errore("Lo scheletro esce dal dinosauro. Fai prima Edit > Undo History "
               "e torna a quando le ossa erano dentro il corpo.")


def modo_oggetto(attivo):
    vl = bpy.context.view_layer
    if bpy.context.object is not None and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in bpy.context.selected_objects:
        o.select_set(False)
    attivo.hide_set(False)
    attivo.select_set(True)
    vl.objects.active = attivo


def posa_di_riposo(arm):
    for pb in arm.pose.bones:
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.rotation_axis_angle = (0, 0, 1, 0)
        pb.scale = (1, 1, 1)


def stacca(mesh, arm, nomi_ossa):
    mw = mesh.matrix_world.copy()
    mesh.parent = None
    mesh.matrix_world = mw
    for m in list(mesh.modifiers):
        if m.type == 'ARMATURE':
            mesh.modifiers.remove(m)
    for vg in list(mesh.vertex_groups):
        if vg.name in nomi_ossa:
            mesh.vertex_groups.remove(vg)


def azzera_trasformazioni(arm, mesh):
    if mesh.data.users > 1:
        mesh.data = mesh.data.copy()
    mw = mesh.matrix_world.copy()
    mesh.data.transform(mw, shape_keys=True)
    mesh.matrix_world = Matrix.Identity(4)
    figli = {o: o.matrix_world.copy() for o in arm.children}
    aw = arm.matrix_world.copy()
    arm.data.transform(aw)
    arm.matrix_world = Matrix.Identity(4)
    bpy.context.view_layer.update()
    for o, w in figli.items():  # altri oggetti attaccati allo scheletro restano dove sono
        o.matrix_world = w


def sistema_ossa(arm):
    """Divide il collo e collega le dita. Restituisce cosa ha fatto."""
    fatto = []
    modo_oggetto(arm)
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm.data.edit_bones

    # --- Collo
    ha_collo = any(b.name.startswith("Collo") for b in eb)
    colonne = [b for b in eb if b.name.startswith("Colonna.")]
    testa = eb.get("Testa")
    col1 = eb.get("Colonna.1")
    if not ha_collo and len(colonne) == 1 and col1 is not None and testa is not None \
            and testa.parent == col1:
        h, t = col1.head.copy(), col1.tail.copy()
        dvec = t - h
        col1.tail = h + dvec * 0.5
        c1 = eb.new("Collo.1")
        c1.head, c1.tail, c1.roll = h + dvec * 0.5, h + dvec * 0.75, col1.roll
        c1.parent, c1.use_connect = col1, True
        c2 = eb.new("Collo.2")
        c2.head, c2.tail, c2.roll = h + dvec * 0.75, t, col1.roll
        c2.parent, c2.use_connect = c1, True
        testa.use_connect = False
        testa.parent = c2
        fatto.append("Collo diviso in Colonna.1 + Collo.1 + Collo.2")

    # --- Dita dei piedi
    for s in ("L", "R"):
        met = eb.get(f"Metatarso.{s}")
        if met is None:
            continue
        cand = [b for b in eb if re.fullmatch(rf"(Dita|Dito\.\d+(\.\d+)?|Gamba\.\d+)\.{s}(\.\d+)?", b.name)]
        lung = max(met.length, 1e-6)
        dita = []
        for b in cand:
            vicino = min((b.head - met.tail).length, (b.tail - met.tail).length)
            if vicino < 0.8 * lung:
                dita.append(b)

        def ordine(b):
            m = re.search(r"\.(\d+)\.", b.name)
            return (0 if b.name.startswith("Dita") else 1, int(m.group(1)) if m else 0)
        dita.sort(key=ordine)
        for k, b in enumerate(dita):
            if (b.tail - met.tail).length < (b.head - met.tail).length:
                hh, tt = b.head.copy(), b.tail.copy()
                b.head, b.tail = tt, hh
            b.use_connect = False
            b.parent = met
            b.name = f"_dito_tmp_{s}_{k}"
        mano = eb.get(f"Mano.{s}")
        if mano is not None:  # le dita della mano si chiamano DitoMano
            dm = [b for b in eb if b.parent == mano]
            for k, b in enumerate(dm):
                b.name = f"_ditomano_tmp_{s}_{k}"
            for k, b in enumerate(dm):
                b.name = f"DitoMano.{k + 1}.{s}"
        for k, b in enumerate(dita):
            b.name = f"Dito.{k + 1}.{s}"
        if dita:
            fatto.append(f"{len(dita)} dita del piede .{s} collegate al Metatarso")

    bpy.ops.object.mode_set(mode='OBJECT')
    return fatto


def unisci_punti_doppi(mesh):
    bm = bmesh.new()
    bm.from_mesh(mesh.data)
    prima = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0001)
    dopo = len(bm.verts)
    bm.to_mesh(mesh.data)
    bm.free()
    mesh.data.update()
    return prima - dopo


def ossa_senza_pesi(arm, mesh):
    deform = [b.name for b in arm.data.bones if b.use_deform]
    idx = {vg.index: vg.name for vg in mesh.vertex_groups}
    con_peso = set()
    for v in mesh.data.vertices:
        for g in v.groups:
            if g.weight > 0.001 and g.group in idx:
                con_peso.add(idx[g.group])
    return [n for n in deform if n not in con_peso]


def collega(arm, mesh):
    modo_oggetto(arm)
    mesh.hide_set(False)
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type='ARMATURE_AUTO')
    return ossa_senza_pesi(arm, mesh)


def scala_entrambi(arm, mesh, f):
    S = Matrix.Scale(f, 4)
    mesh.data.transform(S, shape_keys=True)
    arm.data.transform(S)


def main():
    arm, mesh = trova_oggetti()
    modo_oggetto(arm)
    controlla_scheletro_dentro(arm, mesh)

    nomi_ossa = {b.name for b in arm.data.bones} | {
        "Dita.L", "Dita.R"} | {f"Gamba.{k}.{s}" for k in range(1, 10) for s in "LR"}
    posa_di_riposo(arm)
    stacca(mesh, arm, nomi_ossa)
    azzera_trasformazioni(arm, mesh)
    righe = sistema_ossa(arm)
    tolti = unisci_punti_doppi(mesh)
    righe.append(f"Punti doppi uniti: {tolti}")

    senza = collega(arm, mesh)
    tentativo = "normale"
    for f in (10, 100):
        if not senza:
            break
        tutte = {b.name for b in arm.data.bones}
        stacca(mesh, arm, tutte)
        scala_entrambi(arm, mesh, f)
        senza = collega(arm, mesh)
        scala_entrambi(arm, mesh, 1 / f)
        tentativo = f"con il trucco della scala x{f}"

    arm.data.show_names = True
    arm.show_in_front = True
    modo_oggetto(arm)

    righe.append(f"Pelle collegata ({tentativo}).")
    if senza:
        righe.append("Ossa ancora senza pesi: " + ", ".join(senza))
        righe.append("Mandami questo elenco.")
        titolo, icona = "Fatto, ma con qualche problema", 'ERROR'
    else:
        righe.append("Tutte le ossa muovono la pelle.")
        titolo, icona = "Pelle collegata", 'CHECKMARK'
    print("\n".join(righe))
    return righe, titolo, icona


def mostra(righe, titolo, icona):
    if bpy.app.background or bpy.context.window is None:
        return

    def disegna(self, context):
        for r in righe:
            self.layout.label(text=r)
    try:
        bpy.context.window_manager.popup_menu(disegna, title=titolo, icon=icona)
    except Exception:
        pass


try:
    mostra(*main())
except RuntimeError as e:
    if bpy.context.object is not None and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    print("ERRORE:", e)
    mostra([str(e)], "Non ho modificato niente", 'ERROR')
