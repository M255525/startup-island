"""
創業島：Blender 模型套件（island-kit.glb）
=========================================
用 Blender 的 Python（bpy）以程式建出立體島用的模型，烘焙環境光遮蔽（AO）到頂點色，匯出 GLB。
three.js（island3d.js 的 KIT 段落）載入後會換成卡通材質＋描邊；載入失敗就退回原本程式拼出來的造型。

執行（任一種）：
  blender -b -P blender/build_island_kit.py -- assets/island-kit.glb
  python3 blender/build_island_kit.py assets/island-kit.glb      # pip install bpy（Blender 當 Python 模組）

座標慣例：Blender Z 朝上，「正面」朝 -Y（匯出成 glTF 後是 three.js 的 +Z，與 island3d.js 的門口方向一致）。
材質名稱就是給 three.js 的指令：
  C_rrggbb      固定顏色 → 烘焙後併成一個「VC」材質（顏色×AO 寫在頂點色）
  GRAD_aaaaaa_bbbbbb  依面朝上的程度由 a 漸變到 b（岩石長青苔）→ 也併進 VC
  ROOF/WALL/ACCENT/TRIM/STRIPE  由 three.js 依場地主色上色（頂點色只有 AO）
  GLOW_rrggbb   會發光（晚上更亮）；LAMP＝建築自己的夜燈材質；GLASS_rrggbb 半透明
物件名稱含 noink 的不加描邊（細繩、旗面）。動畫零件是獨立子物件，原點就是旋轉軸心。
"""
import bpy, bmesh, math, random, sys, os
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
OUT = os.path.abspath(argv[0] if argv else 'assets/island-kit.glb')
FAST = '--fast' in argv            # 測試用：不烘焙 AO
random.seed(20261129)

bpy.ops.wm.read_factory_settings(use_empty=True)
SC = bpy.context.scene
PI = math.pi

# ---------------------------------------------------------------- 材質
def hexrgb(h):
    h = h.lstrip('#'); return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
def lin(c): return tuple(x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c)

def M(name):
    m = bpy.data.materials.get(name)
    if m: return m
    m = bpy.data.materials.new(name)
    col = '#cccccc'
    if '_' in name and name.split('_')[0] in ('C', 'GLOW', 'GLASS'): col = '#' + name.split('_')[1]
    elif name.startswith('GRAD_'): col = '#' + name.split('_')[1]
    m.diffuse_color = (*lin(hexrgb(col)), 1)
    return m

# ---------------------------------------------------------------- 基本形狀
def _finish(o, mat, loc, rot, bevel, seg, smooth, name):
    o.location = loc; o.rotation_euler = rot
    bpy.ops.object.select_all(action='DESELECT'); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel:
        b = o.modifiers.new('bev', 'BEVEL'); b.width = bevel; b.segments = seg; b.limit_method = 'ANGLE'; b.angle_limit = math.radians(35)
        bpy.ops.object.modifier_apply(modifier='bev')
    o.data.materials.clear(); o.data.materials.append(M(mat))
    for p in o.data.polygons: p.use_smooth = smooth
    if name: o.name = name
    return o

def box(dim, mat, loc=(0, 0, 0), rot=(0, 0, 0), bevel=0, seg=2, name=None):
    bpy.ops.mesh.primitive_cube_add(size=1); o = bpy.context.active_object; o.scale = dim
    return _finish(o, mat, loc, rot, bevel, seg, False, name)

def cyl(r, d, mat, loc=(0, 0, 0), rot=(0, 0, 0), n=16, bevel=0, smooth=True, r2=None, name=None, fill=True):
    if r2 is None: bpy.ops.mesh.primitive_cylinder_add(vertices=n, radius=r, depth=d, end_fill_type='NGON' if fill else 'NOTHING')
    else: bpy.ops.mesh.primitive_cone_add(vertices=n, radius1=r, radius2=r2, depth=d, end_fill_type='NGON' if fill else 'NOTHING')
    o = bpy.context.active_object
    _finish(o, mat, loc, rot, bevel, 2, smooth, name)
    if smooth: sharpen(o, 50)
    return o

def sph(r, mat, loc=(0, 0, 0), scale=(1, 1, 1), rot=(0, 0, 0), seg=20, ring=12, name=None, smooth=True):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=ring, radius=r); o = bpy.context.active_object; o.scale = scale
    return _finish(o, mat, loc, rot, 0, 0, smooth, name)

def tor(R, r, mat, loc=(0, 0, 0), rot=(0, 0, 0), n=32, m=8, name=None, arc=None):
    bpy.ops.mesh.primitive_torus_add(major_radius=R, minor_radius=r, major_segments=n, minor_segments=m)
    o = bpy.context.active_object
    if arc is not None:                                     # 只留一段弧（0..arc）
        bm = bmesh.new(); bm.from_mesh(o.data)
        kill = [v for v in bm.verts if (math.atan2(v.co.y, v.co.x) % (2 * PI)) > arc + 1e-3]
        bmesh.ops.delete(bm, geom=kill, context='VERTS'); bm.to_mesh(o.data); bm.free()
    return _finish(o, mat, loc, rot, 0, 0, True, name)

def lathe(prof, mat, n=24, loc=(0, 0, 0), rot=(0, 0, 0), name=None, smooth=True, sharp=50):
    """prof = [(半徑, 高度), ...] 由下往上；半徑 0 的點收成一點"""
    me = bpy.data.meshes.new('lathe'); bm = bmesh.new(); rings = []
    for r, z in prof:
        if r < 1e-6: rings.append([bm.verts.new((0, 0, z))])
        else: rings.append([bm.verts.new((r * math.cos(i / n * 2 * PI), r * math.sin(i / n * 2 * PI), z)) for i in range(n)])
    for a, b in zip(rings, rings[1:]):
        if len(a) == 1 and len(b) == 1: continue
        for i in range(n):
            if len(a) == 1: bm.faces.new((a[0], b[i], b[(i + 1) % n]))
            elif len(b) == 1: bm.faces.new((a[i], a[(i + 1) % n], b[0]))
            else: bm.faces.new((a[i], a[(i + 1) % n], b[(i + 1) % n], b[i]))
    if len(rings[0]) > 1: bm.faces.new(list(reversed(rings[0])))
    if len(rings[-1]) > 1: bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new(name or 'lathe', me); SC.collection.objects.link(o)
    _finish(o, mat, loc, rot, 0, 0, smooth, name)
    if smooth: sharpen(o, sharp)
    return o

def shape(pts, depth, mat, loc=(0, 0, 0), rot=(0, 0, 0), bevel=0.0, name=None, res=3):
    """2D 輪廓 (x, z) 往 Y 方向擠出（正面朝 -Y）。pts 可含 ('q', cx, cz, x, z) 二次曲線"""
    cu = bpy.data.curves.new('sh', 'CURVE'); cu.dimensions = '2D'; cu.fill_mode = 'BOTH'
    cu.extrude = depth / 2; cu.bevel_depth = bevel; cu.bevel_resolution = 2; cu.resolution_u = res
    sp = cu.splines.new('POLY'); flat = []
    last = None
    for p in pts:
        if p[0] == 'q':
            _, cx, cz, x, z = p
            st = max(2, res * 2)
            for k in range(1, st + 1):
                t = k / st; flat.append(((1 - t) ** 2 * last[0] + 2 * (1 - t) * t * cx + t * t * x, (1 - t) ** 2 * last[1] + 2 * (1 - t) * t * cz + t * t * z))
            last = (x, z)
        else: flat.append(p); last = p
    sp.points.add(len(flat) - 1)
    for i, (x, z) in enumerate(flat): sp.points[i].co = (x, z, 0, 1)
    sp.use_cyclic_u = True
    o = bpy.data.objects.new('sh', cu); SC.collection.objects.link(o)
    bpy.ops.object.select_all(action='DESELECT'); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.convert(target='MESH'); o = bpy.context.active_object
    o.rotation_euler = (PI / 2, 0, 0); bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    _finish(o, mat, loc, rot, 0, 0, bevel > 0, name)
    if bevel > 0: sharpen(o, 40)
    return o

