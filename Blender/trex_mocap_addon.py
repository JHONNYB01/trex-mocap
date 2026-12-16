# Componente aggiuntivo di Blender per T-rex Mocap.
# Riceve i movimenti dall'app per Mac e muove lo scheletro Rig_TRex.
#
# Installazione: Edit -> Preferences -> Add-ons -> freccina in alto a destra
#   -> Install from Disk... -> scegli questo file -> attivalo.
# Uso: nella vista 3D premi N -> scheda "T-rex" -> Collega.

bl_info = {
    "name": "T-rex Mocap",
    "author": "T-rex Mocap",
    "version": (0, 2, 0),
    "blender": (4, 2, 0),
    "location": "Vista 3D > barra laterale (N) > T-rex",
    "description": "Anima il T-rex con i movimenti del corpo ripresi dalla webcam",
    "category": "Animation",
}

import bpy
import json
import math
import socket
import time

NOME_RIG = "Rig_TRex"

# quanto del movimento della testa va a ogni osso del collo (somma = 1)
COLLO = [("Collo.1", 0.20), ("Collo.2", 0.25), ("Collo.3", 0.25), ("Testa", 0.30)]
COLONNA = ["Colonna.1", "Colonna.2", "Colonna.3"]
CODA = [f"Coda.{i}" for i in range(1, 10)]

# Verso delle rotazioni nello scheletro (misurato):
#   +X: collo/testa/colonna giù, mascella apre, coda su, coscia/braccio indietro,
#       stinco piega di più
#   +Z: la punta dell'osso va verso la DESTRA del dinosauro

STATO = {
    "sock": None, "ultimo": None, "ok": False, "ricevuti": 0, "al_secondo": 0,
    "conta_t0": 0.0, "t_prec": None,
    "reg": False, "reg_t0": 0.0, "reg_inizio": 1, "reg_ultimo": None,
    "coda_z": [0.0] * 9, "coda_x": [0.0] * 9,
}


def _lim(x, lo, hi):
    return max(lo, min(hi, x))


