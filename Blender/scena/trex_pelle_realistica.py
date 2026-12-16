# Pelle realistica per il T-rex.
#
# Uso: in Blender apri il file del T-rex, scheda Scripting, apri questo file
# e premi Run Script. Puoi rieseguirlo quante volte vuoi: rifà i nodi da capo
# (quelli aggiunti si chiamano "Pelle: ...", quelli tuoi non vengono toccati).
#
# Cosa aggiunge al materiale "Body":
#   - OCCLUSIONE: la texture LightingMap del modello (finora non usata) scurisce
#     pieghe e spazi tra le squame -> profondità.
#   - PELLE TRASLUCIDA (subsurface): la texture SubSurface del modello (finora
#     non usata) dice dove la pelle è sottile; lì la luce passa e diventa rossastra.
#   - CONTROMBREGGIATURA: pancia un po' più chiara, schiena più scura, come negli
#     animali veri.
#   - MACCHIE: variazioni di colore grandi e morbide, così la pelle non è uniforme.
#   - RUVIDITÀ: più ruvida nelle pieghe, appena lucida sulle squame (velo umido).
#   - MICRO SQUAME: rilievo finissimo sopra la normal map, visibile da vicino.
#
# Per vedere bene la pelle traslucida usa Cycles (Render Properties -> Render
# Engine -> Cycles); funziona anche in EEVEE, un po' meno precisa.

import bpy
import os

NOME_OGGETTO = "Tyrant_King_2"
NOME_MATERIALE = "Body"

OCCLUSIONE = 0.75        # quanto scuriscono le pieghe (0 = niente, 1 = pieno)
TRASLUCIDA = 0.15        # quanta luce passa nella pelle sottile
COLORE_SOTTO = (1.0, 0.32, 0.18)   # colore della luce che attraversa la pelle
CONTROMBRA = 0.18        # pancia chiara / schiena scura
MACCHIE = 0.15           # variazioni di colore grandi
LUCIDO = 0.0             # velo lucido sulle squame (0.05 = pelle bagnata)
SATURAZIONE = 1.15       # colore più vivo (1 = come la texture)
RIFLESSO = 0.04          # quanto la pelle riflette la luce (il modello originale: 0 = opaca)
SQUAME = 0.08            # micro rilievo delle squame (0 = spento)
GRANDEZZA_SQUAMA = 0.006 # metri (a grandezza del modello)

PREFISSO = "Pelle: "


def nodo(nt, tipo, nome, x, y, **valori):
    n = nt.nodes.new(tipo)
    n.name = n.label = PREFISSO + nome
    n.location = (x, y)
    for k, v in valori.items():
        n.inputs[k].default_value = v
    return n


def ingresso(n, ident):
    """Il nodo Mix ha più prese con lo stesso nome (numero, vettore, colore):
    prendo quella del colore."""
    return next(x for x in list(n.inputs) + list(n.outputs) if x.identifier == ident and x.enabled)