def rod(a, b, r, mat, n=8, name=None):
    a, b = Vector(a), Vector(b); d = b - a
    o = cyl(r, d.length, mat, n=n, name=name)
    o.matrix_world = Matrix.Translation((a + b) / 2) @ d.to_track_quat('Z', 'Y').to_matrix().to_4x4()
    apply_all(o); return o

def sharpen(o, deg):
    try: o.data.set_sharp_from_angle(angle=math.radians(deg))
    except Exception: pass

def apply_all(o):
    bpy.ops.object.select_all(action='DESELECT'); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

def join(objs, name):
    objs = [o for o in objs if o]
    for o in objs: apply_all(o)
    bpy.ops.object.select_all(action='DESELECT')
    for o in objs: o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1: bpy.ops.object.join()
    o = bpy.context.active_object; o.name = name; o.data.name = name
    return o

def at(o, pivot):
    """把已經在世界座標建好的零件，原點移到 pivot（動畫軸心），幾何位置不變"""
    pv = Vector(pivot); o.data.transform(Matrix.Translation(-pv)); o.location = pv; return o

def parent(child, par):
    bpy.context.view_layer.update()                     # matrix_world 要先更新，否則剛設定的位置會遺失
    mw = child.matrix_world.copy(); child.parent = par; child.matrix_world = mw
    bpy.context.view_layer.update()

ASSETS = {}            # 名稱 → (根物件, 烘焙時要不要墊地板)
def asset(name, objs, ground=True):
    root = join(objs, name) if isinstance(objs, list) else objs
    ASSETS[name] = (root, ground); return root

# ================================================================ 場地地標
# 尺寸沿用 island3d.js 原本的 MARKS（three.js 會再依場地空間放大 1.1～2.1 倍）
def mark_idea():                                        # 點子公園：大燈泡
    P = []
    P.append(lathe([(0, 0), (.27, 0), (.28, .03), (.25, .06), (.22, .07), (.2, .16), (.17, .17), (0, .17)], 'C_e9e1d0', n=24, sharp=30))
    for k in range(12):                                 # 花圃：五瓣小花
        a = k / 12 * 2 * PI; x, y = math.cos(a) * .235, math.sin(a) * .235
        col = ['C_ff9ec4', 'C_ffe066', 'C_ffffff', 'C_c7a6ff', 'C_ff8f8f'][k % 5]
        for j in range(5):
            b = j / 5 * 2 * PI; P.append(sph(.02, col, (x + math.cos(b) * .022, y + math.sin(b) * .022, .19), scale=(1, 1, .6), seg=6, ring=4))
        P.append(sph(.014, 'C_ffb347', (x, y, .2), seg=6, ring=4))
        P.append(sph(.034, 'C_6fb85c', (x, y, .17), scale=(1, 1, .5), seg=7, ring=4))
    # 螺紋燈座
    P.append(lathe([(0, .17), (.1, .17), (.11, .19)] + sum([[(.115, .2 + i * .028), (.1, .214 + i * .028)] for i in range(4)], []) + [(.115, .31), (.12, .33), (0, .33)], 'C_b9c2c8', n=20, sharp=70))
    root = asset('mark_idea', P)
    bulb = lathe([(.12, .33), (.13, .36), (.17, .42), (.235, .5), (.255, .56), (.25, .62), (.22, .68), (.16, .73), (.08, .755), (0, .76)], 'GLASS_fff6b0', n=28)
    bulb.name = 'bulb_noink'; parent(bulb, root)
    fil = join([rod((-.05, 0, .34), (-.05, 0, .5), .006, 'GLOW_ff9a3c'), rod((.05, 0, .34), (.05, 0, .5), .006, 'GLOW_ff9a3c'),
                tor(.05, .008, 'GLOW_ff9a3c', (0, 0, .5), (PI / 2, 0, 0), n=18, m=5, arc=PI)], 'filament_noink'); parent(fil, root)
    rays = []
    for i in range(8):
        a = i / 8 * 2 * PI
        rays.append(shape([(-.018, 0), (.018, 0), (.01, .11), (-.01, .11)], .02, 'GLOW_fff3a8', bevel=.006,
                          loc=(math.cos(a) * .33, 0, .55 + math.sin(a) * .33), rot=(0, -(a - PI / 2), 0)))
    r = join(rays, 'rays'); parent(r, root)

def mark_strategy():                                    # 策略山丘：棋盤＋國王、城堡、騎士、小兵
    P = [box((.86, .86, .05), 'C_8a6a4a', (0, 0, .025), bevel=.012)]
    for i in range(4):
        for j in range(4):
            P.append(box((.19, .19, .012), 'C_f4ead8' if (i + j) % 2 else 'C_5a4a6e', (-.3 + i * .2, -.3 + j * .2, .056)))
    LIGHT, DARK = 'C_f1ecff', 'C_4a3d66'
    def base(x, y, m, h):
        return [lathe([(0, .062), (.12, .062), (.12, .08), (.1, .095), (.085, .1), (.06, .12), (.05, .12 + h * .6), (.062, .12 + h * .8), (.08, .12 + h), (.06, .135 + h), (0, .135 + h)], m, n=18, loc=(x, y, 0), sharp=35)]
    # 國王
    P += base(0, 0, LIGHT, .34)
    P.append(sph(.085, LIGHT, (0, 0, .53), scale=(1, 1, .85)))
    P.append(box((.03, .03, .14), LIGHT, (0, 0, .66), bevel=.006)); P.append(box((.1, .03, .03), LIGHT, (0, 0, .67), bevel=.006))
    # 城堡
    P += base(.3, .1, DARK, .2)
    P.append(cyl(.085, .08, DARK, (.3, .1, .38), n=20))
    for k in range(6):
        a = k / 6 * 2 * PI; P.append(box((.04, .035, .05), DARK, (.3 + math.cos(a) * .07, .1 + math.sin(a) * .07, .445), (0, 0, a), bevel=.005))
    # 騎士：底座＋擠出的馬頭側影
    P += base(-.26, .16, DARK, .1)
    P.append(shape([(-.05, 0), (.05, 0), (.06, .06), ('q', .05, .14, -.01, .18), (-.06, .2), (-.1, .14), ('q', -.11, .1, -.07, .1), (-.03, .09), ('q', -.06, .04, -.05, 0)], .07, DARK,
                   bevel=.012, loc=(-.26, .16, .245), rot=(0, 0, PI / 2)))
    P.append(sph(.012, 'C_ffffff', (-.255, .1, .44), seg=8, ring=6))
    # 小兵
    for x, y in ((-.05, -.3), (.2, -.28)):
        P.append(lathe([(0, .062), (.075, .062), (.075, .075), (.05, .09), (.032, .2), (.055, .21), (.03, .22), (0, .22)], LIGHT if x < 0 else DARK, n=20, loc=(x, y, 0), sharp=35))
        P.append(sph(.045, LIGHT if x < 0 else DARK, (x, y, .26)))
    P.append(cyl(.012, .95, 'C_3c4a52', (-.36, -.36, .5), n=8))
    P.append(sph(.025, 'C_ffd23f', (-.36, -.36, .98)))
    root = asset('mark_strategy', P)
    fl = shape([(0, 0), (.3, 0), ('q', .27, -.09, .3, -.18), (0, -.18)], .006, 'ACCENT', loc=(-.36, -.36, .9))
    fl = at(join([fl], 'flag_noink'), (-.36, -.36, .9)); parent(fl, root)

