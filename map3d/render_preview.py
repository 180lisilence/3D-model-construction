"""
render_preview.py — 把 meta.json 的几何渲染成图片，用于验证模型正确性。

两种视图
--------
top   : 正交俯视。屏幕坐标 = 原图像素坐标，因此渲染结果应几乎等于原图。
        这是最强验证 —— 俯视能还原截图，就说明位置映射和 UV 没错。
persp : 透视斜视。带朗伯光照，画家算法做隐藏面消除。

美术处理（让"灰盒"看起来像个模型而不是悬浮的布）
------------------------------------------------
* 地形四周生成垂直裙边，向下延伸到最低点以下，形成沙盘/地形块的剖面
* 建筑做四坡顶（hip roof），PUBG 沙漠房基本都是这种
* 超采样渲染再降采样，消除锯齿
* 天空用垂直渐变，地平线附近略亮

用法
----
    python render_preview.py top
    python render_preview.py persp
    python render_preview.py all
"""
import json
import math
import os
import sys
import time
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = HERE
SRC = os.path.join(HERE, "miramar_tex.png")

APRON_M = 30.0      # 裙边向下延伸深度（做厚，让地形像个"块"而不是"布"）
RIDGE_RATIO = 0.16  # 四坡顶脊高 = 建筑高 * 该比例