def calcola_posa(v, s, dt, t, stato):
    """Dai valori del corpo (gradi) agli angoli delle ossa (gradi, X Y Z).
    v: dizionario dei valori, s: impostazioni, dt: secondi dall'ultimo giro."""
    g = lambda k: float(v.get(k, 0.0))
    posa = {}

    def metti(osso, x=0.0, y=0.0, z=0.0):
        px, py, pz = posa.get(osso, (0.0, 0.0, 0.0))
        posa[osso] = (px + x, py + y, pz + z)

    # bocca: il modello è scolpito con la bocca aperta, quindi per chiuderla
    # la mascella sale (X negativo); jaw 0 = chiusa, 1 = apertura massima
    j = _lim(g("jaw"), 0, 1)
    if j < 0.04:   # quasi chiusa = chiusa del tutto
        j = 0.0
    metti("Mascella", x=s.bocca_chiusa + j * (s.bocca_max - s.bocca_chiusa))

    # testa e collo: il movimento si divide sulle 4 ossa
    gira = g("headYaw") * s.testa * (-1 if s.inv_testa_gira else 1)
    su = g("headPitch") * s.testa * (-1 if s.inv_testa_su else 1)
    incl = g("headRoll") * s.testa
    for osso, w in COLLO:
        metti(osso, x=_lim(su * w, -30, 30), z=_lim(-gira * w, -35, 35))
    metti("Testa", y=_lim(incl * 0.6, -25, 25))

    # busto -> colonna, giro del corpo -> bacino
    for osso in COLONNA:
        metti(osso,
              x=_lim(g("torsoPitch") * s.busto / 3, -15, 15),
              y=_lim(g("torsoSide") * s.busto / 3, -12, 12),
              z=_lim(-g("torsoTwist") * s.busto / 3, -15, 15))
    giro = g("bodyYaw") * s.corpo * (-1 if s.inv_corpo else 1)
    metti("Bacino", z=_lim(-giro, -90, 90))

    # zampe (la sinistra del dinosauro è la tua sinistra)
    for lato, segno in (("L", 1.0), ("R", -1.0)):
        avanti = g("hipFlex" + lato) * s.gambe
        apre = g("hipAbd" + lato) * s.gambe
        ginocchio = max(0.0, g("knee" + lato)) * s.gambe
        metti("Coscia." + lato, x=_lim(-avanti, -70, 50), z=_lim(-segno * apre, -30, 30))
        metti("Stinco." + lato, x=_lim(ginocchio, -10, 90))
        # piede da dinosauro: quando il ginocchio si piega, il metatarso compensa
        metti("Metatarso." + lato, x=_lim(-0.7 * ginocchio, -70, 10))
        # piede (nostra rete, alluce e tallone): punta su/giù rispetto alla posa neutra
        metti("Metatarso." + lato, x=_lim(g("piede" + lato) * 0.6 * s.gambe, -30, 30))

        b_av = g("shFlex" + lato) * s.braccia
        b_ap = g("shAbd" + lato) * s.braccia
        gomito = max(0.0, g("elbow" + lato)) * s.braccia
        metti("Braccio." + lato, x=_lim(-b_av, -60, 60), z=_lim(-segno * b_ap, -40, 40))
        metti("Avambraccio." + lato, x=_lim(-gomito, -80, 10))
        # dita della mano: +X chiude l'artiglio
        metti("DitoMano.1." + lato, x=_lim(g("dita1" + lato), 0, 1) * 70 * s.mani)
        metti("DitoMano.2." + lato, x=_lim(g("dita2" + lato), 0, 1) * 70 * s.mani)

    # coda: fa da contrappeso e segue con un po' di ritardo, come un'onda
    bersaglio_z = s.coda * (g("sway") * 80.0 + g("torsoTwist") * 0.6 + giro * 0.3)
    bersaglio_x = s.coda * g("torsoPitch") * 0.3
    a = 1.0 - math.exp(-max(dt, 0.0) * 8.0)
    cz, cx = stato["coda_z"], stato["coda_x"]
    for i in range(len(CODA)):
        prima_z = bersaglio_z if i == 0 else cz[i - 1]
        prima_x = bersaglio_x if i == 0 else cx[i - 1]
        cz[i] += (prima_z - cz[i]) * a
        cx[i] += (prima_x - cx[i]) * a
    for i, osso in enumerate(CODA):
        z = cz[i] * 1.5 / len(CODA)
        if s.coda_viva:   # leggero dondolio anche da fermo
            z += 2.0 * math.sin(2 * math.pi * 0.3 * t - i * 0.45)
        metti(osso, x=_lim(cx[i] * 1.5 / len(CODA), -12, 12), z=_lim(z, -15, 15))

    return posa


def sblocca_mascella(rig, s):
    """Il limite della mascella partiva da 0: lo abbassiamo per poterla chiudere."""
    pb = rig.pose.bones.get("Mascella")
    if pb is None:
        return
    for c in pb.constraints:
        if c.type == 'LIMIT_ROTATION':
            c.min_x = min(c.min_x, math.radians(s.bocca_chiusa - 5))


def applica_posa(rig, posa):
    for osso, (x, y, z) in posa.items():
        pb = rig.pose.bones.get(osso)
        if pb is None:
            continue
        pb.rotation_mode = 'XYZ'
        pb.rotation_euler = (math.radians(x), math.radians(y), math.radians(z))


def ossa_mosse():
    nomi = ["Mascella", "Bacino"] + [o for o, _ in COLLO] + COLONNA + CODA
    for lato in "LR":
        nomi += [f"Coscia.{lato}", f"Stinco.{lato}", f"Metatarso.{lato}",
                 f"Braccio.{lato}", f"Avambraccio.{lato}",
                 f"DitoMano.1.{lato}", f"DitoMano.2.{lato}"]
    return nomi