def mark_school():                                      # 創業學校：大鉛筆＋書本堆＋鞦韆
    P = []
    pen = []
    pen.append(cyl(.075, .58, 'C_ffd23f', (0, 0, .43), n=6, smooth=False))
    for z in (.73, .745, .76): pen.append(cyl(.079, .012, 'C_c9ced3', (0, 0, z), n=24))
    pen.append(cyl(.078, .06, 'C_d7dbe0', (0, 0, .745), n=24))
    pen.append(lathe([(.074, .772), (.074, .84), (.06, .86), (0, .865)], 'C_ff8fab', n=20))
    pen.append(cyl(.075, .12, 'C_f3d4a5', (0, 0, .08), n=6, r2=.025, smooth=False))
    pen.append(cyl(.025, .045, 'C_3b2f3a', (0, 0, .0), n=6, r2=0.002))
    p = join(pen, 'pencil')
    p.matrix_world = Matrix.Translation((-.05, 0, .06)) @ Matrix.Rotation(-.18, 4, 'Y'); apply_all(p); P.append(p)
    # 書本堆
    for i, (c, w, rot) in enumerate((('C_4f9dff', .34, .1), ('C_ff6f59', .3, -.15), ('C_6fcf5a', .27, .3))):
        P.append(box((w, .22, .06), c, (-.3, .15, .03 + i * .062), (0, 0, rot), bevel=.01))
        P.append(box((w - .03, .205, .045), 'C_fbf6ea', (-.3 + .012, .15, .03 + i * .062), (0, 0, rot)))
    # 鞦韆架
    for s in (-1, 1):
        for k in (-1, 1): P.append(rod((.42 + s * .24, k * .12, 0), (.42 + s * .2, 0, .5), .016, 'C_e07a5f'))
    P.append(rod((.2, 0, .5), (.64, 0, .5), .018, 'C_c9623f'))
    root = asset('mark_school', P)
    seat = join([box((.17, .07, .02), 'ACCENT', (.42, 0, .19), bevel=.006),
                 rod((.36, 0, .2), (.36, 0, .49), .004, 'C_5a4632'), rod((.48, 0, .2), (.48, 0, .49), .004, 'C_5a4632')], 'seat')
    at(seat, (.42, 0, .49)); parent(seat, root)

def mark_calc():                                        # 試算港：創業看板的框（看板內容 three.js 用畫布畫）
    P = []
    for s in (-1, 1):
        P.append(box((.12, .12, .1), 'C_c9c2b2', (s * .47, 0, .05), bevel=.015))
        P.append(cyl(.03, 1.0, 'C_5b6770', (s * .47, 0, .55), n=12))
        P.append(sph(.04, 'C_5b6770', (s * .47, 0, 1.36)))
    P.append(box((1.1, .07, .72), 'ACCENT', (0, 0, .95), bevel=.012))          # 看板外框（前面的畫面由 three.js 蓋上）
    P.append(box((1.18, .16, .05), 'TRIM', (0, -.0, 1.34), bevel=.01))         # 頂蓋
    P.append(shape([(-.6, 0), (.6, 0), (.5, .08), (-.5, .08)], .2, 'ACCENT', loc=(0, .1, 1.36), bevel=.006))
    for s in (-1, 1):                                    # 兩盞投射燈
        P.append(rod((s * .32, -.04, 1.33), (s * .32, -.2, 1.42), .01, 'C_3c4a52'))
        P.append(cyl(.035, .06, 'C_3c4a52', (s * .32, -.22, 1.42), (PI / 2.6, 0, 0), n=12))
    root = asset('mark_calc', P)
    gl = join([sph(.026, 'GLOW_fff3a8', (s * .32, -.245, 1.41), seg=10, ring=6) for s in (-1, 1)], 'lamps_noink'); parent(gl, root)

def mark_fund():                                        # 資金廣場：金色撲滿＋金幣堆＋錢袋
    G = 'C_f7c948'
    P = []
    body = sph(.24, G, (0, 0, .27), scale=(1.28, 1, 1), seg=28, ring=18); P.append(body)
    P.append(lathe([(.085, 0), (.092, .02), (.09, .08), (.08, .09), (0, .09)], G, n=20, loc=(.28, 0, .25), rot=(0, PI / 2, 0)))
    for s in (-1, 1):
        P.append(sph(.014, 'C_8a5a1a', (.372, s * .03, .25), seg=8, ring=6))
        P.append(sph(.022, 'C_2b2140', (.24, s * .1, .33), seg=10, ring=8))
        P.append(sph(.008, 'C_ffffff', (.255, s * .1 + .006, .342), seg=6, ring=4))
        P.append(shape([(-.05, 0), (.05, 0), (0, .09)], .025, G, bevel=.01, loc=(.13, s * .11, .47), rot=(s * .35, 0, PI / 2)))
        P.append(sph(.03, 'C_ff9ec4', (.27, s * .14, .27), scale=(1, 1, .6), seg=10, ring=6))
    for q in ((.15, .12), (.15, -.12), (-.15, .12), (-.15, -.12)): P.append(cyl(.055, .1, G, (q[0], q[1], .05), n=16, bevel=.01))
    P.append(box((.13, .025, .012), 'C_6b4a10', (0, 0, .512)))                                 # 投幣孔
    # 捲尾巴
    pts = [(-.3 - .04 * math.cos(t), .045 * math.sin(t), .3 + t * .012) for t in [i * .5 for i in range(14)]]
    for a, b in zip(pts, pts[1:]): P.append(rod(a, b, .012, G, n=6))
    # 金幣堆（有邊框的金幣）
    coin = lambda x, y, z, r=0: lathe([(0, 0), (.072, 0), (.072, .03), (.056, .03), (.056, .024), (0, .024)], G, n=16, loc=(x, y, z), rot=(0, 0, r), sharp=30)
    for st in ((.44, .12, 4), (.4, -.22, 6), (-.42, .2, 3)):
        for i in range(st[2]): P.append(coin(st[0] + random.uniform(-.008, .008), st[1] + random.uniform(-.008, .008), i * .031))
    # 錢袋
    P.append(sph(.12, 'C_c8a06a', (-.36, -.18, .11), scale=(1, 1, .95), seg=18, ring=12))
    P.append(cyl(.05, .06, 'C_b48a54', (-.36, -.18, .24), n=14, r2=.07))
    P.append(tor(.045, .012, 'C_8a5a34', (-.36, -.18, .215), n=16, m=6))
    P.append(shape([(-.04, 0), (.04, 0), (.03, .02), (.0, .1), (-.03, .02)], .01, 'C_8a5a1a', loc=(-.36, -.3, .07)))
    root = asset('mark_fund', P)
    c = coin(0, 0, 0); c.rotation_euler = (PI / 2, 0, 0); apply_all(c); c.data.transform(Matrix.Translation((0, 0, .0))); c.name = 'coin'
    c.location = (0, 0, .62); parent(c, root)

