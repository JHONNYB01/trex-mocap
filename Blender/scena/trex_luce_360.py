# Uses the 360° panorama taken with the "Foto 360" app as the scene's lighting and reflections.
#
# Use: send the panorama to the Mac with AirDrop (it lands in Downloads), then in Blender:
# Scripting tab -> open this file -> Run Script.
# Without PERCORSO it takes the most recent panorama in Downloads.

import bpy
import glob
import math
import os

PERCORSO = ""          # leave empty for the most recent one in ~/Downloads, or the path to the .jpg
FORZA = 1.0            # how much light the panorama gives
ROTAZIONE = 0.0        # degrees: rotate the panorama until the window is on the right side
SFONDO_VISIBILE = True # False: the panorama lights the scene but isn't visible behind the T-rex


def trova():
    if PERCORSO:
        return os.path.expanduser(PERCORSO)
    file = glob.glob(os.path.expanduser("~/Downloads/Panorama360_*.jpg"))
    if not file:
        raise RuntimeError("Can't find any Panorama360_*.jpg in Downloads: send it with AirDrop or set PERCORSO.")
    return max(file, key=os.path.getmtime)


def main():
    percorso = trova()
    scena = bpy.context.scene
    mondo = scena.world or bpy.data.worlds.new("Mondo")
    scena.world = mondo
    mondo.use_nodes = True
    nt = mondo.node_tree
    N, L = nt.nodes, nt.links
    for n in [n for n in N if n.name.startswith("360: ")]:
        N.remove(n)
    uscita = next((n for n in N if n.type == 'OUTPUT_WORLD'), None) or N.new('ShaderNodeOutputWorld')
    sfondo = next((n for n in N if n.type == 'BACKGROUND'), None) or N.new('ShaderNodeBackground')

    def nodo(tipo, nome, x, y):
        n = N.new(tipo)
        n.name = n.label = "360: " + nome
        n.location = (x, y)
        return n

    coord = nodo('ShaderNodeTexCoord', "coordinate", -900, 300)
    mappa = nodo('ShaderNodeMapping', "rotazione", -700, 300)
    mappa.inputs["Rotation"].default_value[2] = math.radians(ROTAZIONE)
    tex = nodo('ShaderNodeTexEnvironment', "panorama", -450, 300)
    tex.image = bpy.data.images.load(percorso, check_existing=True)
    L.new(coord.outputs["Generated"], mappa.inputs["Vector"])
    L.new(mappa.outputs["Vector"], tex.inputs["Vector"])
    L.new(tex.outputs["Color"], sfondo.inputs["Color"])
    sfondo.inputs["Strength"].default_value = FORZA
    L.new(sfondo.outputs["Background"], uscita.inputs["Surface"])
    scena.render.film_transparent = not SFONDO_VISIBILE
    print("360 lighting from panorama", os.path.basename(percorso))


main()
