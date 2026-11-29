"""
創業島：在 Blender 烘焙地面的環境光遮蔽（AO）→ assets/terrain-ao.png
=====================================================================
房子、地標、樹底下和山谷會自然變暗，three.js 把這張圖當成地面的乘法貼圖（island3d.js loadTerrainAO）。

1. 先取得場景資料（新增／移動建築後要重做）：
   打開創業島 → 切到「立體」→ 瀏覽器主控台執行
     copy(JSON.stringify(Island3D.bakeDump()))
   貼到 blender/scene-dump.json
2. 烘焙：
     python3 blender/bake_terrain_ao.py            # pip install bpy
     blender -b -P blender/bake_terrain_ao.py       # 或用 Blender
"""
import bpy, json, math, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(HERE, 'scene-dump.json')
OUT = os.path.join(ROOT, 'assets', 'terrain-ao.png')
SIZE = 1024
SAMPLES = 64

D = json.load(open(SRC, encoding='utf-8'))
bpy.ops.wm.read_factory_settings(use_empty=True)
SC = bpy.context.scene
B = lambda x, y, z: (x, -z, y)          # three.js (x, y 向上, z) → Blender (x, y, z 向上)

# ---------- 地形（和 island3d.js buildTerrain 同一張格網，uv 也一樣）
g = D['grid']; n = g['n']; x0, x1, step = g['x0'], g['x1'], g['step']
verts, faces, uvs = [], [], []
for j in range(n):
    for i in range(n):
        verts.append(B(x0 + i * step, D['h'][j * n + i], x0 + j * step))
for j in range(n - 1):
    for i in range(n - 1):
        a = j * n + i; faces.append((a, a + 1, a + n + 1, a + n))
me = bpy.data.meshes.new('terrain'); me.from_pydata(verts, [], faces); me.update()
uvl = me.uv_layers.new(name='UV')
for p in me.polygons:
    for li in p.loop_indices:
        vi = me.loops[li].vertex_index; i, j = vi % n, vi // n
        uvl.data[li].uv = (i / (n - 1), j / (n - 1))
for p in me.polygons: p.use_smooth = True
terrain = bpy.data.objects.new('terrain', me); SC.collection.objects.link(terrain)

# ---------- 遮擋物
def cube(mn, mx):
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.active_object
    a, b = B(*mn), B(*mx)
    o.location = [(a[k] + b[k]) / 2 for k in range(3)]; o.scale = [abs(b[k] - a[k]) for k in range(3)]
for bx in D['boxes']:
    cube(bx[:3], bx[3:])
for x, y, z, r, h in D.get('cyls', []):                      # 地標底座、拱門柱子
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=r, depth=h, location=B(x, y + h / 2, z))
for x, y, z, k, pine in D['trees']:
    if pine:
        bpy.ops.mesh.primitive_cone_add(vertices=10, radius1=.22 * k, radius2=0, depth=.6 * k, location=B(x, y + .5 * k, z))
    else:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=.36 * k, location=B(x, y + .58 * k, z))
    bpy.ops.mesh.primitive_cylinder_add(vertices=6, radius=.05 * k, depth=.4 * k, location=B(x, y + .2 * k, z))
for x, y, z, r in D['rocks']:
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=r, location=B(x, y, z))

# ---------- 烘焙
SC.render.engine = 'CYCLES'; SC.cycles.samples = SAMPLES; SC.cycles.device = 'CPU'
SC.world = bpy.data.worlds.new('w'); SC.world.light_settings.distance = 1.8
img = bpy.data.images.new('ao', SIZE, SIZE, alpha=False, float_buffer=True)
mat = bpy.data.materials.new('t'); mat.use_nodes = True
node = mat.node_tree.nodes.new('ShaderNodeTexImage'); node.image = img
mat.node_tree.nodes.active = node; terrain.data.materials.append(mat)
bpy.ops.object.select_all(action='DESELECT'); terrain.select_set(True); bpy.context.view_layer.objects.active = terrain
SC.render.bake.margin = 8
bpy.ops.object.bake(type='AO')

# ---------- 去雜訊＋調亮暗比例：沒遮擋＝1.0（不改變顏色），最暗約 0.42
a = np.array(img.pixels[:], dtype=np.float32).reshape(SIZE, SIZE, 4)[:, :, 0]
def blur(x, r):
    k = np.ones(2 * r + 1) / (2 * r + 1)
    x = np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode='edge'), k, 'valid'), 0, x)
    return np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode='edge'), k, 'valid'), 1, x)
a = blur(blur(a, 4), 3)
v = .4 + .6 * np.clip(a, 0, 1) ** 2.2
v = np.clip(v / max(np.percentile(v, 92), 1e-3), 0, 1)       # 大部分空地剛好是 1.0
os.makedirs(os.path.dirname(OUT), exist_ok=True)
g8 = np.flipud((v * 255 + .5).astype(np.uint8))                # Blender 像素第 0 列在最下面；PNG 第 0 列在最上面
try:
    from PIL import Image
    Image.fromarray(g8, 'L').save(OUT, optimize=True)
except ImportError:                                             # Blender 內建 Python 沒有 PIL：用 Blender 存
    out = bpy.data.images.new('out', SIZE, SIZE, alpha=False)
    out.colorspace_settings.name = 'Non-Color'
    px = np.ones((SIZE, SIZE, 4), dtype=np.float32); px[:, :, 0] = px[:, :, 1] = px[:, :, 2] = v
    out.pixels.foreach_set(px.ravel()); out.update()
    out.filepath_raw = OUT; out.file_format = 'PNG'; out.save()
print('AO_DONE', OUT, os.path.getsize(OUT), 'bytes', 'min %.2f' % v.min())