def heart(depth, mat):
    return shape([(0, -.12), ('q', -.26, .02, -.14, .17), ('q', -.06, .22, 0, .1), ('q', .06, .22, .14, .17), ('q', .26, .02, 0, -.12)], depth, mat, bevel=.03, res=6)

def mark_brand():                                       # 品牌街：愛心氣球＋禮物盒
    P = [box((.24, .24, .2), 'ACCENT', (0, 0, .1), bevel=.012)]
    P.append(box((.25, .05, .205), 'C_ffd23f', (0, 0, .102))); P.append(box((.05, .25, .205), 'C_ffd23f', (0, 0, .102)))
    for s in (-1, 1): P.append(tor(.045, .014, 'C_ffd23f', (s * .04, 0, .225), (0, PI / 2 + s * .5, 0), n=16, m=6))
    root = asset('mark_brand', P)
    for i, (x, col, k) in enumerate(((0, 'C_ff6f91', 1), (.22, 'C_ffb3c6', .8), (-.2, 'C_ff8fa8', .85))):
        h = heart(.06, col); h.scale = (k * 1.3,) * 3; apply_all(h)
        hl = sph(.02, 'C_ffffff', (-.07 * k, -.05, .1 * k), scale=(1, .4, 1.4), seg=8, ring=6)   # 反光
        b = join([h, hl], 'balloon%d' % i); b.location = (x, 0, .98 + i * .08); parent(b, root)
        s = rod((x * .45, 0, .2), (x, 0, .98 + i * .08 - .16 * k), .004, 'C_ffffff', n=4, name='string%d_noink' % i); parent(s, root)

def corrugated(w, h, d, mat, rib=.045):
    parts = [box((w, d, h), mat, (0, 0, 0), bevel=.006)]
    n = int(w / rib)
    for i in range(n):
        parts.append(box((rib * .45, d + .016, h * .86), mat, (-w / 2 + (i + .5) * w / n, 0, 0)))
    return join(parts, 'crate')

def container(col, loc, rot=0, w=.6, h=.28, d=.28):
    c = corrugated(w, h, d, col)
    door = box((.012, d * .92, h * .9), col, (w / 2 + .004, 0, 0))
    bars = [box((.016, .012, h * .86), 'C_d7dbe0', (w / 2 + .012, y, 0)) for y in (-.06, .06)]
    frame = [box((w + .01, d + .01, .02), 'C_3c4a52', (0, 0, z)) for z in (-h / 2, h / 2)]
    c = join([c, door] + bars + frame, 'cont')
    c.matrix_world = Matrix.Translation(loc) @ Matrix.Rotation(rot, 4, 'Z'); apply_all(c); return c

def truss(h, w, mat, z0=0):
    P = []
    for sx in (-1, 1):
        for sy in (-1, 1): P.append(box((.022, .022, h), mat, (sx * w / 2, sy * w / 2, z0 + h / 2)))
    n = int(h / .16)
    for i in range(n):
        z = z0 + i * h / n
        for side in range(4):
            a = [(-w / 2, -w / 2), (w / 2, -w / 2), (w / 2, w / 2), (-w / 2, w / 2)]
            p, q = a[side], a[(side + 1) % 4]
            P.append(rod((p[0], p[1], z), (q[0], q[1], z + h / n), .007, mat, n=5))
    return P

def mark_ecom():                                        # 電商碼頭：疊貨櫃＋塔式吊車
    P = [box((1.3, .8, .04), 'C_9aa3a8', (.0, 0, .02), bevel=.01)]
    C5 = ['C_e85d5d', 'C_4f9dff', 'C_f4b942', 'C_2ec4b6', 'C_9d8cf2']
    for i, q in enumerate(((-.3, -.15, .18), (-.3, .15, .18), (-.3, -.15, .46), (.33, 0, .18), (.33, 0, .46))):
        P.append(container(C5[i], q, .06 if i == 3 else 0))
    # 吊車塔身
    P += truss(1.3, .12, 'C_ffc93c', .04)
    P = [p for p in P]
    for p in P[-0:]: pass
    P.append(box((.2, .2, .06), 'C_8d979e', (0, 0, .07)))
    root = asset('mark_ecom', P)
    H = 1.36                                             # 吊臂（會旋轉）：原點在塔頂
    J = [box((1.2, .07, .07), 'C_ffc93c', (-.3, 0, H))]
    for i in range(10): J.append(rod((-.85 + i * .11, 0, H + .035), (-.8 + i * .11, 0, H + .13), .007, 'C_ffc93c', n=5))
    J.append(box((1.2, .02, .02), 'C_ffc93c', (-.3, 0, H + .13)))
    J.append(box((.2, .16, .16), 'C_3c4a52', (.28, 0, H - .02), bevel=.015))      # 配重
    J.append(box((.14, .13, .13), 'C_f4f1e8', (.08, -.02, H - .12), bevel=.015))  # 駕駛室
    J.append(box((.12, .005, .07), 'GLASS_bfe9ff', (.08, -.088, H - .1)))
    J.append(cyl(.025, .3, 'C_ffc93c', (0, 0, H + .2), n=6, r2=.005))
    J.append(container('C_ff8f5a', (-.75, 0, H - .55), 0, .3, .14, .14))         # 吊著的小貨櫃
    jib = at(join(J, 'jib'), (0, 0, H)); parent(jib, root)
    rope = rod((-.75, 0, H - .02), (-.75, 0, H - .47), .004, 'C_3b2f3a', n=4, name='rope_noink'); parent(rope, jib)

def mark_play():                                        # 歡樂遊樂園：摩天輪
    P = [box((.95, .5, .06), 'C_e8dcc6', (0, 0, .03), bevel=.012)]
    for i in range(3): P.append(box((.28, .1, .03), 'C_d8cbb2', (0, -.3 - i * .06, .045 - i * .015)))
    for s in (-1, 1):
        for f in (-1, 1):
            P.append(rod((s * .4, f * .17, .06), (0, f * .1, 1.15), .028, 'C_b98a5a', n=8))
        P.append(rod((s * .26, -.12, .45), (s * .26, .12, .45), .012, 'C_b98a5a', n=6))
    P.append(cyl(.05, .26, 'C_8d6a44', (0, 0, 1.15), (PI / 2, 0, 0), n=12))
    P.append(box((.2, .16, .2), 'ACCENT', (.36, .1, .16), bevel=.015))           # 售票亭
    P.append(cyl(.14, .08, 'C_ffffff', (.36, .1, .3), n=12, r2=.02))
    root = asset('mark_play', P)
    W = []
    for y in (-.07, .07): W.append(tor(.75, .022, 'ACCENT', (0, y, 0), (PI / 2, 0, 0), n=48, m=8))
    for y in (-.07, .07): W.append(tor(.45, .012, 'C_f6d6ee', (0, y, 0), (PI / 2, 0, 0), n=36, m=6))
    W.append(cyl(.07, .24, 'C_ffd23f', (0, 0, 0), (PI / 2, 0, 0), n=16))
    for i in range(12):
        a = i / 12 * 2 * PI
        for y in (-.07, .07): W.append(rod((0, y, 0), (math.cos(a) * .75, y, math.sin(a) * .75), .009, 'C_f6d6ee', n=5))
        W.append(rod((math.cos(a) * .75, -.07, math.sin(a) * .75), (math.cos(a) * .75, .07, math.sin(a) * .75), .01, 'C_f6d6ee', n=5))
    wheel = join(W, 'wheel'); wheel.location = (0, 0, 1.15); parent(wheel, root)
    bulbs = join([sph(.03, 'GLOW_fff3a8', (math.cos(i / 24 * 2 * PI) * .75, -.1, math.sin(i / 24 * 2 * PI) * .75), seg=6, ring=4) for i in range(24)], 'bulbs_noink')
    bulbs.location = (0, 0, 1.15); parent(bulbs, wheel)
    bulbs.matrix_parent_inverse = Matrix(); bulbs.location = (0, 0, 0)
    CC = ['C_ffd23f', 'C_4f9dff', 'C_6fcf5a', 'C_ff6f59', 'C_9d8cf2', 'C_2ec4b6']
    for i in range(6):
        a = i / 6 * 2 * PI
        car = join([lathe([(0, -.2), (.07, -.2), (.1, -.17), (.11, -.1), (.105, -.06), (0, -.06)], CC[i], n=16, sharp=40),
                    cyl(.112, .03, 'C_ffffff', (0, 0, -.08), n=16),
                    lathe([(.11, -.06), (.12, -.05), (.08, -.02), (0, -.01)], 'C_ffffff', n=16),
                    rod((0, 0, -.01), (0, 0, .03), .008, 'C_8d979e', n=5)], 'car%d' % i)
        car.location = (math.cos(a) * .75, 0, math.sin(a) * .75); parent(car, wheel)
        car.matrix_parent_inverse = Matrix(); car.location = (math.cos(a) * .75, 0, math.sin(a) * .75)