def norm(v):
    L = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (0.0, 0.0, 1.0) if L < 1e-9 else (v[0] / L, v[1] / L, v[2] / L)


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def load():
    with open(os.path.join(OUT, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    # 剪贴板原图可能已被清理，回退到本目录下的贴图副本
    src_path = SRC if os.path.exists(SRC) else os.path.join(OUT, "miramar_tex.png")
    src = Image.open(src_path).convert("RGB")
    return meta, src


def terrain_shade(h, i, j, GX, GY, cell_m, light=True):
    if not light:
        return 1.0
    dhdx = (h[j][min(GX - 1, i + 1)] - h[j][max(0, i - 1)]) / (2 * cell_m)
    dhdy = (h[min(GY - 1, j + 1)][i] - h[max(0, j - 1)][i]) / (2 * cell_m)
    n = norm((-dhdx, -dhdy, 1.0))
    L = norm((-0.40, -0.50, 0.77))
    return 0.52 + 0.72 * max(0.0, dot(n, L))


def building_solids(meta, z_exag=1.0, h0=None, GX0=None, GY0=None, step=None):
    """重建建筑：返回 (lo4, hi4, ridge_top)。四坡顶由 hi4 + 脊点构成。

    地基高度取四角地形最高点兜底：坡地房子原 ground_z 只取单点，上坡一侧
    地形会拱进墙体造成穿模；抬到角最高处以上，墙根始终落在地面之上。
    """
    px2m = meta["px_to_m"]
    INS, SINK = 0.35, 3.0
    out = []
    for b in meta["buildings"]:
        x0p, y0p, x1p, y1p = b["box_px"]
        x0, x1 = x0p * px2m, (x1p + 1) * px2m
        y0, y1 = y0p * px2m, (y1p + 1) * px2m
        gz = b["ground_z"]
        if h0 is not None:
            cs = [bilinear(h0, GX0, GY0, x0p / step, y0p / step),
                  bilinear(h0, GX0, GY0, x1p / step, y0p / step),
                  bilinear(h0, GX0, GY0, x1p / step, y1p / step),
                  bilinear(h0, GX0, GY0, x0p / step, y1p / step)]
            gz = max(gz, max(cs))
        gz *= z_exag
        z0 = gz - SINK * z_exag
        z1 = gz + b["height_m"] * z_exag
        lo = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]
        hi = [(x0 + INS, y0 + INS, z1), (x1 - INS, y0 + INS, z1),
              (x1 - INS, y1 - INS, z1), (x0 + INS, y1 - INS, z1)]
        ridge = (((hi[0][0] + hi[2][0]) * 0.5),
                 ((hi[0][1] + hi[2][1]) * 0.5),
                 z1 + b["height_m"] * RIDGE_RATIO * z_exag)
        out.append((lo, hi, ridge))
    return out


# --------------------------------------------------------------------------
def render_top(meta, src, path):
    """正交俯视，关光照，用于和原图逐像素比对。"""
    h = meta["heightfield"]
    GX, GY = meta["grid"]
    step = meta["step_px"]
    W, H = meta["image_wh"]
    sp = src.load()

    im = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(im)
    n = 0
    for j in range(GY - 1):
        for i in range(GX - 1):
            x0, y0 = i * step, j * step
            x1, y1 = x0 + step, y0 + step
            if x1 > W - 1 or y1 > H - 1:
                continue
            r, g, b = sp[min(W - 1, x0), min(H - 1, y0)]
            col = (r, g, b)
            d.polygon([(x0, y0), (x1, y1), (x0, y1)], fill=col)
            d.polygon([(x0, y0), (x1, y0), (x1, y1)], fill=col)
            n += 2

    px2m = meta["px_to_m"]
    for bi in meta["buildings"]:
        x0, y0, x1, y1 = bi["box_px"]
        d.rectangle([x0, y0, x1, y1], fill=(198, 190, 165))
        d.rectangle([x0 + 1, y0 + 1, x1 - 1, y1 - 1], outline=(85, 78, 62))

    im.save(path)
    print(f"  俯视: 三角 {n} -> {path}")


def bilinear(h, GX, GY, fi, fj):
    """在高度场上做双线性采样（fi/fj 为浮点格坐标）。"""
    i0 = max(0, min(GX - 1, int(fi)))
    j0 = max(0, min(GY - 1, int(fj)))
    i1 = min(GX - 1, i0 + 1)
    j1 = min(GY - 1, j0 + 1)
    ti = fi - i0
    tj = fj - j0
    return (h[j0][i0] * (1 - ti) * (1 - tj) + h[j0][i1] * ti * (1 - tj)
            + h[j1][i0] * (1 - ti) * tj + h[j1][i1] * ti * tj)


def sample_tex(sp, W, H, fx, fy):
    """对贴图做双线性插值采样，返回 (r,g,b)；fx/fy 为浮点像素坐标。"""
    x = max(0.0, min(W - 1.001, fx))
    y = max(0.0, min(H - 1.001, fy))
    x0, y0 = int(x), int(y)
    x1, y1 = min(W - 1, x0 + 1), min(H - 1, y0 + 1)
    tx, ty = x - x0, y - y0
    c00, c10 = sp[x0, y0], sp[x1, y0]
    c01, c11 = sp[x0, y1], sp[x1, y1]

    def ch(a, b, c, d):
        return int((a * (1 - tx) * (1 - ty) + b * tx * (1 - ty)
                    + c * (1 - tx) * ty + d * tx * ty) + 0.5)
    return (ch(c00[0], c10[0], c01[0], c11[0]),
            ch(c00[1], c10[1], c01[1], c11[1]),
            ch(c00[2], c10[2], c01[2], c11[2]))


def render_persp(meta, src, path, az_deg=-76.0, el_deg=26.0, fov_deg=33.0,
                 tw=1400, th=820, ss=2, sub=3, z_exag=1.0, focus=None):
    t0 = time.time()
    h0 = meta["heightfield"]
    GX0, GY0 = meta["grid"]
    step = meta["step_px"]
    W, H = meta["image_wh"]
    px2m = meta["px_to_m"]

    # 减面保留的原始行列索引；无映射时按等距网格处理（与旧行为一致）
    grow = meta.get("grid_rows") or list(range(GY0))
    gcol = meta.get("grid_cols") or list(range(GX0))

    # 渲染用加密网格：几何形状由双线性插值保持，但颜色采样点更密，
    # 能显著削弱「每格一个色块」的马赛克。
    GX = (GX0 - 1) * sub + 1
    GY = (GY0 - 1) * sub + 1
    cell_px = step / float(sub)
    cell_m = cell_px * px2m

    def orig_row(j):
        """加密行号 j -> 原始像素行索引（相邻保留行间线性插值）。"""
        if GY0 == 1:
            return grow[0]
        fi = j / float(sub)
        a = int(fi)
        if a >= GY0 - 1:
            return grow[-1]
        t = fi - a
        return grow[a] * (1 - t) + grow[a + 1] * t

    def orig_col(i):
        if GX0 == 1:
            return gcol[0]
        fi = i / float(sub)
        a = int(fi)
        if a >= GX0 - 1:
            return gcol[-1]
        t = fi - a
        return gcol[a] * (1 - t) + gcol[a + 1] * t

    h = [[bilinear(h0, GX0, GY0, i / float(sub), j / float(sub))
          for i in range(GX)] for j in range(GY)]

    # 屋底压平钳制：双线性插值会把周边山坡平滑拱进压平格点，低机位下表现为
    # 地形穿进墙体。按建筑 bbox（外扩安全边距）把屋底+环带整体锁到地基标高，
    # 做成硬平台，插值不再在屋底边缘回升。
    PAD_CELL = 2
    for b in meta["buildings"]:
        bx0, by0, bx1, by1 = b["box_px"]
        gi0 = max(0, min(GX - 1, int(bx0 / cell_px) - PAD_CELL))
        gi1 = max(0, min(GX - 1, int(bx1 / cell_px) + PAD_CELL))
        gj0 = max(0, min(GY - 1, int(by0 / cell_px) - PAD_CELL))
        gj1 = max(0, min(GY - 1, int(by1 / cell_px) + PAD_CELL))
        gz = b["ground_z"]
        for j in range(gj0, gj1 + 1):
            for i in range(gi0, gi1 + 1):
                h[j][i] = gz

    # 竖向拉伸：把高差放大，让起伏和建筑在斜视角下更有沙盘立体感
    if abs(z_exag - 1.0) > 1e-6:
        h = [[v * z_exag for v in row] for row in h]
    sp = src.load()

    ex, ey = W * px2m, H * px2m
    zmin = min(h[j][i] for j in range(GY) for i in range(GX))
    zmax = max(h[j][i] for j in range(GY) for i in range(GX))
    if focus is not None:
        target = (focus[0], focus[1], focus[2])
    else:
        target = (ex * 0.5, ey * 0.56, (zmin + zmax) * 0.5)

    az, el = math.radians(az_deg), math.radians(el_deg)
    R = (max(ex, ey) * 1.38) if focus is None else focus[3]
    C = (target[0] + R * math.cos(el) * math.cos(az),
         target[1] + R * math.cos(el) * math.sin(az),
         target[2] + R * math.sin(el))

    zaxis = norm((C[0] - target[0], C[1] - target[1], C[2] - target[2]))
    xaxis = norm(cross((0.0, 0.0, 1.0), zaxis))
    yaxis = cross(zaxis, xaxis)

    SW, SH = tw * ss, th * ss
    f = (SH * 0.5) / math.tan(math.radians(fov_deg) * 0.5)

    def project(p):
        dx, dy, dz = p[0] - C[0], p[1] - C[1], p[2] - C[2]
        cx = dx * xaxis[0] + dy * xaxis[1] + dz * xaxis[2]
        cy = dx * yaxis[0] + dy * yaxis[1] + dz * yaxis[2]
        cz = dx * zaxis[0] + dy * zaxis[1] + dz * zaxis[2]
        if cz > -1e-3:
            return None
        inv = f / (-cz)
        return (SW * 0.5 + cx * inv, SH * 0.5 - cy * inv, -cz)

    faces = []

    def push(tri, col, cull=True, _kind="terrain"):
        if cull:
            nrm = cross((tri[1][0] - tri[0][0], tri[1][1] - tri[0][1], tri[1][2] - tri[0][2]),
                        (tri[2][0] - tri[0][0], tri[2][1] - tri[0][1], tri[2][2] - tri[0][2]))
            if dot(nrm, (C[0] - tri[0][0], C[1] - tri[0][1], C[2] - tri[0][2])) <= 0:
                return
        pa, pb, pc = project(tri[0]), project(tri[1]), project(tri[2])
        if pa is None or pb is None or pc is None:
            return
        if max(pa[0], pb[0], pc[0]) < 0 or min(pa[0], pb[0], pc[0]) > SW:
            return
        if max(pa[1], pb[1], pc[1]) < 0 or min(pa[1], pb[1], pc[1]) > SH:
            return
        faces.append(((pa[2] + pb[2] + pc[2]) / 3.0,
                      [(pa[0], pa[1]), (pb[0], pb[1]), (pc[0], pc[1])], col))

    # ---- 地形 ----
    for j in range(GY - 1):
        for i in range(GX - 1):
            x0, y0 = orig_col(i) * step * px2m, orig_row(j) * step * px2m
            x1, y1 = orig_col(i + 1) * step * px2m, orig_row(j + 1) * step * px2m
            p00 = (x0, y0, h[j][i])
            p11 = (x1, y1, h[j + 1][i + 1])
            p01 = (x0, y1, h[j + 1][i])
            p10 = (x1, y0, h[j][i + 1])
            # 贴图浮点像素坐标（原始像素空间），双线性插值取色
            tx = orig_col(i) * step
            ty = orig_row(j) * step
            r, g, b = sample_tex(sp, W, H, tx, ty)
            s = min(1.35, terrain_shade(h, i, j, GX, GY, cell_m))
            col = (min(255, int(r * s)), min(255, int(g * s)), min(255, int(b * s)))
            push((p00, p11, p01), col, _kind="terrain")
            push((p00, p10, p11), col, _kind="terrain")

    # ---- 地形裙边（四条边，做成剖面感）----
    # 裙边不做背面剔除：绕序方向随视角变化，剔除会漏掉整条边
    # 颜色统一成土色 —— 若按格取地形色，剖面会出现密集竖条纹
    # 底边逐顶点下延固定深度，跟随地形起伏；不再统一拉到全局最低，
    # 避免后缘高差大时裙边被拉成脱离地形的悬空长条。
    APRON_M = 12.0
    APRON_COL = (52, 45, 36)

    def apron_drop(z):
        return z - APRON_M

    for i in range(GX - 1):
        x0, x1 = orig_col(i) * step * px2m, orig_col(i + 1) * step * px2m
        zf0, zf1 = h[0][i], h[0][i + 1]
        bf0, bf1 = apron_drop(zf0), apron_drop(zf1)
        push(((x0, 0.0, zf0), (x1, 0.0, zf1), (x1, 0.0, bf1)), APRON_COL, False, "apron")
        push(((x0, 0.0, zf0), (x1, 0.0, bf1), (x0, 0.0, bf0)), APRON_COL, False, "apron")

        yb = ey
        zb0, zb1 = h[GY - 1][i], h[GY - 1][i + 1]
        bb0, bb1 = apron_drop(zb0), apron_drop(zb1)
        push(((x1, yb, zb1), (x0, yb, zb0), (x0, yb, bb0)), APRON_COL, False, "apron")
        push(((x1, yb, zb1), (x0, yb, bb0), (x1, yb, bb1)), APRON_COL, False, "apron")
    for j in range(GY - 1):
        y0, y1 = orig_row(j) * step * px2m, orig_row(j + 1) * step * px2m
        zl0, zl1 = h[j][0], h[j + 1][0]
        bl0, bl1 = apron_drop(zl0), apron_drop(zl1)
        push(((0.0, y1, zl1), (0.0, y0, zl0), (0.0, y0, bl0)), APRON_COL, False, "apron")
        push(((0.0, y1, zl1), (0.0, y0, bl0), (0.0, y1, bl1)), APRON_COL, False, "apron")

        zr0, zr1 = h[j][GX - 1], h[j + 1][GX - 1]
        br0, br1 = apron_drop(zr0), apron_drop(zr1)
        push(((ex, y0, zr0), (ex, y1, zr1), (ex, y1, br1)), APRON_COL, False, "apron")
        push(((ex, y0, zr0), (ex, y1, br1), (ex, y0, br0)), APRON_COL, False, "apron")

    # ---- 建筑投影（沿光方向落到地形上，让房子"坐"实）----
    LOFF = (0.26, 0.33)   # 偏移量 = 建筑高 * 该系数，近似光方向 (0.40,0.50,-0.77)
    SHADOW = (58, 52, 41)
    for lo, hi, ridge in building_solids(meta, z_exag, h0, GX0, GY0, step):
        x0b, y0b = lo[0][0], lo[0][1]
        x1b, y1b = lo[2][0], lo[2][1]
        hgt = hi[0][2] - lo[0][2]
        ox, oy = hgt * LOFF[0], hgt * LOFF[1]
        N = 3
        pts = []
        for vv in range(N + 1):
            row = []
            for uu in range(N + 1):
                wx = x0b + (x1b - x0b) * (uu / N) + ox
                wy = y0b + (y1b - y0b) * (vv / N) + oy
                # 高度按原始像素坐标对 h0 双线性采样，与可见地形一致，避免投影悬空
                fi = wx / px2m / step
                fj = wy / px2m / step
                wz = bilinear(h0, GX0, GY0, fi, fj) * z_exag + 0.35 * z_exag
                row.append((wx, wy, wz))
            pts.append(row)
        for vv in range(N):
            for uu in range(N):
                a, b_ = pts[vv][uu], pts[vv][uu + 1]
                c, d_ = pts[vv + 1][uu + 1], pts[vv + 1][uu]
                push((a, b_, c), SHADOW, _kind="shadow")
                push((a, c, d_), SHADOW, _kind="shadow")

    # ---- 建筑 ----
    LO = norm((-0.40, -0.50, 0.77))
    WALL = (150, 141, 120)
    ROOF = (178, 170, 145)
    for lo, hi, ridge in building_solids(meta, z_exag, h0, GX0, GY0, step):
        # 四面墙
        for k in range(4):
            a, b_ = lo[k], lo[(k + 1) % 4]
            c, d_ = hi[(k + 1) % 4], hi[k]
            nrm = cross((b_[0] - a[0], b_[1] - a[1], b_[2] - a[2]),
                        (d_[0] - a[0], d_[1] - a[1], d_[2] - a[2]))
            if dot(nrm, (C[0] - a[0], C[1] - a[1], C[2] - a[2])) <= 0:
                continue
            s = min(1.2, 0.50 + 0.58 * max(0.0, dot(norm(nrm), LO)))
            col = (min(255, int(WALL[0] * s)), min(255, int(WALL[1] * s)), min(255, int(WALL[2] * s)))
            push((a, b_, d_), col, _kind="bld")
            push((b_, c, d_), col, _kind="bld")
        # 四坡顶
        for k in range(4):
            a, b_ = hi[k], hi[(k + 1) % 4]
            tri = (a, b_, ridge)
            nrm = cross((b_[0] - a[0], b_[1] - a[1], b_[2] - a[2]),
                        (ridge[0] - a[0], ridge[1] - a[1], ridge[2] - a[2]))
            if dot(nrm, (C[0] - a[0], C[1] - a[1], C[2] - a[2])) <= 0:
                continue
            s = min(1.25, 0.55 + 0.60 * max(0.0, dot(norm(nrm), LO)))
            col = (min(255, int(ROOF[0] * s)), min(255, int(ROOF[1] * s)), min(255, int(ROOF[2] * s)))
            push(tri, col)

    print(f"  透视: 可见面 {len(faces)}  收集耗时 {time.time()-t0:.1f}s")

    faces.sort(key=lambda t: -t[0])

    # 天空渐变
    im = Image.new("RGB", (SW, SH), (0, 0, 0))
    d = ImageDraw.Draw(im)
    # 天空渐变：三段插值，接缝处连续，避免出现横向硬边
    horizon = int(SH * 0.55)
    TOPC = (14, 18, 32)
    MIDC = (40, 46, 66)
    BOTC = (22, 21, 24)
    for y in range(SH):
        if y < horizon:
            t = y / float(max(1, horizon))
            col = (int(TOPC[0] + (MIDC[0] - TOPC[0]) * t),
                   int(TOPC[1] + (MIDC[1] - TOPC[1]) * t),
                   int(TOPC[2] + (MIDC[2] - TOPC[2]) * t))
        else:
            t = (y - horizon) / float(max(1, SH - horizon))
            col = (int(MIDC[0] + (BOTC[0] - MIDC[0]) * t),
                   int(MIDC[1] + (BOTC[1] - MIDC[1]) * t),
                   int(MIDC[2] + (BOTC[2] - MIDC[2]) * t))
        d.line([(0, y), (SW, y)], fill=col)

    for dep, pts, col in faces:
        d.polygon(pts, fill=col)

    im = im.resize((tw, th), Image.LANCZOS)
    im = im.filter(ImageFilter.UnsharpMask(radius=1.6, percent=60, threshold=2))
    im = ImageEnhance.Brightness(im).enhance(1.12)
    im.save(path)
    print(f"  已保存 {path}   总耗时 {time.time()-t0:.1f}s")
    print(f"  相机 C=({C[0]:.0f},{C[1]:.0f},{C[2]:.0f})  az={az_deg} el={el_deg} fov={fov_deg} ss={ss}")


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    meta, src = load()
    print(f"场景 {meta['extent_m']} m   网格 {meta['grid']}   建筑 {len(meta['buildings'])}")
    if what in ("top", "all"):
        render_top(meta, src, f"{OUT}\\preview_top.png")
    if what in ("persp", "all"):
        print("[透视]")
        render_persp(meta, src, f"{OUT}\\preview_persp.png")
    if what in ("iso", "all"):
        print("[等轴测]")
        render_persp(meta, src, f"{OUT}\\preview_iso.png",
                     az_deg=-118.0, el_deg=44.0, fov_deg=30.0)
    if what in ("3d", "all"):
        print("[强立体斜视]")
        render_persp(meta, src, f"{OUT}\\preview_3d.png",
                     az_deg=-58.0, el_deg=21.0, fov_deg=36.0,
                     z_exag=1.5, tw=1400, th=860)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[错误] {e}", file=sys.stderr)
        sys.exit(1)
