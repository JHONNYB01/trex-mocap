# Usa il panorama 360° fatto con l'app "Foto 360" come luce e riflessi della scena.
#
# Uso: manda il panorama al Mac con AirDrop (finisce in Download), poi in Blender:
# scheda Scripting -> apri questo file -> Run Script.
# Senza PERCORSO prende il panorama più recente in Download.

import bpy
import glob
import math
import os

PERCORSO = ""          # lascia vuoto per il più recente in ~/Downloads, oppure il percorso del .jpg
FORZA = 1.0            # quanta luce dà il panorama
ROTAZIONE = 0.0        # gradi: gira il panorama finché la finestra sta dalla parte giusta
SFONDO_VISIBILE = True # False: il panorama illumina ma non si vede dietro al T-rex


def trova():
    if PERCORSO:
        return os.path.expanduser(PERCORSO)
    file = glob.glob(os.path.expanduser("~/Downloads/Panorama360_*.jpg"))
    if not file:
        raise RuntimeError("Non trovo nessun Panorama360_*.jpg in Download: mandalo con AirDrop o scrivi PERCORSO.")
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
    print("Luce 360 dal panorama", os.path.basename(percorso))


main()