def gear_mesh(R, teeth, th, mat):
    me = bpy.data.meshes.new('gear'); bm = bmesh.new(); pts = []
    n = teeth * 4
    for i in range(n):
        a = i / n * 2 * PI; k = i % 4
        r = R + .05 if k in (1, 2) else R
        a += (.02 if k == 1 else -.02 if k == 2 else 0)
        pts.append((math.cos(a) * r, math.sin(a) * r))
    bot = [bm.verts.new((x, -th / 2, y)) for x, y in pts]; top = [bm.verts.new((x, th / 2, y)) for x, y in pts]
    for i in range(n): bm.faces.new((bot[i], bot[(i + 1) % n], top[(i + 1) % n], top[i]))
    bm.faces.new(list(reversed(bot))); bm.faces.new(top)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new('gear', me); SC.collection.objects.link(o)
    return _finish(o, mat, (0, 0, 0), (0, 0, 0), .008, 2, False, None)

def mark_ops():                                         # 營運區：大齒輪＋菜園
    P = [box((.08, .08, .42), 'C_8d979e', (0, 0, .21), bevel=.01), box((.22, .16, .05), 'C_8d979e', (0, 0, .025), bevel=.01)]
    for r in range(3):                                   # 木框菜床
        y = -.2 + r * .2
        P.append(box((.52, .14, .07), 'C_a0714a', (.6, y, .035), bevel=.008))
        P.append(box((.48, .11, .02), 'C_6b4a2e', (.6, y, .07)))
        for c in range(4):
            x = .42 + c * .12
            if r == 0: P.append(sph(.045, 'C_7fd35e', (x, y, .1), scale=(1, 1, .8), seg=10, ring=8)); P.append(sph(.03, 'C_b6ea8a', (x, y, .12), seg=8, ring=6))
            elif r == 1:
                P.append(rod((x, y, .07), (x, y, .24), .006, 'C_8a6a44', n=4))
                for z in (.13, .19): P.append(sph(.028, 'C_ff6f59', (x + .025, y, z), seg=8, ring=6))
                P.append(sph(.04, 'C_6fcf5a', (x, y, .2), scale=(1, 1, 1.3), seg=8, ring=6))
            else:
                P.append(cyl(.02, .05, 'C_ff9a3c', (x, y, .07), n=8)); P.append(cyl(.03, .06, 'C_6fcf5a', (x, y, .12), n=6, r2=.002, smooth=False))
    # 澆水壺
    P.append(cyl(.06, .1, 'C_4f9dff', (.25, .3, .05), n=16)); P.append(rod((.3, .3, .05), (.38, .3, .13), .012, 'C_4f9dff'))
    P.append(tor(.04, .008, 'C_4f9dff', (.25, .3, .12), (PI / 2, 0, 0), n=14, m=5, arc=PI))
    root = asset('mark_ops', P)
    g = [gear_mesh(.26, 12, .08, 'ACCENT'), cyl(.09, .1, 'C_ffffff', (0, 0, 0), (PI / 2, 0, 0), n=18, bevel=.01), cyl(.035, .12, 'C_8d979e', (0, 0, 0), (PI / 2, 0, 0), n=12)]
    for i in range(5):
        a = i / 5 * 2 * PI + .3; g.append(cyl(.035, .1, 'C_ffffff', (math.cos(a) * .17, 0, math.sin(a) * .17), (PI / 2, 0, 0), n=12))
    gear = join(g, 'gear'); gear.location = (0, 0, .44); parent(gear, root)

# ================================================================ 建築零件
def roof_gable():                                       # 單位大小：寬 1（x）、深 1（y）、高 1（z）；屋脊沿 y
    P = []
    ang = math.atan2(1, .5); L = math.hypot(.5, 1)
    for s in (-1, 1):
        for i in range(6):                               # 一排排瓦片（階梯狀疊起來）
            u = i / 6
            u = (i + .5) / 6
            x = s * (.5 * (1 - u) + .894 * .035); z = u + .447 * .035
            b = box((L / 6 + .05, 1.08, .07), 'ROOF', (x, 0, z), (0, s * ang, 0), bevel=.015)
            P.append(b)
        P.append(box((.03, 1.1, .06), 'TRIM', (s * .53, 0, -.03)))
    P.append(cyl(.06, 1.12, 'ACCENT', (0, 0, 1.0), (PI / 2, 0, 0), n=10))     # 屋脊
    for s in (-1, 1):                                   # 山牆（外牆色）
        P.append(shape([(-.5, 0), (.5, 0), (0, 1)], .02, 'WALL', loc=(0, s * .49, 0)))
        P.append(sph(.07, 'C_ffffff', (0, s * .5, .45), scale=(1, .3, 1), seg=12, ring=8))       # 圓形氣窗
        P.append(sph(.05, 'C_5a7a9a', (0, s * .515, .45), scale=(1, .2, 1), seg=12, ring=8))
    asset('bk_roof_gable', P, ground=False)