def leggi_pacchetti():
    sock = STATO["sock"]
    if sock is None:
        return
    for _ in range(500):
        try:
            dati, _ = sock.recvfrom(65535)
        except (BlockingIOError, InterruptedError):
            break
        except OSError:
            break
        try:
            p = json.loads(dati.decode("utf-8"))
        except ValueError:
            continue
        STATO["ultimo"] = p.get("v", {})
        STATO["ok"] = bool(p.get("ok", False))
        STATO["ricevuti"] += 1


def giro(ora=None):
    """Un passo: legge i pacchetti, muove lo scheletro, registra se serve."""
    ora = time.time() if ora is None else ora
    scena = bpy.context.scene
    s = scena.trex_mocap
    leggi_pacchetti()

    if ora - STATO["conta_t0"] >= 1.0:
        STATO["al_secondo"] = STATO["ricevuti"]
        STATO["ricevuti"] = 0
        STATO["conta_t0"] = ora

    rig = bpy.data.objects.get(NOME_RIG)
    v = STATO["ultimo"]
    dt = 0.0 if STATO["t_prec"] is None else ora - STATO["t_prec"]
    STATO["t_prec"] = ora
    if rig is not None and v is not None:
        posa = calcola_posa(v, s, dt, ora, STATO)
        applica_posa(rig, posa)
        if STATO["reg"]:
            fps = scena.render.fps / scena.render.fps_base
            frame = STATO["reg_inizio"] + int((ora - STATO["reg_t0"]) * fps + 1e-6)
            if frame != STATO["reg_ultimo"]:
                for osso in posa:
                    pb = rig.pose.bones.get(osso)
                    if pb is not None:
                        pb.keyframe_insert("rotation_euler", frame=frame, group=osso)
                STATO["reg_ultimo"] = frame
                if frame > scena.frame_end:
                    scena.frame_end = frame
    return 1.0 / 60.0


def _timer():
    try:
        return giro()
    except Exception as e:   # non bloccare Blender se qualcosa va storto
        print("T-rex Mocap:", e)
        return 0.1


def _ridisegna():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == 'VIEW_3D':
                a.tag_redraw()
    return 0.5 if STATO["sock"] is not None else None


# ------------------------------------------------------------------ interfaccia

class TrexMocapImpostazioni(bpy.types.PropertyGroup):
    porta: bpy.props.IntProperty(name="Porta", default=9100, min=1024, max=65535)
    bocca_chiusa: bpy.props.FloatProperty(name="Bocca chiusa (°)", default=-25, min=-40, max=0,
                                          description="Angolo della mascella a bocca chiusa (il modello è scolpito aperto)")
    bocca_max: bpy.props.FloatProperty(name="Bocca aperta (°)", default=30, min=0, max=60,
                                       description="Angolo della mascella a bocca tutta aperta (0 = come è scolpito)")
    mani: bpy.props.FloatProperty(name="Dita", default=1.0, min=0, max=2)
    testa: bpy.props.FloatProperty(name="Testa e collo", default=1.0, min=0, max=3)
    busto: bpy.props.FloatProperty(name="Busto", default=0.6, min=0, max=3)
    corpo: bpy.props.FloatProperty(name="Giro del corpo", default=1.0, min=0, max=3)
    gambe: bpy.props.FloatProperty(name="Zampe", default=0.8, min=0, max=3)
    braccia: bpy.props.FloatProperty(name="Braccine", default=0.6, min=0, max=3)
    coda: bpy.props.FloatProperty(name="Coda", default=1.0, min=0, max=3)
    coda_viva: bpy.props.BoolProperty(name="Coda che dondola", default=True)
    inv_testa_gira: bpy.props.BoolProperty(name="Inverti: testa gira", default=False)
    inv_testa_su: bpy.props.BoolProperty(name="Inverti: testa su/giù", default=False)
    inv_corpo: bpy.props.BoolProperty(name="Inverti: giro del corpo", default=False)


