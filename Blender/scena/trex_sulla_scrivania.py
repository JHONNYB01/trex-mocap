# The T-rex walking on the desk, on top of your footage.
#
# Use: open the T-rex file in Blender, Scripting tab, open this file,
# put your photo or video of the desk in SFONDO and press Run Script.
# The script:
#   1. shrinks the T-rex and places it on the desk;
#   2. creates the walk (uses trex_camminata.py, in the same folder);
#   3. sets up a camera like the phone's, with your footage behind;
#   4. adds an invisible plane that only receives the shadow (Shadow Catcher);
#   5. turns on the lighting: the 360 panorama plus a light from the lamp's direction;
#   6. sets up the Compositor: the final render is already the T-rex over the footage.
# Then: F12 for one frame, Render -> Render Animation for the video.
#
# To align: look through the camera (numpad 0) with the footage
# behind and tweak ALTEZZA_CAMERA, INCLINAZIONE and OBIETTIVO until the grid
# (GRIGLIA = True) lies "flat" on the desk.

import bpy
import glob
import math
import os
from mathutils import Vector

# folder of the other scripts: that of the open .blend file, otherwise Desktop/BLENDER
CARTELLA = (os.path.dirname(bpy.data.filepath) if bpy.data.filepath and os.path.exists(os.path.join(os.path.dirname(bpy.data.filepath), "trex_camminata.py")) else os.path.expanduser("~/Desktop/BLENDER"))
SFONDO = ""                  # photo or video of the desk (.jpg, .png, .mov, .mp4)

# camera (measured on the photo: coiled cable as reference)
OBIETTIVO = 30.0             # mm on a 36 mm sensor: roughly the iPhone's wide angle in video
ALTEZZA_CAMERA = 0.072       # metres above the desk
INCLINAZIONE = 16.0          # degrees downwards
ROLLIO = 0.0                 # degrees, if the phone was a bit tilted

# T-rex
LUNGHEZZA_TREX = 0.15        # metres from snout to tail (a 15 cm toy)
DISTANZA = 0.22              # metres: how far in front of the phone it walks
PARTENZA = 0.18              # metres left of centre where it starts (enters from the left)
FA_LA_CAMMINATA = True

# light
PANORAMA = ""                # empty = the most recent Panorama360_*.jpg in Downloads
ROTAZIONE_PANORAMA = 0.0
FORZA_PANORAMA = 1.5
LAMPADA = True               # light in the lamp's direction (sharp shadows)
LAMPADA_FORZA = 2.0
LAMPADA_DIREZIONE = (35.0, 150.0)   # (elevation, direction) in degrees; 0 = from behind the camera

GRIGLIA = False              # True: 2 cm grid on the plane to check the alignment

LUNGHEZZA_MODELLO = 3.26     # metres: the T-rex at original size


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
        raise RuntimeError("Can't find Rig_TRex")

    # ---- small T-rex on the desk (the desk is the z = 0 plane)
    # The camera looks towards +X: the T-rex walks towards -Y, i.e. from left to right.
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

    # ---- camera like the phone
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

    # ---- the footage behind (in camera view) and matching resolution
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

    # ---- plane that only receives the shadow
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

    # ---- lighting: panorama + lamp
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
        # the sun points towards -Z: tilt it and rotate it around the scene
        lo.rotation_euler = (math.radians(90 - alt), 0, math.radians(-90 + dire))

    # ---- render: Cycles, transparent background (shadows included), then over the footage
    scena.render.engine = 'CYCLES'
    scena.cycles.samples = 96
    scena.cycles.use_denoising = True
    scena.render.film_transparent = True
    # "Standard" colours: the footage comes out identical to the original (AgX/Filmic make it greyish)
    scena.view_settings.view_transform = 'Standard'
    scena.view_settings.look = 'None'
    if sfondo is not None:
        componi(scena, sfondo)
    print(f"T-rex on the desk: {LUNGHEZZA_TREX * 100:.0f} cm long, camera at {ALTEZZA_CAMERA * 100:.1f} cm")


def componi(scena, sfondo):
    """Compositor: footage below, T-rex render (with shadows) on top."""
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