def roof_hip():                                         # 涼亭的四角攢尖屋頂，角落微微翹起；單位：寬 1、高 1
    me = bpy.data.meshes.new('hip'); bm = bmesh.new(); K, Mn = 9, 10
    rings = []
    for k in range(K + 1):
        t = 1 - k / K; a = .5 * t
        z = (1 - t) ** 1.0 * .92 * (1 - .35 * t * (1 - t))
        ring = []
        for side in range(4):
            for j in range(Mn):
                u = j / Mn
                c = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
                p0, p1 = c[side], c[(side + 1) % 4]
                x = (p0[0] + (p1[0] - p0[0]) * u) * a; y = (p0[1] + (p1[1] - p0[1]) * u) * a
                corner = max(0, 1 - min(u, 1 - u) * 4.4)
                zz = z + .12 * t ** 2 * (corner ** 2)
                ring.append(bm.verts.new((x * (1 + .08 * t * corner), y * (1 + .08 * t * corner), zz)))
        rings.append(ring)
    n = 4 * Mn
    for a_, b_ in zip(rings, rings[1:]):
        for i in range(n): bm.faces.new((a_[i], a_[(i + 1) % n], b_[(i + 1) % n], b_[i]))
    top = bm.verts.new((0, 0, .95))
    for i in range(n): bm.faces.new((rings[-1][i], rings[-1][(i + 1) % n], top))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if sum(f.normal.z for f in bm.faces) < 0: bmesh.ops.reverse_faces(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new('hip', me); SC.collection.objects.link(o)
    sol = o.modifiers.new('s', 'SOLIDIFY'); sol.thickness = .05; sol.offset = -1
    bpy.ops.object.select_all(action='DESELECT'); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier='s')
    _finish(o, 'ROOF', (0, 0, 0), (0, 0, 0), 0, 0, True, None); sharpen(o, 30)
    P = [o]
    for c in ((-1, -1), (1, -1), (1, 1), (-1, 1)):       # 四條垂脊＋翹角的小球
        pts = []
        for k in range(K + 1):
            t = 1 - k / K; a = .5 * t
            z = (1 - t) * .92 * (1 - .35 * t * (1 - t)) + .12 * t ** 2 + .03
            pts.append((c[0] * a * (1 + .08 * t), c[1] * a * (1 + .08 * t), z))
        for p, q in zip(pts, pts[1:]): P.append(rod(p, q, .025, 'TRIM', n=6))
        P.append(sph(.04, 'ACCENT', pts[0], seg=10, ring=8))
    P.append(lathe([(0, .9), (.08, .92), (.06, 1.0), (.09, 1.06), (.05, 1.14), (0, 1.22)], 'ACCENT', n=14))   # 寶頂
    asset('bk_roof_hip', P, ground=False)

def door():                                             # 住家門：原點在門底、牆面上；寬約 .2、高約 .3
    P = [box((.2, .03, .3), 'TRIM', (0, -.005, .15), bevel=.006),
         box((.15, .035, .25), 'C_8a5a34', (0, -.012, .125), bevel=.004)]
    for z in (.07, .18): P.append(box((.1, .04, .07), 'C_744a2a', (0, -.014, z), bevel=.008))
    P.append(sph(.012, 'C_ffd23f', (.05, -.035, .13), seg=8, ring=6))
    P.append(box((.26, .1, .035), 'C_cfc6b4', (0, -.06, .017), bevel=.006))          # 台階
    P.append(box((.3, .16, .02), 'C_bdb3a0', (0, -.1, -.0), bevel=.004))
    P.append(shape([(-.15, 0), (.15, 0), (0, .07)], .14, 'ROOF', loc=(0, -.07, .32), bevel=.008))   # 小雨遮
    P.append(box((.03, .03, .05), 'C_3c4a52', (.13, -.03, .27)))
    root = asset('bk_door', P, ground=False)
    l = sph(.022, 'LAMP', (.13, -.05, .25), seg=10, ring=8, name='lamp_noink'); parent(l, root)

def door_wide():                                        # 倉庫捲門：寬 .44、高 .66（three.js 依建築寬度橫向縮放）
    P = [box((.5, .03, .7), 'TRIM', (0, -.004, .35), bevel=.008)]
    for i in range(11): P.append(box((.44, .04, .052), 'C_9aa3a8', (0, -.012, .03 + i * .06), bevel=.008))
    P.append(box((.1, .045, .02), 'C_3c4a52', (0, -.03, .06)))
    P.append(box((.56, .22, .05), 'C_cfc6b4', (0, -.1, .02), bevel=.01))
    for s in (-1, 1): P.append(box((.04, .06, .12), 'C_ffc93c', (s * .26, -.05, .06), bevel=.008))     # 防撞柱
    P.append(box((.3, .02, .07), 'ACCENT', (0, -.02, .77), bevel=.005))
    asset('bk_door_wide', P, ground=False)

def chimney():
    P = [box((.12, .12, .3), 'C_b5654a', (0, 0, .15), bevel=.008)]
    for z in (.06, .14, .22): P.append(box((.125, .125, .012), 'C_9b5240', (0, 0, z)))
    P.append(box((.16, .16, .035), 'C_6e6e6e', (0, 0, .31), bevel=.008))
    asset('bk_chimney', P, ground=False)

def awning():                                           # 商店遮陽棚：寬 1（x），從牆面往前伸 .28、往下斜；前緣波浪垂簾
    P = []
    n = 8
    for i in range(n):
        x = -.5 + (i + .5) / n
        m = 'STRIPE' if i % 2 == 0 else 'C_ffffff'
        P.append(box((1 / n + .002, .3, .02), m, (x, -.13, -.06), (.42, 0, 0)))
        P.append(shape([(-.5 / n, 0), (.5 / n, 0), ('q', .5 / n, -.07, 0, -.07), ('q', -.5 / n, -.07, -.5 / n, 0)], .015, m, loc=(x, -.27, -.12)))
    P.append(box((1.02, .025, .03), 'ACCENT', (0, -.005, .0)))
    for s in (-1, 1): P.append(rod((s * .49, 0, -.18), (s * .49, -.27, -.11), .008, 'C_3c4a52', n=5))
    asset('bk_awning', P, ground=False)

def planter():
    P = [box((.22, .07, .06), 'C_a0714a', (0, -.035, .03), bevel=.008), box((.2, .06, .01), 'C_6b4a2e', (0, -.035, .06))]
    for i in range(5):
        x = -.08 + i * .04
        P.append(sph(.025, 'C_6fcf5a', (x, -.035, .075), seg=8, ring=6))
        P.append(sph(.014, ['C_ff8fab', 'C_ffd23f', 'C_ffffff', 'C_ff6f59', 'C_c7a6ff'][i], (x + .005, -.05, .095), seg=8, ring=6))
    asset('bk_planter', P, ground=False)

def roof_props():
    asset('bk_ac', [box((.2, .16, .12), 'C_e6e9ec', (0, 0, .06), bevel=.01), cyl(.055, .01, 'C_5b6770', (0, -.081, .065), (PI / 2, 0, 0), n=16),
                    box((.012, .005, .1), 'C_8d979e', (0, -.085, .065)), box((.1, .005, .012), 'C_8d979e', (0, -.085, .065))], ground=True)
    T = [cyl(.1, .16, 'C_9fb4c2', (0, 0, .2), n=16, bevel=.01), cyl(.11, .06, 'C_7c94a5', (0, 0, .31), n=16, r2=.02)]
    for sx in (-1, 1):
        for sy in (-1, 1): T.append(rod((sx * .07, sy * .07, 0), (sx * .06, sy * .06, .13), .01, 'C_5b6770', n=5))
    for z in (.15, .25): T.append(tor(.102, .006, 'C_5b6770', (0, 0, z), n=20, m=4))
    asset('bk_tank', T)
    S = [box((.34, .22, .015), 'C_2b4a7a', (0, 0, .12), (.5, 0, 0), bevel=.004)]
    for i in range(3): S.append(box((.005, .225, .018), 'C_c9ced3', (-.11 + i * .11, 0, .121), (.5, 0, 0)))
    for x in (-.14, .14): S.append(rod((x, .06, 0), (x, .06, .17), .01, 'C_8d979e', n=5)); S.append(rod((x, -.06, 0), (x, -.06, .08), .01, 'C_8d979e', n=5))
    asset('bk_solar', S)
    D = [cyl(.05, .04, 'C_8d979e', (0, 0, .02), n=12), rod((0, 0, .03), (0, -.02, .16), .012, 'C_8d979e', n=6),
         lathe([(0, 0), (.09, .025), (.12, .06), (.115, .065), (.085, .03), (0, .008)], 'C_eef2f4', n=20, loc=(0, -.03, .16), rot=(.7, 0, 0), sharp=60),
         rod((0, -.05, .18), (0, -.12, .26), .005, 'C_5b6770', n=4)]
    asset('bk_dish', D)