class TREX_OT_collega(bpy.types.Operator):
    bl_idname = "trex_mocap.collega"
    bl_label = "Collega"
    bl_description = "Inizia a ricevere i movimenti dall'app"

    def execute(self, context):
        if STATO["sock"] is not None:
            return {'FINISHED'}
        if bpy.data.objects.get(NOME_RIG) is None:
            self.report({'ERROR'}, f"Non trovo lo scheletro {NOME_RIG}")
            return {'CANCELLED'}
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", context.scene.trex_mocap.porta))
            sock.setblocking(False)
        except OSError as e:
            self.report({'ERROR'}, f"Porta occupata o non valida: {e}")
            return {'CANCELLED'}
        STATO["sock"] = sock
        STATO["t_prec"] = None
        sblocca_mascella(bpy.data.objects[NOME_RIG], context.scene.trex_mocap)
        if not bpy.app.timers.is_registered(_timer):
            bpy.app.timers.register(_timer, persistent=True)
        bpy.app.timers.register(_ridisegna)
        return {'FINISHED'}


class TREX_OT_scollega(bpy.types.Operator):
    bl_idname = "trex_mocap.scollega"
    bl_label = "Scollega"

    def execute(self, context):
        ferma_tutto()
        return {'FINISHED'}


class TREX_OT_registra(bpy.types.Operator):
    bl_idname = "trex_mocap.registra"
    bl_label = "Registra"
    bl_description = "Salva i movimenti come fotogrammi chiave, dal fotogramma attuale"

    def execute(self, context):
        if STATO["reg"]:
            STATO["reg"] = False
            self.report({'INFO'}, "Registrazione fermata")
        else:
            STATO["reg"] = True
            STATO["reg_t0"] = time.time()
            STATO["reg_inizio"] = context.scene.frame_current
            STATO["reg_ultimo"] = None
        return {'FINISHED'}


def _valori_a(fotogrammi, t, i):
    """Valori al tempo t (interpolati tra due fotogrammi). i: indice da cui cercare."""
    while i + 1 < len(fotogrammi) and fotogrammi[i + 1]["t"] <= t:
        i += 1
    a = fotogrammi[i]
    if i + 1 >= len(fotogrammi) or t <= a["t"]:
        return dict(a["v"]), i
    b = fotogrammi[i + 1]
    k = (t - a["t"]) / max(b["t"] - a["t"], 1e-6)
    v = {}
    for nome in set(a["v"]) | set(b["v"]):
        va, vb = a["v"].get(nome, b["v"].get(nome, 0.0)), b["v"].get(nome, a["v"].get(nome, 0.0))
        v[nome] = va + (vb - va) * k
    return v, i


def carica_clip(dati, scena, rig):
    """Trasforma una registrazione dell'app in fotogrammi chiave. Ritorna quanti fotogrammi."""
    fotogrammi = [f for f in dati.get("fotogrammi", []) if f.get("v")]
    if not fotogrammi:
        return 0
    s = scena.trex_mocap
    sblocca_mascella(rig, s)
    fps = scena.render.fps / scena.render.fps_base
    inizio = scena.frame_current
    durata = fotogrammi[-1]["t"]
    stato = {"coda_z": [0.0] * len(CODA), "coda_x": [0.0] * len(CODA)}
    n = int(durata * fps) + 1
    i = 0
    for k in range(n):
        t = k / fps
        v, i = _valori_a(fotogrammi, t, i)
        posa = calcola_posa(v, s, 0.0 if k == 0 else 1.0 / fps, t, stato)
        applica_posa(rig, posa)
        for osso in posa:
            pb = rig.pose.bones.get(osso)
            if pb is not None:
                pb.keyframe_insert("rotation_euler", frame=inizio + k, group=osso)
    if inizio + n - 1 > scena.frame_end:
        scena.frame_end = inizio + n - 1
    return n


