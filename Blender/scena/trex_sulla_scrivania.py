# Il T-rex che cammina sulla scrivania, sopra la tua ripresa.
#
# Uso: apri il file del T-rex in Blender, scheda Scripting, apri questo file,
# scrivi in SFONDO la tua foto o il tuo video della scrivania e premi Run Script.
# Lo script:
#   1. rimpicciolisce il T-rex e lo appoggia sulla scrivania;
#   2. crea la camminata (usa trex_camminata.py, nella stessa cartella);
#   3. mette una camera come quella del telefono, con la tua ripresa dietro;
#   4. aggiunge un piano invisibile che riceve solo l'ombra (Shadow Catcher);
#   5. accende la luce: il panorama 360 più una luce dalla direzione della lampada;
#   6. prepara il Compositor: il render finale è già il T-rex sopra la ripresa.
# Poi: F12 per un fotogramma, Render -> Render Animation per il video.
#
# Per allineare: guarda dalla camera (tasto 0 del tastierino) con la ripresa
# dietro e ritocca ALTEZZA_CAMERA, INCLINAZIONE e OBIETTIVO finché la griglia
# (GRIGLIA = True) sta "piatta" sulla scrivania.

import bpy
import glob
import math
import os
from mathutils import Vector

# cartella degli altri script: quella del file .blend aperto, altrimenti Desktop/BLENDER
CARTELLA = (os.path.dirname(bpy.data.filepath) if bpy.data.filepath and os.path.exists(os.path.join(os.path.dirname(bpy.data.filepath), "trex_camminata.py")) else os.path.expanduser("~/Desktop/BLENDER"))
SFONDO = ""                  # foto o video della scrivania (.jpg, .png, .mov, .mp4)

# camera (misurata sulla foto: cavo arrotolato come riferimento)
OBIETTIVO = 30.0             # mm su sensore 36 mm: circa il grandangolo dell'iPhone in video
ALTEZZA_CAMERA = 0.072       # metri sopra la scrivania
INCLINAZIONE = 16.0          # gradi verso il basso
ROLLIO = 0.0                 # gradi, se il telefono era un po' storto

# T-rex
LUNGHEZZA_TREX = 0.15        # metri dal muso alla coda (un giocattolo da 15 cm)
DISTANZA = 0.22              # metri: quanto davanti al telefono cammina
PARTENZA = 0.18              # metri a sinistra del centro da cui parte (entra da sinistra)
FA_LA_CAMMINATA = True

# luce
PANORAMA = ""                # vuoto = il più recente Panorama360_*.jpg in Download
ROTAZIONE_PANORAMA = 0.0
FORZA_PANORAMA = 1.5
LAMPADA = True               # luce nella direzione della lampada (ombre nette)
LAMPADA_FORZA = 2.0
LAMPADA_DIREZIONE = (35.0, 150.0)   # (altezza, direzione) in gradi; 0 = da dietro la camera

GRIGLIA = False              # True: griglia da 2 cm sul piano per controllare l'allineamento

LUNGHEZZA_MODELLO = 3.26     # metri: il T-rex a grandezza originale


def oggetto(nome):
    return bpy.data.objects.get(nome)


def via(nome):
    o = oggetto(nome)
    if o is not None:
        bpy.data.objects.remove(o, do_unlink=True)