def dome():                                             # 天文台圓頂：半徑 1，有肋條、觀測縫、望遠鏡
    prof = [(1, 0)] + [(math.cos(a), math.sin(a)) for a in [i / 14 * PI / 2 for i in range(1, 14)]] + [(0, 1)]
    P = [lathe(prof, 'C_eef2f4', n=36)]
    for i in range(10):
        a0 = i / 10 * 2 * PI
        if abs(math.sin(a0)) < .2 and math.cos(a0) < 0: continue
        pts = [(math.cos(a0) * math.cos(b) * 1.015, math.sin(a0) * math.cos(b) * 1.015, math.sin(b) * 1.015) for b in [k / 8 * PI / 2 * .96 for k in range(9)]]
        for p, q in zip(pts, pts[1:]): P.append(rod(p, q, .03, 'ACCENT', n=5))
    for s in (-1, 1):                                   # 觀測縫兩側的軌道
        pts = [(math.cos(b) * 1.02, s * .17, math.sin(b) * 1.02) for b in [k / 10 * PI / 2 for k in range(11)]]
        for p, q in zip(pts, pts[1:]): P.append(rod(p, q, .04, 'ACCENT', n=6))
    slit = [box((.06, .3, .09), 'C_2b2f45', (math.cos(b) * .99, 0, math.sin(b) * .99), (0, -b, 0)) for b in [k / 10 * PI / 2 for k in range(1, 11)]]
    P += slit
    P.append(cyl(1.04, .12, 'TRIM', (0, 0, .03), n=36))
    P.append(cyl(.12, .9, 'C_d9dde3', (.55, 0, .75), (0, .75, 0), n=14))                          # 望遠鏡
    P.append(cyl(.135, .1, 'C_5b6770', (.85, 0, 1.03), (0, .75, 0), n=14))
    asset('bk_dome', P, ground=False)

def columns():
    flute = 24
    me_prof = []
    asset('bk_col_shaft', [lathe([(.045, 0), (.045, 1), (0, 1)], 'C_ffffff', n=16)], ground=False)
    asset('bk_col_base', [box((.13, .13, .035), 'C_f2efe8', (0, 0, .018), bevel=.006), cyl(.06, .03, 'C_ffffff', (0, 0, .05), n=12)], ground=False)
    asset('bk_col_cap', [cyl(.06, .03, 'C_ffffff', (0, 0, -.045), n=12, r2=.048), box((.15, .15, .035), 'C_f2efe8', (0, 0, -.015), bevel=.006)], ground=False)

def lighthouse_top():                                   # 燈塔頂：原點在塔身頂端
    P = [cyl(.3, .05, 'C_f3ead9', (0, 0, .025), n=24, bevel=.01)]
    for i in range(16):
        a = i / 16 * 2 * PI; P.append(rod((math.cos(a) * .28, math.sin(a) * .28, .05), (math.cos(a) * .28, math.sin(a) * .28, .17), .007, 'C_3c4a52', n=4))
    P.append(tor(.28, .01, 'C_3c4a52', (0, 0, .17), n=32, m=5))
    P.append(cyl(.17, .04, 'C_3c4a52', (0, 0, .07), n=16))
    for i in range(8):
        a = i / 8 * 2 * PI; P.append(box((.02, .02, .24), 'C_3c4a52', (math.cos(a) * .15, math.sin(a) * .15, .21)))
    P.append(cyl(.19, .05, 'C_e05a47', (0, 0, .345), n=16))
    P.append(cyl(.2, .2, 'C_e05a47', (0, 0, .47), n=16, r2=.03))
    P.append(sph(.04, 'C_3c4a52', (0, 0, .58), seg=10, ring=8))
    P.append(rod((0, 0, .58), (0, 0, .72), .006, 'C_3c4a52', n=4))
    P.append(shape([(0, 0), (.1, .02), (0, .04)], .005, 'C_3c4a52', loc=(.0, 0, .66)))
    root = asset('bk_lighthouse_top', P, ground=False)
    g = cyl(.145, .24, 'LAMP', (0, 0, .21), n=16, name='lantern_noink'); parent(g, root)

def tent_valance():                                     # 馬戲帳篷垂簾：半徑 1 的一圈波浪布＋金球
    P = []
    n = 16
    for i in range(n):
        a = (i + .5) / n * 2 * PI
        m = 'STRIPE' if i % 2 == 0 else 'C_ffffff'
        fl = shape([(-.2, 0), (.2, 0), ('q', .2, -.22, 0, -.22), ('q', -.2, -.22, -.2, 0)], .02, m, res=2)
        fl.matrix_world = Matrix.Translation((math.cos(a), math.sin(a), 0)) @ Matrix.Rotation(a + PI / 2, 4, 'Z') @ Matrix.Rotation(-.25, 4, 'X')
        apply_all(fl); P.append(fl)
    P.append(tor(1.0, .035, 'C_ffd23f', (0, 0, 0), n=48, m=6))
    asset('bk_valance', P, ground=False)

def cupola():                                           # 學校鐘樓：放在平屋頂上
    P = [box((.26, .26, .05), 'TRIM', (0, 0, .025), bevel=.008)]
    for sx in (-1, 1):
        for sy in (-1, 1): P.append(box((.045, .045, .2), 'WALL', (sx * .1, sy * .1, .15), bevel=.006))
    P.append(box((.26, .26, .04), 'TRIM', (0, 0, .27), bevel=.008))
    P.append(cyl(.2, .2, 'ROOF', (0, 0, .39), (0, 0, PI / 4), n=4, r2=.0, smooth=False))
    P.append(sph(.025, 'C_ffd23f', (0, 0, .5), seg=10, ring=8))
    P.append(lathe([(0, .1), (.055, .1), (.06, .12), (.05, .17), (.03, .2), (0, .21)], 'C_f2c14e', n=16, loc=(0, 0, .02)))   # 鐘
    for r in range(4):
        rot = r * PI / 2
        f = cyl(.07, .01, 'C_ffffff', (0, -.135, .15), (PI / 2, 0, 0), n=20); f.matrix_world = Matrix.Rotation(rot, 4, 'Z') @ f.matrix_world; apply_all(f); P.append(f)
        for h in (box((.008, .006, .05), 'C_333344', (0, -.142, .175)), box((.035, .006, .008), 'C_333344', (.0175, -.142, .15))):
            h.matrix_world = Matrix.Rotation(rot, 4, 'Z') @ h.matrix_world; apply_all(h); P.append(h)
    asset('bk_cupola', P, ground=False)

