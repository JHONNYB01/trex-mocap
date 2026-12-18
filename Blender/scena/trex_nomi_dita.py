# Fixes the finger names: hand fingers are called DitoMano.N,
# foot toes Dito.N. Removes duplicates like "Dito.1.R.001".
# How to use: Scripting -> Open -> this file -> Run Script (▶).

import bpy

arms = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
if len(arms) != 1:
    raise RuntimeError("Expected exactly one skeleton.")
arm = arms[0]
if bpy.context.object is not None and bpy.context.object.mode == 'EDIT':
    bpy.ops.object.mode_set(mode='OBJECT')
ossa = arm.data.bones

gruppi = []  # (bone list, base name, side)
for s in ("L", "R"):
    for padre, base in ((f"Mano.{s}", "DitoMano"), (f"Metatarso.{s}", "Dito")):
        p = ossa.get(padre)
        if p is not None and p.children:
            figli = sorted(p.children, key=lambda b: b.name)
            gruppi.append((figli, base, s))

for k, (figli, base, s) in enumerate(gruppi):
    for j, b in enumerate(figli):
        b.name = f"_tmp_{k}_{j}"
fatto = []
for figli, base, s in gruppi:
    for j, b in enumerate(figli):
        b.name = f"{base}.{j + 1}.{s}"
        fatto.append(b.name)
print("Renamed:", ", ".join(fatto))