def main():
    scena = bpy.context.scene
    rig = oggetto("Rig_TRex")
    if rig is None:
        raise RuntimeError("Non trovo Rig_TRex")

    # ---- T-rex piccolo sulla scrivania (la scrivania è il piano z = 0)
    # La camera guarda verso +X: il T-rex cammina verso -Y, cioè da sinistra a destra.
    s = LUNGHEZZA_TREX / LUNGHEZZA_MODELLO
    rig.scale = (s, s, s)
    rig.rotation_euler = (0, 0, 0)
    rig.location = (DISTANZA, PARTENZA, 0.0)
    if rig.animation_data:
        rig.animation_data.action = None
    bpy.context.view_layer.update()

    if FA_LA_CAMMINATA:
        percorso = os.path.join(CARTELLA, "trex_camminata.py")
        exec(compile(open(percorso).read(), percorso, "exec"), {"__name__": "camminata"})

    # ---- camera come il telefono
    via("Camera telefono")
    cd = bpy.data.cameras.new("Camera telefono")
    cam = bpy.data.objects.new("Camera telefono", cd)
    scena.collection.objects.link(cam)
    cd.sensor_fit = 'HORIZONTAL'
    cd.sensor_width = 36
    cd.lens = OBIETTIVO
    cd.clip_start = 0.005
    cam.location = (0.0, 0.0, ALTEZZA_CAMERA)
    cam.rotation_euler = (math.radians(90 - INCLINAZIONE), math.radians(ROLLIO), math.radians(-90))
    scena.camera = cam

    # ---- la ripresa dietro (nella vista camera) e risoluzione uguale
    sfondo = None
    if SFONDO:
        p = os.path.expanduser(SFONDO)
        video = p.lower().endswith((".mov", ".mp4", ".m4v"))
        if video:
            sfondo = bpy.data.movieclips.load(p, check_existing=True)
            w, h = sfondo.size
            scena.frame_end = max(scena.frame_end, sfondo.frame_duration)
        else:
            sfondo = bpy.data.images.load(p, check_existing=True)
            w, h = sfondo.size
        scena.render.resolution_x, scena.render.resolution_y = w, h
        scena.render.resolution_percentage = 100
        cd.show_background_images = True
        cd.background_images.clear()
        bg = cd.background_images.new()
        if video:
            bg.source = 'MOVIE_CLIP'
            bg.clip = sfondo
        else:
            bg.image = sfondo
        bg.alpha = 1.0
        bg.display_depth = 'BACK'

    # ---- piano che riceve solo l'ombra
    via("Scrivania (ombre)")
    me = bpy.data.meshes.new("Scrivania (ombre)")
    me.from_pydata([(-1, -1, 0), (2, -1, 0), (2, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    piano = bpy.data.objects.new("Scrivania (ombre)", me)
    scena.collection.objects.link(piano)
    piano.is_shadow_catcher = True
    mat = bpy.data.materials.get("Scrivania") or bpy.data.materials.new("Scrivania")
    mat.diffuse_color = (0.8, 0.8, 0.78, 1)
    me.materials.append(mat)

    via("Griglia di controllo")
    if GRIGLIA:
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=50, y_subdivisions=50, size=1.0,
                                        location=(0.5, 0, 0.0005))
        g = bpy.context.object
        g.name = "Griglia di controllo"
        w = g.modifiers.new("fili", 'WIREFRAME')
        w.thickness = 0.0008
        gm = bpy.data.materials.new("griglia")
        gm.use_nodes = True
        b = gm.node_tree.nodes.get("Principled BSDF")
        b.inputs["Base Color"].default_value = (0.0, 1.0, 0.3, 1)
        b.inputs["Emission Color"].default_value = (0.0, 1.0, 0.3, 1)
        b.inputs["Emission Strength"].default_value = 3.0
        g.data.materials.append(gm)

    # ---- luce: panorama + lampada
    pano = PANORAMA or max(glob.glob(os.path.expanduser("~/Downloads/Panorama360_*.jpg")) or [""],
                           key=lambda f: os.path.getmtime(f) if f else 0)
    if pano:
        percorso = os.path.join(CARTELLA, "trex_luce_360.py")
        testo = open(percorso).read()
        testo = testo.replace('PERCORSO = ""', f'PERCORSO = {pano!r}')
        testo = testo.replace("FORZA = 1.0", f"FORZA = {FORZA_PANORAMA}")
        testo = testo.replace("ROTAZIONE = 0.0", f"ROTAZIONE = {ROTAZIONE_PANORAMA}")
        exec(compile(testo, percorso, "exec"), {"__name__": "luce"})
    via("Lampada")
    if LAMPADA:
        ld = bpy.data.lights.new("Lampada", 'SUN')
        ld.energy = LAMPADA_FORZA
        ld.angle = math.radians(6)
        ld.color = (1.0, 0.9, 0.75)
        lo = bpy.data.objects.new("Lampada", ld)
        scena.collection.objects.link(lo)
        alt, dire = LAMPADA_DIREZIONE
        # il sole punta verso -Z: lo inclino e lo giro attorno alla scena
        lo.rotation_euler = (math.radians(90 - alt), 0, math.radians(-90 + dire))

    # ---- render: Cycles, sfondo trasparente (ombre comprese), poi sopra la ripresa
    scena.render.engine = 'CYCLES'
    scena.cycles.samples = 96
    scena.cycles.use_denoising = True
    scena.render.film_transparent = True
    # colori "Standard": la ripresa esce identica all'originale (AgX/Filmic la ingrigiscono)
    scena.view_settings.view_transform = 'Standard'
    scena.view_settings.look = 'None'
    if sfondo is not None:
        componi(scena, sfondo)
    print(f"T-rex sulla scrivania: lungo {LUNGHEZZA_TREX * 100:.0f} cm, camera a {ALTEZZA_CAMERA * 100:.1f} cm")


def componi(scena, sfondo):
    """Compositor: ripresa sotto, render del T-rex (con le ombre) sopra."""
    ng = bpy.data.node_groups.get("T-rex sulla ripresa")
    if ng is not None:
        bpy.data.node_groups.remove(ng)
    ng = bpy.data.node_groups.new("T-rex sulla ripresa", "CompositorNodeTree")
    scena.compositing_node_group = ng
    N, L = ng.nodes, ng.links
    rl = N.new("CompositorNodeRLayers")
    rl.location = (0, 0)
    if isinstance(sfondo, bpy.types.MovieClip):
        src = N.new("CompositorNodeMovieClip")
        src.clip = sfondo
    else:
        src = N.new("CompositorNodeImage")
        src.image = sfondo
    src.location = (0, 300)
    sopra = N.new("CompositorNodeAlphaOver")
    sopra.location = (300, 150)
    ng.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    out = N.new("NodeGroupOutput")
    out.location = (550, 150)
    ingressi = [i for i in sopra.inputs if i.type == 'RGBA']
    L.new(src.outputs[0], ingressi[0])
    L.new(rl.outputs["Image"], ingressi[1])
    L.new(sopra.outputs[0], out.inputs[0])


main()