# ================================================================ 海岸岩石
def rock(name, size, seed, tall=1.0, moss=True):
    random.seed(seed)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=size); o = bpy.context.active_object
    for v in o.data.vertices:
        d = v.co.normalized(); k = 1 + random.uniform(-.18, .18) + .1 * math.sin(d.x * 5 + seed) * math.cos(d.y * 4)
        v.co = Vector((v.co.x * k, v.co.y * k * random.uniform(.85, 1.0), (v.co.z * k * tall)))
        if v.co.z < -size * .25: v.co.z = -size * .25 + (v.co.z + size * .25) * .3
    dec = o.modifiers.new('d', 'DECIMATE'); dec.ratio = .5           # 減一半面數，保留稜角感
    bpy.ops.object.select_all(action='DESELECT'); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier='d')
    o.location = (0, 0, size * .2)
    _finish(o, 'GRAD_a39a8c_84c46a' if moss else 'C_a39a8c', o.location, (0, 0, 0), 0, 0, False, name)
    return o

def rocks():
    for i, (sz, tall) in enumerate(((.22, .7), (.3, .55), (.18, 1.1), (.4, .5), (.26, .85))):
        asset('rock_%d' % i, [rock('r', sz, 11 + i * 7, tall)], ground=False)
    # 海上石柱：高高的岩柱，頂上長草和小樹
    P = []
    random.seed(99)
    for k, (h, r) in enumerate(((.5, .55), (.45, .5), (.4, .44), (.35, .4))):
        bpy.ops.mesh.primitive_cylinder_add(vertices=9, radius=r, depth=h); o = bpy.context.active_object
        for v in o.data.vertices: v.co.x *= random.uniform(.85, 1.12); v.co.y *= random.uniform(.85, 1.12)
        o.location = (random.uniform(-.04, .04), random.uniform(-.04, .04), -.4 + k * .42 + h / 2)
        P.append(_finish(o, 'C_b3a58f' if k % 2 else 'C_a39580', o.location, (0, 0, random.uniform(0, 1)), .03, 2, False, None))
    P.append(sph(.46, 'C_84c46a', (0, 0, 1.25), scale=(1, 1, .35), seg=14, ring=8))
    for x, y, s in ((.05, .05, 1), (-.18, .1, .7), (.15, -.15, .6)):
        P.append(cyl(.03, .3 * s, 'C_8a5a34', (x, y, 1.35 + .15 * s), n=6))
        P.append(sph(.16 * s, 'C_5fb54a', (x, y, 1.5 + .3 * s), seg=10, ring=8))
    asset('rock_stack', P, ground=False)

# ================================================================ 建模
for f in (mark_idea, mark_strategy, mark_school, mark_calc, mark_fund, mark_brand, mark_ecom, mark_play, mark_ops,
          roof_gable, roof_hip, door, door_wide, chimney, awning, planter, roof_props, dome, columns, lighthouse_top, tent_valance, cupola, rocks):
    f()

# 清掉沒被 asset() 收進去的散件（理論上沒有）
roots = {r.name for r, _ in ASSETS.values()}
def tree_of(o): return [o] + [c for ch in o.children for c in tree_of(ch)]
keep = set()
for r, _ in ASSETS.values(): keep |= {x.name for x in tree_of(r)}
for o in list(bpy.data.objects):
    if o.name not in keep: bpy.data.objects.remove(o, do_unlink=True)

# ================================================================ 烘焙 AO → 頂點色
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
for o in meshes:
    o.data.color_attributes.new('AO', 'BYTE_COLOR', 'CORNER')
    o.data.color_attributes.active_color = o.data.color_attributes['AO']

if not FAST:
    SC.render.engine = 'CYCLES'; SC.cycles.samples = 48; SC.cycles.device = 'CPU'
    SC.render.bake.target = 'VERTEX_COLORS'; SC.render.bake.margin = 0
    w = bpy.data.worlds.new('w'); SC.world = w
    # 各模型分開擺，互不遮擋；需要的墊一塊地板（地標站在地上，底部會比較暗）
    names = sorted(ASSETS)
    for i, n in enumerate(names):
        r, ground = ASSETS[n]; r.location = Vector(r.location) + Vector(((i % 8) * 6, (i // 8) * 6, 0))
        if ground:
            bpy.ops.mesh.primitive_plane_add(size=3, location=(r.location.x, r.location.y, 0)); bpy.context.active_object.name = 'GROUND_' + n
    bpy.context.view_layer.update()
    w.light_settings.distance = .35
    bpy.ops.object.select_all(action='DESELECT')
    for o in meshes: o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.bake(type='AO')
    for o in list(bpy.data.objects):
        if o.name.startswith('GROUND_'): bpy.data.objects.remove(o, do_unlink=True)
    for i, n in enumerate(names):
        r, _ = ASSETS[n]; r.location = Vector(r.location) - Vector(((i % 8) * 6, (i // 8) * 6, 0))

# ================================================================ 顏色寫進頂點色、固定色材質合併成 VC
VC = M('VC')
def smoothstep(a, b, x): t = max(0, min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t)
for o in meshes:
    me = o.data
    ao = me.color_attributes['AO']
    col = me.color_attributes.new('Col', 'FLOAT_COLOR', 'CORNER')
    mats = [s.name for s in me.materials]
    nrm = None
    for p in me.polygons:
        mn = mats[p.material_index]
        for li in p.loop_indices:
            a = 1.0 if FAST else ao.data[li].color[0]
            a = .42 + .58 * (a ** .85)
            if mn.startswith('GLOW_') or mn.startswith('GLASS_') or mn == 'LAMP': a = 1.0
            if mn.startswith('C_'): c = lin(hexrgb(mn[2:]))
            elif mn.startswith('GRAD_'):
                _, ca, cb = mn.split('_'); t = smoothstep(.45, .8, p.normal.z)
                A, B = lin(hexrgb(ca)), lin(hexrgb(cb)); c = tuple(A[i] + (B[i] - A[i]) * t for i in range(3))
            else: c = (1, 1, 1)
            col.data[li].color = (c[0] * a, c[1] * a, c[2] * a, 1)
    # 合併材質槽
    new = []
    for m in mats:
        nm = 'VC' if (m.startswith('C_') or m.startswith('GRAD_')) else m
        if nm not in new: new.append(nm)
    remap = [new.index('VC' if (m.startswith('C_') or m.startswith('GRAD_')) else m) for m in mats]
    idx = [remap[p.material_index] for p in me.polygons]
    me.materials.clear()
    for nm in new: me.materials.append(M(nm))
    for p, i in zip(me.polygons, idx): p.material_index = i
    me.color_attributes.remove(me.color_attributes['AO'])
    me.color_attributes.active_color = me.color_attributes['Col']
for m in bpy.data.materials:
    if m.users == 0: bpy.data.materials.remove(m)

# ================================================================ 動畫軸心寫進 extras（three.js 用它包一層 Group 來轉，壓縮後節點矩陣變了也不怕）
bpy.context.view_layer.update()
for o in bpy.data.objects:
    t = o.matrix_world.translation                       # 模型座標系（根物件都在原點）
    o['pw'] = [round(t.x, 5), round(t.z, 5), round(-t.y, 5)]

# ================================================================ 匯出
for o in bpy.data.objects: o.select_set(True)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
bpy.ops.export_scene.gltf(filepath=OUT, export_format='GLB', export_yup=True, export_apply=True, export_vertex_color='NAME',
                          export_vertex_color_name='Col', export_all_vertex_colors=False, export_extras=True, export_animations=False,
                          export_materials='EXPORT', export_normals=True)
tris = sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in bpy.data.objects if o.type == 'MESH')
print('KIT_DONE', OUT, os.path.getsize(OUT), 'bytes', len(ASSETS), 'assets', tris, 'tris')