class TREX_OT_carica(bpy.types.Operator):
    bl_idname = "trex_mocap.carica"
    bl_label = "Carica registrazione"
    bl_description = "Crea l'animazione da un file .json salvato dall'app, dal fotogramma attuale"

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})
    testo: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        rig = bpy.data.objects.get(NOME_RIG)
        if rig is None:
            self.report({'ERROR'}, f"Non trovo lo scheletro {NOME_RIG}")
            return {'CANCELLED'}
        try:
            if self.testo:
                dati = json.loads(self.testo)
            else:
                with open(bpy.path.abspath(self.filepath), encoding="utf-8") as f:
                    dati = json.load(f)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"File non leggibile: {e}")
            return {'CANCELLED'}
        n = carica_clip(dati, context.scene, rig)
        if n == 0:
            self.report({'WARNING'}, "La registrazione è vuota")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Animazione creata: {n} fotogrammi")
        return {'FINISHED'}

    def invoke(self, context, event):
        if self.testo:
            return self.execute(context)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


class TREX_OT_riposo(bpy.types.Operator):
    bl_idname = "trex_mocap.riposo"
    bl_label = "Rimetti in posa di riposo"

    def execute(self, context):
        rig = bpy.data.objects.get(NOME_RIG)
        if rig:
            s = context.scene.trex_mocap
            sblocca_mascella(rig, s)
            for pb in rig.pose.bones:
                pb.rotation_mode = 'XYZ'
                pb.rotation_euler = (0, 0, 0)
            rig.pose.bones["Mascella"].rotation_euler.x = math.radians(s.bocca_chiusa)
        return {'FINISHED'}


class TREX_PT_pannello(bpy.types.Panel):
    bl_label = "T-rex Mocap"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "T-rex"

    def draw(self, context):
        s = context.scene.trex_mocap
        col = self.layout.column()
        if STATO["sock"] is None:
            col.prop(s, "porta")
            col.operator("trex_mocap.collega", icon='LINKED')
        else:
            if STATO["al_secondo"] == 0:
                col.label(text="Collegato, ma l'app non manda niente", icon='ERROR')
            elif not STATO["ok"]:
                col.label(text=f"{STATO['al_secondo']}/s - l'app non ti vede tutto", icon='HIDE_ON')
            else:
                col.label(text=f"{STATO['al_secondo']}/s - ricevo i movimenti", icon='CHECKMARK')
            col.operator("trex_mocap.scollega", icon='UNLINKED')
            if STATO["reg"]:
                col.operator("trex_mocap.registra", text="Ferma la registrazione", icon='PAUSE')
            else:
                col.operator("trex_mocap.registra", text="Registra", icon='REC')
        col.operator("trex_mocap.carica", icon='FILE_FOLDER')
        col.operator("trex_mocap.riposo", icon='ARMATURE_DATA')

        box = self.layout.box()
        box.label(text="Quanto si muove")
        for k in ("bocca_chiusa", "bocca_max", "testa", "busto", "corpo", "gambe", "braccia", "mani", "coda"):
            box.prop(s, k, slider=True)
        box.prop(s, "coda_viva")

        box = self.layout.box()
        box.label(text="Se un movimento va al contrario")
        for k in ("inv_testa_gira", "inv_testa_su", "inv_corpo"):
            box.prop(s, k)


def ferma_tutto():
    STATO["reg"] = False
    if STATO["sock"] is not None:
        try:
            STATO["sock"].close()
        except OSError:
            pass
    STATO["sock"] = None
    STATO["ultimo"] = None
    if bpy.app.timers.is_registered(_timer):
        bpy.app.timers.unregister(_timer)


CLASSI = (TrexMocapImpostazioni, TREX_OT_collega, TREX_OT_scollega,
          TREX_OT_registra, TREX_OT_carica, TREX_OT_riposo, TREX_PT_pannello)


def register():
    for c in CLASSI:
        bpy.utils.register_class(c)
    bpy.types.Scene.trex_mocap = bpy.props.PointerProperty(type=TrexMocapImpostazioni)


def unregister():
    ferma_tutto()
    del bpy.types.Scene.trex_mocap
    for c in reversed(CLASSI):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