def main():
    ogg = bpy.data.objects.get(NOME_OGGETTO)
    mat = bpy.data.materials.get(NOME_MATERIALE)
    if mat is None or not mat.use_nodes:
        raise RuntimeError(f"Non trovo il materiale {NOME_MATERIALE}")
    nt = mat.node_tree
    N, L = nt.nodes, nt.links

    # ---- via i nodi messi da una volta precedente, e ricollega quelli originali
    for n in [n for n in N if n.name.startswith(PREFISSO)]:
        N.remove(n)
    bsdf = next(n for n in N if n.type == 'BSDF_PRINCIPLED')
    tex_col = next(n for n in N if n.type == 'TEX_IMAGE' and n.label == 'Base Color')
    inverti = next((n for n in N if n.type == 'INVERT'), None)
    mappa_n = next((n for n in N if n.type == 'NORMAL_MAP'), None)
    reroute = next((n for n in N if n.type == 'REROUTE'), None)
    uv = reroute.outputs[0] if reroute else None
    L.new(tex_col.outputs["Color"], bsdf.inputs["Base Color"])
    if inverti:
        L.new(inverti.outputs["Color"], bsdf.inputs["Roughness"])
    if mappa_n:
        L.new(mappa_n.outputs["Normal"], bsdf.inputs["Normal"])

    cartella = os.path.dirname(bpy.path.abspath(tex_col.image.filepath))

    def immagine(nome_file, nome, x, y):
        percorso = os.path.join(cartella, nome_file)
        if not os.path.exists(percorso):
            print("Manca la texture", percorso)
            return None
        img = bpy.data.images.load(percorso, check_existing=True)
        img.colorspace_settings.name = 'Non-Color'
        t = nodo(nt, 'ShaderNodeTexImage', nome, x, y)
        t.image = img
        if uv:
            L.new(uv, t.inputs["Vector"])
        return t

    X = bsdf.location.x - 900
    Y = bsdf.location.y + 700

    # ---- coordinate dell'oggetto per macchie e squame
    coord = nodo(nt, 'ShaderNodeTexCoord', "coordinate", X - 900, Y - 900)

    # ---- colore
    occl = immagine("Tyrant_King_2_LightingMap.jpeg", "occlusione (LightingMap)", X - 600, Y)
    colore = tex_col.outputs["Color"]
    if occl:
        # la mappa è nera fuori dalle isole UV: la porto a 0.15..1 per non avere buchi neri
        lim = nodo(nt, 'ShaderNodeMapRange', "occlusione limiti", X - 300, Y,
                   **{"To Min": 0.15})
        L.new(occl.outputs["Color"], lim.inputs["Value"])
        mix = nodo(nt, 'ShaderNodeMix', "scurisci pieghe", X, Y)
        mix.data_type, mix.blend_type = 'RGBA', 'MULTIPLY'
        mix.inputs["Factor"].default_value = OCCLUSIONE
        L.new(colore, ingresso(mix, "A_Color"))
        L.new(lim.outputs["Result"], ingresso(mix, "B_Color"))
        colore = ingresso(mix, "Result_Color")

    # pancia chiara, schiena scura: dalla normale (in alto = schiena)
    sep = nodo(nt, 'ShaderNodeSeparateXYZ', "normale z", X - 600, Y - 350)
    L.new(coord.outputs["Normal"], sep.inputs["Vector"])
    cr = nodo(nt, 'ShaderNodeMapRange', "pancia-schiena", X - 300, Y - 350,
              **{"From Min": -1.0, "From Max": 1.0, "To Min": 0.62, "To Max": 0.38})
    L.new(sep.outputs["Z"], cr.inputs["Value"])
    mix2 = nodo(nt, 'ShaderNodeMix', "controombra", X + 250, Y - 150)
    mix2.data_type, mix2.blend_type = 'RGBA', 'OVERLAY'
    mix2.inputs["Factor"].default_value = CONTROMBRA * 2
    L.new(colore, ingresso(mix2, "A_Color"))
    L.new(cr.outputs["Result"], ingresso(mix2, "B_Color"))
    colore = ingresso(mix2, "Result_Color")

    # macchie grandi e morbide
    scala_ogg = max(ogg.scale.x, 1e-6) if ogg else 1.0
    # le coordinate dell'oggetto sono in unità del modello: divido per la sua scala
    rum = nodo(nt, 'ShaderNodeTexNoise', "macchie", X - 600, Y - 650,
               Scale=scala_ogg / 0.6, Detail=4.0, Roughness=0.55)   # macchie di circa 60 cm
    L.new(coord.outputs["Object"], rum.inputs["Vector"])
    ramp = nodo(nt, 'ShaderNodeMapRange', "macchie contrasto", X - 300, Y - 650,
                **{"From Min": 0.38, "From Max": 0.62, "To Min": 0.8, "To Max": 1.12})
    L.new(rum.outputs["Fac"], ramp.inputs["Value"])
    mix3 = nodo(nt, 'ShaderNodeMix', "macchie sul colore", X + 500, Y - 300)
    mix3.data_type, mix3.blend_type = 'RGBA', 'MULTIPLY'
    mix3.inputs["Factor"].default_value = MACCHIE * 3
    L.new(colore, ingresso(mix3, "A_Color"))
    L.new(ramp.outputs["Result"], ingresso(mix3, "B_Color"))
    hsv = nodo(nt, 'ShaderNodeHueSaturation', "colore più vivo", X + 750, Y - 300,
               Saturation=SATURAZIONE)
    L.new(ingresso(mix3, "Result_Color"), hsv.inputs["Color"])
    L.new(hsv.outputs["Color"], bsdf.inputs["Base Color"])

    # ---- pelle traslucida
    sss = immagine("Tyrant_King_2_SubSurface.jpeg", "pelle sottile (SubSurface)", X - 600, Y - 1000)
    if sss:
        k = nodo(nt, 'ShaderNodeMath', "quanta luce passa", X, Y - 1000)
        k.operation = 'MULTIPLY'
        k.inputs[1].default_value = TRASLUCIDA
        L.new(sss.outputs["Color"], k.inputs[0])
        L.new(k.outputs["Value"], bsdf.inputs["Subsurface Weight"])
    else:
        bsdf.inputs["Subsurface Weight"].default_value = TRASLUCIDA * 0.4
    bsdf.inputs["Subsurface Radius"].default_value = COLORE_SOTTO
    bsdf.inputs["Subsurface Scale"].default_value = 0.005
    bsdf.subsurface_method = 'RANDOM_WALK_SKIN'

    # ---- ruvidità: pieghe più ruvide, squame appena lucide
    if inverti:
        rr = nodo(nt, 'ShaderNodeMapRange', "ruvidità limiti", X + 250, Y - 1300,
                  **{"To Min": 0.55, "To Max": 0.9})
        L.new(inverti.outputs["Color"], rr.inputs["Value"])
        rough = rr.outputs["Result"]
        if occl:
            piega = nodo(nt, 'ShaderNodeMath', "pieghe più ruvide", X + 500, Y - 1300)
            piega.operation = 'MULTIPLY_ADD'
            inv = nodo(nt, 'ShaderNodeMath', "dentro le pieghe", X + 250, Y - 1500)
            inv.operation = 'SUBTRACT'
            inv.inputs[0].default_value = 1.0
            L.new(occl.outputs["Color"], inv.inputs[1])
            L.new(inv.outputs["Value"], piega.inputs[0])
            piega.inputs[1].default_value = 0.2
            L.new(rough, piega.inputs[2])
            piega.use_clamp = True
            rough = piega.outputs["Value"]
        L.new(rough, bsdf.inputs["Roughness"])
    bsdf.inputs["Specular IOR Level"].default_value = RIFLESSO
    bsdf.inputs["Specular Tint"].default_value = (1.0, 0.88, 0.74, 1.0)   # riflesso appena caldo
    bsdf.inputs["Coat Weight"].default_value = LUCIDO
    bsdf.inputs["Coat Roughness"].default_value = 0.3

    # ---- micro squame sopra la normal map
    if SQUAME > 0:
        vor = nodo(nt, 'ShaderNodeTexVoronoi', "micro squame", X - 600, Y - 1700)
        vor.feature = 'DISTANCE_TO_EDGE'
        vor.inputs["Scale"].default_value = scala_ogg / GRANDEZZA_SQUAMA
        vor.inputs["Randomness"].default_value = 0.85
        L.new(coord.outputs["Object"], vor.inputs["Vector"])
        bordo = nodo(nt, 'ShaderNodeMapRange', "bordo squama", X - 300, Y - 1700,
                     **{"From Min": 0.0, "From Max": 0.12})
        L.new(vor.outputs["Distance"], bordo.inputs["Value"])
        bump = nodo(nt, 'ShaderNodeBump', "rilievo squame", X + 500, Y - 1700,
                    Strength=SQUAME)
        bump.inputs["Distance"].default_value = 0.002
        L.new(bordo.outputs["Result"], bump.inputs["Height"])
        if mappa_n:
            L.new(mappa_n.outputs["Normal"], bump.inputs["Normal"])
        L.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    if mappa_n:
        mappa_n.inputs["Strength"].default_value = 1.2

    print("Pelle realistica applicata al materiale", mat.name)


main()
