"""
build_map3d.py — 从 PUBG 地图俯视截图重建 3D 模型，输出标准 OBJ。

原理
----
输入是一张正交俯视图。要变成 3D，需要三样东西：
  1. 平面位置  -> 像素坐标直接线性映射到世界 XY（比例尺由网格标定）
  2. 高度      -> 用亮度作海拔代理（沙漠里亮=砂石高地，暗=沟谷/植被洼地）
  3. 建筑      -> 屋顶是"亮且暖"的规则块，检测出 bbox 后挤出成盒体

两个关键坑
----------
* 坑 1：屋顶本身很亮。若直接拿亮度算高度，每栋房子都会隆起成一座山，
  房子再叠在上面就变成"悬空楼阁"。必须先做 mask + 迭代扩散填补（inpaint），
  把屋顶和 UI 图形从灰度图里抹掉，再算高度。
* 坑 2：房屋地基必须是平的。算出高度场后要按建筑 bbox 逐个压平到
  该 bbox 外围一圈地面的中位高度，否则房子会半陷进坡里。

比例尺
------
网格间距实测精确为 108px（竖线 34/142/250/358/466/574，横线 108/216/324/432，
零误差）。PUBG 地图一格通常代表 100m，故 1px = 0.9259m。
这个绝对比例无法从单张截图严格证实，属书面假设，可由 --cell-m 覆盖。

用法
----
    python build_map3d.py                # 默认参数
    python build_map3d.py --cell-m 100   # 改比例尺
    python build_map3d.py --step 6       # 更粗的地形网格
    python build_map3d.py --decimate 2   # 地形隔行隔列抽稀（减面）
    python build_map3d.py --auto-roi      # 不使用写死的聚落 ROI，全图检测
"""
import argparse
import json
import math
import os
import shutil
import sys
from PIL import Image, ImageFilter

# --------------------------------------------------------------------------
# 默认参数（默认输入/输出都相对脚本所在目录，不再绑定旧机器绝对路径）
# --------------------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SRC = os.path.join(HERE, "miramar_tex.png")
DEFAULT_OUT = HERE
# 剪贴板目录会被系统清理，本地常留一份副本作回退
LOCAL_TEX = os.path.join(HERE, "miramar_tex.png")

# 网格：108px 一格，来自实测；--auto-grid 时由图像自动标定覆盖
CELL_PX = 108.0

# 建筑检测：亮度 + 暖色饱和度双判据
ROOF_MIN_LUM = 145      # 屋顶最暗也在这个之上（沙地约 70）
ROOF_SAT_LO = 18        # 纯白 UI 图标 sat≈0，靠下界排除
ROOF_SAT_HI = 80        # 地面为灰绿/灰棕，sat 也低；上界防过饱和

# 建筑只能在已知聚落范围内找 —— 否则沙漠里的亮砂地会被当成房子。
# 坐标来自肉眼核对裁剪图：中央 2x2 房群 / 右上聚落 / 底部村庄 / 左下角。
# 传 --auto-roi 时忽略本表，改为全图连通域检测。
BUILDING_ROIS = [
    ("center", 100, 275, 200, 355),
    ("right",  415,   0, 515,  65),
    ("bottom", 165, 435, 340, 481),
    ("corner",   0, 455,  58, 481),
]

MIN_BLD_AREA = 150      # 连通域最小像素数
MIN_BLD_SIDE = 8        # 最小边长
MAX_BLD_SIDE = 95       # 最大边长（超过就是连片砂地误检）
MIN_BLD_FILL = 12.0     # 普通连通域屋顶像素填充率下限（%）
CLUSTER_MIN_FILL = 30.0 # 超限连片整体填充率下限（%）；低于即道路/沙地散点连片，丢弃不拆

# 连片房群拆分：当一个连通域边长超过 SPLIT_SIDE 时，按内部暗色缝（院落/
# 道路/阴影）切成若干独立体块；切不开再按网格等分成多块。
SPLIT_SIDE = 60
SPLIT_GAP_LUM = 105     # 缝/院落相对屋顶更暗，低于此值视为分隔带
SPLIT_MIN_CELL = 9      # 拆分后子块最小边长（px）

# 地形材质分区：按灰度把地面分成 岩石(亮) / 沙地(中) / 植被(暗) 三类
# 阈值为灰度 0..255，可按换图后的亮度分布在 meta 里复核
ROCK_LUM = 150
VEG_LUM = 62

# 高度映射
H_LARGE = 0.55          # 大尺度海拔系数（灰度偏离均值 -> 米）
H_FINE = 0.34           # 细节起伏系数（小幅压低局部凸包，避免尖锥小包）
BLUR_LARGE = 10         # 低分辨率图上的大尺度模糊半径
BLUR_MID = 3.2          # 中尺度模糊半径：略加大，避免局部亮斑顶成小山峰

# 建筑
BLD_H_RATIO = 0.30      # 高度 = 宽度 * 该比例
BLD_H_MIN = 6.0
BLD_H_MAX = 15.0
BLD_BASE_SINK = 3.0     # 底部向下多延伸，防止坡地上露缝
ROOF_INSET = 0.35       # 屋顶收进，做出檐口
RIDGE_RATIO = 0.16      # 四坡顶脊高 = 建筑高 * 该比例（与 render_preview 保持一致）

# 灰盒细化：门窗开口（正面留一道暗门 + 两侧窗）、附属小屋、院墙
DOOR_W = 1.6            # 门宽（米）
DOOR_H = 2.4            # 门高（米）
WIN_W = 1.4             # 窗宽（米）
WIN_H = 1.2             # 窗高（米）
WIN_Z = 2.2             # 窗窗台标高（米）
ANNEX_RATIO = 0.32      # 附属小屋平面占主楼比例
ANNEX_H_RATIO = 0.55    # 附属小屋高度占主楼比例
WALL_GAP = 1.2          # 院墙与主楼的间距（米）
WALL_H = 1.6            # 院墙高（米）
WALL_T = 0.35           # 院墙厚（米）


# --------------------------------------------------------------------------
# 网格自动标定：列/行平均灰度相对邻域中位数出现明显偏离处即为网格线，
# 再从相邻线间距取中位数作为一格的像素数；检测不到时回退 CELL_PX。
# --------------------------------------------------------------------------
def _find_line_positions(means, dev_thresh=6.0, merge=3):
    n = len(means)
    cand = []
    for i in range(2, n - 2):
        nb = sorted(means[i - 2:i + 3])
        d = means[i] - nb[2]
        if abs(d) > dev_thresh:
            cand.append((i, d))
    groups = []
    for i, d in cand:
        if groups and i - groups[-1][-1][0] <= merge:
            groups[-1].append((i, d))
        else:
            groups.append([(i, d)])
    lines = [max(g, key=lambda t: abs(t[1]))[0] for g in groups]
    return lines


def auto_grid(gray, W, H):
    """返回 (cell_px, v_lines, h_lines)。间距取中位数，剔除离群值。"""
    colmean = []
    for x in range(W):
        s = sum(gray[y][x] for y in range(0, H, 3))
        colmean.append(s / ((H + 2) // 3))
    rowmean = []
    for y in range(H):
        s = sum(gray[y][x] for x in range(0, W, 3))
        rowmean.append(s / ((W + 2) // 3))

    vlines = _find_line_positions(colmean)
    hlines = _find_line_positions(rowmean)

    gaps = []
    for lines in (vlines, hlines):
        gaps += [lines[i + 1] - lines[i] for i in range(len(lines) - 1)]
    if len(gaps) >= 2:
        gaps.sort()
        cell = float(gaps[len(gaps) // 2])
        if cell < 20:      # 误检保护：网格格距不可能这么小
            cell = CELL_PX
    else:
        cell = CELL_PX
    return cell, vlines, hlines


# --------------------------------------------------------------------------
# 图像工具（纯 PIL，不依赖 numpy）
# --------------------------------------------------------------------------
def to_gray(px, W, H):
    """返回灰度二维列表（0..255 整数）。"""
    g = [[0] * W for _ in range(H)]
    for y in range(H):
        row = g[y]
        for x in range(W):
            r, gg, b = px[x, y]
            row[x] = (r * 299 + gg * 587 + b * 114) // 1000
    return g


def build_roof_mask(px, W, H):
    """亮 + 暖色 -> 屋顶候选。返回 (mask, stats)。"""
    mask = [[False] * W for _ in range(H)]
    hit = 0
    for y in range(H):
        mrow = mask[y]
        for x in range(W):
            r, g, b = px[x, y]
            mx = max(r, g, b)
            sat = mx - min(r, g, b)
            if mx > ROOF_MIN_LUM and ROOF_SAT_LO <= sat <= ROOF_SAT_HI:
                mrow[x] = True
                hit += 1
    return mask, hit


def dilate(mask, W, H, r=1):
    """方框膨胀。"""
    out = [[False] * W for _ in range(H)]
    for y in range(H):
        orow = out[y]
        for x in range(W):
            if not mask[y][x]:
                continue
            for dy in range(-r, r + 1):
                yy = y + dy
                if yy < 0 or yy >= H:
                    continue
                nrow = out[yy]
                for dx in range(-r, r + 1):
                    xx = x + dx
                    if 0 <= xx < W:
                        nrow[xx] = True
    return out


# --------------------------------------------------------------------------
# 建筑检测
# --------------------------------------------------------------------------
def components(mask, W, H, x0, y0, x1, y1, min_area):
    """在 ROI 内做 8 邻域连通域，返回 [(area, minx, miny, maxx, maxy)]。"""
    seen = [[False] * W for _ in range(H)]
    comps = []
    for sy in range(max(0, y0), min(H, y1)):
        for sx in range(max(0, x0), min(W, x1)):
            if not mask[sy][sx] or seen[sy][sx]:
                continue
            stack = [(sx, sy)]
            seen[sy][sx] = True
            minx = maxx = sx
            miny = maxy = sy
            cnt = 0
            while stack:
                x, y = stack.pop()
                cnt += 1
                if x < minx: minx = x
                if x > maxx: maxx = x
                if y < miny: miny = y
                if y > maxy: maxy = y
                for dy in (-1, 0, 1):
                    yy = y + dy
                    if yy < 0 or yy >= H:
                        continue
                    for dx in (-1, 0, 1):
                        xx = x + dx
                        if xx < 0 or xx >= W:
                            continue
                        if mask[yy][xx] and not seen[yy][xx]:
                            seen[yy][xx] = True
                            stack.append((xx, yy))
            if cnt >= min_area:
                comps.append((cnt, minx, miny, maxx, maxy))
    return comps


def _split_cluster(raw, W, H, x0, y0, x1, y1, gray):
    """把连片大 bbox 沿内部暗色缝拆成若干子块 bbox。

    做法：在 bbox 内按列/行统计暗色像素占比，占比高的整列/整行就是
    分隔带；沿这些带切成子网格，再逐格收集 mask 像素得到子块。
    返回 [(sx0, sy0, sx1, sy1), ...]。
    """
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    col_dark = []
    for x in range(x0, x1 + 1):
        dark = sum(1 for y in range(y0, y1 + 1) if gray[y][x] < SPLIT_GAP_LUM)
        col_dark.append(dark / bh)
    row_dark = []
    for y in range(y0, y1 + 1):
        dark = sum(1 for x in range(x0, x1 + 1) if gray[y][x] < SPLIT_GAP_LUM)
        row_dark.append(dark / bw)

    def cuts(profile, total):
        sep = [i for i, d in enumerate(profile) if d > 0.55]
        bands = []
        for i in sep:
            if bands and i - bands[-1][-1] <= 2:
                bands[-1].append(i)
            else:
                bands.append([i])
        lines = [b[len(b) // 2] for b in bands]
        # 还原到绝对坐标
        return [x0 + l if total is bh else y0 + l for l in lines]

    vcuts = cuts(col_dark, bh)
    hcuts = cuts(row_dark, bw)

    xs = [x0] + [c for c in vcuts if x0 < c < x1] + [x1]
    ys = [y0] + [c for c in hcuts if y0 < c < y1] + [y1]

    cells = []
    for ci in range(len(xs) - 1):
        for cj in range(len(ys) - 1):
            sx0, sx1 = xs[ci], xs[ci + 1]
            sy0, sy1 = ys[cj], ys[cj + 1]
            if sx1 - sx0 + 1 < SPLIT_MIN_CELL or sy1 - sy0 + 1 < SPLIT_MIN_CELL:
                continue
            # 该子格内是否真有屋顶像素
            hit = any(raw[y][x] for y in range(sy0, sy1 + 1)
                      for x in range(sx0, sx1 + 1))
            if hit:
                cells.append((sx0, sy0, sx1, sy1))
    return cells


def detect_buildings(px, gray, W, H, use_roi=True):
    """检测建筑体块。返回 [{'roi','area','box','w','h','px_w','px_h'}]。"""
    raw, hit = build_roof_mask(px, W, H)
    print(f"  屋顶候选像素 {hit}（{100.0*hit/(W*H):.1f}%）")
    mask = dilate(raw, W, H, 1)

    out = []
    if use_roi:
        rois = BUILDING_ROIS
    else:
        # 全图检测：一个覆盖整图的 ROI，靠面积/边长/饱和度判据过滤误检
        rois = [("full", 0, 0, W, H)]
    for name, x0, y0, x1, y1 in rois:
        comps = components(mask, W, H, x0, y0, x1, y1, MIN_BLD_AREA)
        comps.sort(key=lambda c: -c[0])
        kept = 0
        for area, ax0, ay0, ax1, ay1 in comps:
            w = ax1 - ax0 + 1
            h = ay1 - ay0 + 1
            # 用原始屋顶像素（未膨胀）算填充率，避免膨胀把散点糊大
            raw_cnt = sum(raw[y][x] for y in range(ay0, ay1 + 1)
                          for x in range(ax0, ax1 + 1))
            fill = 100.0 * raw_cnt / (w * h)
            # 填充率过低：道路/沙地被亮斑连成的散点连片，不是屋顶，直接丢弃
            if fill < MIN_BLD_FILL:
                continue
            # 连片房群：边长超限先尝试沿内部暗色缝拆分
            if w > MAX_BLD_SIDE or h > MAX_BLD_SIDE:
                # 超限连片整体填充率过低：是道路/沙地散点糊成一片，不是房群，丢弃
                if fill < CLUSTER_MIN_FILL:
                    continue
                subs = _split_cluster(raw, W, H, ax0, ay0, ax1, ay1, gray)
                if len(subs) >= 2:
                    for sx0, sy0, sx1, sy1 in subs:
                        sw, sh = sx1 - sx0 + 1, sy1 - sy0 + 1
                        if not (MIN_BLD_SIDE <= sw <= MAX_BLD_SIDE and
                                MIN_BLD_SIDE <= sh <= MAX_BLD_SIDE):
                            continue
                        sub_area = sum(raw[y][x] for y in range(sy0, sy1 + 1)
                                       for x in range(sx0, sx1 + 1))
                        sub_fill = 100.0 * sub_area / (sw * sh)
                        # 子块填充率过低：暗缝里的散点，不是独立屋顶
                        if sub_fill < MIN_BLD_FILL:
                            continue
                        # 细长窄条：道路/线条被切出来的假房块（真房长宽比 ≤ 2.5）
                        sub_ar = max(sw, sh) / min(sw, sh)
                        if sub_ar > 2.4 and min(sw, sh) <= 14:
                            continue
                        out.append({
                            "roi": name, "area": sub_area,
                            "box": [sx0, sy0, sx1, sy1],
                            "px_w": sw, "px_h": sh,
                            "fill": round(sub_fill, 1),
                        })
                        kept += 1
                    continue
                # 拆不开：等宽/等高再切一刀，避免整块连成一片大盒子
                if w > MAX_BLD_SIDE:
                    n = int(math.ceil(w / MAX_BLD_SIDE))
                    for k in range(n):
                        sx0 = ax0 + k * w // n
                        sx1 = ax0 + (k + 1) * w // n - 1
                        out.append({"roi": name, "area": area // n,
                                    "box": [sx0, ay0, sx1, ay1],
                                    "px_w": sx1 - sx0 + 1, "px_h": h,
                                    "fill": 0.0})
                        kept += 1
                    continue
                continue
            if not (MIN_BLD_SIDE <= w <= MAX_BLD_SIDE and MIN_BLD_SIDE <= h <= MAX_BLD_SIDE):
                continue
            out.append({
                "roi": name, "area": area,
                "box": [ax0, ay0, ax1, ay1],
                "px_w": w, "px_h": h,
                "fill": round(100.0 * area / (w * h), 1),
            })
            kept += 1
        print(f"  [{name}] 体块 {kept} 个")
    return out


# --------------------------------------------------------------------------
# 高度场
# --------------------------------------------------------------------------
def build_heightfield(gray, W, H, step, block_mask, decimate=1):
    """由灰度推高度场。block_mask 为 True 的点先做扩散填补。

    decimate>1 时在网格层隔行隔列抽稀（减面），返回的 GX/GY 为抽稀后尺寸。
    返回 (h, GX, GY)，h[j][i] 单位米。
    """
    GX0 = (W + step - 1) // step + 1
    GY0 = (H + step - 1) // step + 1

    # 降采样到网格
    gl = [[0.0] * GX0 for _ in range(GY0)]
    ml = [[False] * GX0 for _ in range(GY0)]
    for j in range(GY0):
        y = min(H - 1, j * step)
        for i in range(GX0):
            x = min(W - 1, i * step)
            gl[j][i] = float(gray[y][x])
            ml[j][i] = block_mask[y][x]

    nblock = sum(1 for j in range(GY0) for i in range(GX0) if ml[j][i])
    print(f"  待填补格子 {nblock} / {GX0*GY0}")

    # 迭代扩散：每轮把边缘一圈填掉，由外向内渗透
    for it in range(60):
        updates = []
        for j in range(GY0):
            for i in range(GX0):
                if not ml[j][i]:
                    continue
                s = 0.0
                n = 0
                for dj in (-1, 0, 1):
                    jj = j + dj
                    if jj < 0 or jj >= GY0:
                        continue
                    for di in (-1, 0, 1):
                        ii = i + di
                        if ii < 0 or ii >= GX0:
                            continue
                        if not ml[jj][ii]:
                            s += gl[jj][ii]
                            n += 1
                if n:
                    updates.append((j, i, s / n))
        if not updates:
            break
        for j, i, v in updates:
            gl[j][i] = v
            ml[j][i] = False

    # 可选减面：抽稀后的网格步长 = step * decimate，边界点保留
    if decimate > 1:
        GX = (GX0 + decimate - 1) // decimate
        GY = (GY0 + decimate - 1) // decimate
        g2 = [[gl[j * decimate][i * decimate] for i in range(GX)] for j in range(GY)]
        # 保证最后一行/列落到原网格边界
        g2[-1] = [gl[GY0 - 1][i * decimate] for i in range(GX)]
        for j in range(GY):
            g2[j][-1] = gl[j * decimate][GX0 - 1]
        gl, GX0, GY0 = g2, GX, GY
    else:
        GX, GY = GX0, GY0

    # 多尺度：大尺度当海拔，中尺度减大尺度当细节（沟壑在这里是负值）
    img = Image.new("L", (GX0, GY0))
    img.putdata([max(0, min(255, int(round(gl[j][i])))) for j in range(GY0) for i in range(GX0)])
    large = list(img.filter(ImageFilter.GaussianBlur(BLUR_LARGE)).tobytes())
    mid = list(img.filter(ImageFilter.GaussianBlur(BLUR_MID)).tobytes())
    mean_large = sum(large) / len(large)
    print(f"  大尺度灰度均值 {mean_large:.1f}")

    h = [[0.0] * GX0 for _ in range(GY0)]
    for j in range(GY0):
        for i in range(GX0):
            k = j * GX0 + i
            h[j][i] = (large[k] - mean_large) * H_LARGE + (mid[k] - large[k]) * H_FINE

    flat = [h[j][i] for j in range(GY0) for i in range(GX0)]
    print(f"  高度范围 {min(flat):.1f} .. {max(flat):.1f} m")
    return h, GX0, GY0


def slope_strength(h, GX, GY, j, i):
    """格点坡度强度：相邻四点高差的最大值（米），平坦处趋近 0。"""
    hh = h[j][i]
    best = 0.0
    for dj, di in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        jj, ii = j + dj, i + di
        if 0 <= jj < GY and 0 <= ii < GX:
            best = max(best, abs(h[jj][ii] - hh))
    return best


def adaptive_thin(h, GX, GY, keep=2, slope_tol=1.0, min_grid=6, row_keep=0.8):
    """自适应地形减面：平坦区域按 keep 步长抽稀，陡坡/边界保留。

    做法：逐轮（步长 keep, keep^2, ...）把候选行/列内部格点打标；仅当该行（列）内
    坡度 <= slope_tol 的格点占比达到 row_keep 才整行/整列剔除，保证下游仍是矩形网格。
    边界行/列始终保留。返回保留集合 kept[j][i]（True 为保留）。
    """
    kept = [[True] * GX for _ in range(GY)]
    stride = keep
    while True:
        if GX // stride < min_grid or GY // stride < min_grid:
            break
        cand_rows = [j for j in range(1, GY - 1) if (j // stride) % 2 == 1]
        cand_cols = [i for i in range(1, GX - 1) if (i // stride) % 2 == 0]
        for j in cand_rows:
            if any(not kept[j][i] for i in range(GX)):
                continue
            flat_ratio = sum(slope_strength(h, GX, GY, j, i) <= slope_tol
                             for i in range(1, GX - 1)) / (GX - 2)
            if flat_ratio >= row_keep:
                for i in range(GX):
                    kept[j][i] = False
        for i in cand_cols:
            if any(not kept[j][i] for j in range(GY)):
                continue
            flat_ratio = sum(slope_strength(h, GX, GY, j, i) <= slope_tol
                             for j in range(1, GY - 1)) / (GY - 2)
            if flat_ratio >= row_keep:
                for j in range(GY):
                    kept[j][i] = False
        stride *= keep
    return kept


def compact_grid(h, kept, GX, GY):
    """按保留集合压缩成矩形网格，返回 (h2, rows, cols)。

    行/列判定：该行（列）存在至少一个保留点即保留，保证下游仍是等长矩形网格；
    rows/cols 为原网格行列索引，供压平/导出取原高度、UV 与灰度。
    """
    rows = [j for j in range(GY) if any(kept[j][i] for i in range(GX))]
    cols = [i for i in range(GX) if any(kept[j][i] for j in rows)]
    h2 = [[h[j][i] for i in cols] for j in rows]
    return h2, rows, cols


def flatten_under_buildings(h, GX, GY, step, buildings, grid_cols=None, grid_rows=None):
    """把每栋建筑脚下压平到外围地面中位高度，返回压平后的 h。

    自适应减面后 h 已被压缩：grid_cols/grid_rows 给出压缩行列对应的原网格索引，
    据此把原像素 bbox 映射到压缩网格坐标。
    """
    def map_i(orig_i):
        if grid_cols is None:
            return orig_i
        # 找到 <= orig_i 的最后一个保留列
        lo = 0
        for k, c in enumerate(grid_cols):
            if c <= orig_i:
                lo = k
            else:
                break
        return lo

    def map_j(orig_j):
        if grid_rows is None:
            return orig_j
        lo = 0
        for k, r in enumerate(grid_rows):
            if r <= orig_j:
                lo = k
            else:
                break
        return lo

    for b in buildings:
        bx0, by0, bx1, by1 = b["box"]
        oi0, oi1 = map_i(bx0 // step), map_i(bx1 // step)
        oj0, oj1 = map_j(by0 // step), map_j(by1 // step)
        i0 = max(0, min(GX - 1, oi0))
        i1 = max(0, min(GX - 1, oi1))
        j0 = max(0, min(GY - 1, oj0))
        j1 = max(0, min(GY - 1, oj1))
        # 采集外围一圈（bbox 外扩 2 格、内部排除）的地面高度
        ring = []
        for j in range(max(0, j0 - 2), min(GY, j1 + 3)):
            for i in range(max(0, i0 - 2), min(GX, i1 + 3)):
                if i0 <= i <= i1 and j0 <= j <= j1:
                    continue
                ring.append(h[j][i])
        if not ring:
            continue
        ring.sort()
        base = ring[len(ring) // 2]
        b["ground_z"] = round(base, 2)
        # 屋底压平到地基
        for j in range(j0, j1 + 1):
            for i in range(i0, i1 + 1):
                h[j][i] = base
        # 环带平台：bbox 外扩 PAD 格内高于地基的坡脊削到地基，避免坡贴墙体
        PAD = 2
        for j in range(max(0, j0 - PAD), min(GY, j1 + PAD + 1)):
            for i in range(max(0, i0 - PAD), min(GX, i1 + PAD + 1)):
                if i0 <= i <= i1 and j0 <= j <= j1:
                    continue
                if h[j][i] > base:
                    h[j][i] = base
    return h


# --------------------------------------------------------------------------
# OBJ 导出
# --------------------------------------------------------------------------
def box_side_faces(v0, v1, v2, v3, v4, v5, v6, v7):
    """盒体 4 个侧面（8 个三角），绕序统一为从外部看逆时针。

    顶点：0..3 底面(-,-)(+,-)(+,+)(-,+)，4..7 顶面同序。
    底面不导出（被地形埋住，看不见）；顶面由四坡屋顶替代。
    """
    return [
        (v0, v1, v5), (v0, v5, v4),   # -Y
        (v1, v2, v6), (v1, v6, v5),   # +X
        (v2, v3, v7), (v2, v7, v6),   # +Y
        (v3, v0, v4), (v3, v4, v7),   # -X
    ]


def _append_wall_box(verts, uvs, faces, x0, y0, x1, y1, z0, z1):
    """追加一个实心盒体的 4 面（无顶无底），返回 8 个顶点索引。"""
    base = len(verts) + 1
    for (px_, py_) in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        verts.append((px_, py_, z0)); uvs.append((0.0, 0.0))
    for (px_, py_) in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        verts.append((px_, py_, z1)); uvs.append((0.0, 0.0))
    v0, v1, v2, v3 = base, base + 1, base + 2, base + 3
    v4, v5, v6, v7 = base + 4, base + 5, base + 6, base + 7
    for tri in box_side_faces(v0, v1, v2, v3, v4, v5, v6, v7):
        faces.append(tri)
    return base, v7


def _append_panel(verts, uvs, faces, cx, cy, w, z0, z1, ny=False, nx=False):
    """贴在墙面的一块矩形面片（门/窗），沿 ±Y 或 ±X 朝向。返回两三角。"""
    base = len(verts) + 1
    hw = w * 0.5
    if ny:
        pts = [(cx - hw, cy, z0), (cx + hw, cy, z0),
               (cx + hw, cy, z1), (cx - hw, cy, z1)]
        for p in pts: verts.append(p); uvs.append((0.0, 0.0))
        faces.append((base, base + 1, base + 2))
        faces.append((base, base + 2, base + 3))
    else:
        pts = [(cx, cy - hw, z0), (cx, cy + hw, z0),
               (cx, cy + hw, z1), (cx, cy - hw, z1)]
        for p in pts: verts.append(p); uvs.append((0.0, 0.0))
        faces.append((base, base + 1, base + 2))
        faces.append((base, base + 2, base + 3))


def export_obj(path, tex_name, h, GX, GY, step, buildings, W, H, px2m,
               gray=None, grid_cols=None, grid_rows=None):
    verts = []      # (x,y,z)
    uvs = []        # (u,v)
    # 地形按材质分区：earth 沙地 / rock 岩石 / veg 植被；建筑 wall / roof
    faces_earth = []
    faces_rock = []
    faces_veg = []
    faces_wall = []
    faces_roof = []
    faces_door = []     # 门窗：深木色，贴在墙面略外移避免 z-fighting
    faces_annex = []    # 附属小屋墙
    faces_wall2 = []    # 院墙

    def orig_i(i):
        return grid_cols[i] if grid_cols is not None else i

    def orig_j(j):
        return grid_rows[j] if grid_rows is not None else j

    # ---- 地形 ----
    # 顶点灰度（用于材质分区）；gray 缺省时统一按沙地处理
    vert_lum = []
    for j in range(GY):
        for i in range(GX):
            oi, oj = orig_i(i), orig_j(j)
            x = oi * step * px2m
            y = oj * step * px2m
            verts.append((x, y, h[j][i]))
            u = (oi * step) / float(W)
            v = 1.0 - (oj * step) / float(H)
            uvs.append((min(1.0, u), max(0.0, v)))
            gv = 128
            if gray is not None:
                gv = gray[min(H - 1, oj * step)][min(W - 1, oi * step)]
            vert_lum.append(gv)

    def vid(i, j):
        return j * GX + i + 1   # 1-based

    def terrain_material(a, b_, c):
        """按三个顶点灰度多数投票归到 rock / veg / earth。"""
        lums = [vert_lum[a - 1], vert_lum[b_ - 1], vert_lum[c - 1]]
        rock = sum(1 for g in lums if g >= ROCK_LUM)
        veg = sum(1 for g in lums if g <= VEG_LUM)
        if rock >= 2:
            return faces_rock
        if veg >= 2:
            return faces_veg
        return faces_earth

    for j in range(GY - 1):
        for i in range(GX - 1):
            # 两个三角形，法线朝 +Z：(i,j)->(i+1,j+1)->(i,j+1)
            t1 = (vid(i, j), vid(i + 1, j + 1), vid(i, j + 1))
            t2 = (vid(i, j), vid(i + 1, j), vid(i + 1, j + 1))
            terrain_material(*t1).append(t1)
            terrain_material(*t2).append(t2)

    # ---- 建筑 ----
    bld_info = []
    for idx, b in enumerate(buildings):
        bx0, by0, bx1, by1 = b["box"]
        x0 = bx0 * px2m
        x1 = (bx1 + 1) * px2m
        y0 = by0 * px2m
        y1 = (by1 + 1) * px2m
        bw = x1 - x0
        bh = y1 - y0

        hgt = max(BLD_H_MIN, min(BLD_H_MAX, bw * BLD_H_RATIO))
        gz = b.get("ground_z", 0.0)
        # 地基兜底抬到屋底周边一圈地形最高点：坡地房子原 ground_z 取环带中位，
        # 上坡一侧地形会拱进墙体；抬到周边最高处以上，墙根始终落在坡上缘之上。
        def _h_at(oi, oj):
            ii = max(0, min(GX - 1, oi // step))
            jj = max(0, min(GY - 1, oj // step))
            return h[jj][ii]
        ring_h = max(
            _h_at(bx0 - 2, by0 - 2), _h_at(bx1 + 2, by0 - 2),
            _h_at(bx1 + 2, by1 + 2), _h_at(bx0 - 2, by1 + 2),
            _h_at(bx0, by0), _h_at(bx1, by0), _h_at(bx1, by1), _h_at(bx0, by1))
        gz = max(gz, ring_h)
        b["ground_z"] = round(gz, 2)
        z0 = gz - BLD_BASE_SINK
        z1 = gz + hgt

        base = len(verts) + 1
        # 底面 4 角
        for (px_, py_) in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            verts.append((px_, py_, z0))
            uvs.append((0.0, 0.0))
        # 顶面 4 角（收进 ROOF_INSET）
        ix0, ix1 = x0 + ROOF_INSET, x1 - ROOF_INSET
        iy0, iy1 = y0 + ROOF_INSET, y1 - ROOF_INSET
        for (px_, py_) in ((ix0, iy0), (ix1, iy0), (ix1, iy1), (ix0, iy1)):
            verts.append((px_, py_, z1))
            uvs.append((0.0, 0.0))

        v0, v1_, v2, v3 = base, base + 1, base + 2, base + 3
        v4, v5, v6, v7 = base + 4, base + 5, base + 6, base + 7
        for tri in box_side_faces(v0, v1_, v2, v3, v4, v5, v6, v7):
            faces_wall.append(tri)

        # 四坡顶：顶面中心抬高一个脊点，4 个三角面。PUBG 沙漠房基本都是坡顶，
        # 平顶会让模型看起来像纸盒。
        verts.append(((ix0 + ix1) * 0.5, (iy0 + iy1) * 0.5, z1 + hgt * RIDGE_RATIO))
        uvs.append((0.0, 0.0))
        vr = len(verts)
        top4 = (v4, v5, v6, v7)
        for k in range(4):
            faces_roof.append((top4[k], top4[(k + 1) % 4], vr))

        # ---- 灰盒细化：门窗（贴在 -Y 正面）----
        if bw > 5.0 and bh > 5.0:
            door_x = (x0 + x1) * 0.5
            _append_panel(verts, uvs, faces_door, door_x, y0 - 0.06,
                          min(DOOR_W, bw * 0.18), z0 + 0.05, z0 + DOOR_H, ny=True)
            # 左右两扇窗
            for wx in (x0 + bw * 0.24, x1 - bw * 0.24):
                if wx - WIN_W * 0.5 > x0 and wx + WIN_W * 0.5 < x1:
                    _append_panel(verts, uvs, faces_door, wx, y0 - 0.06,
                                  WIN_W, WIN_Z, WIN_Z + WIN_H, ny=True)
            # 侧面两扇窗（-X / +X）
            for wy in (y0 + bh * 0.30, y1 - bh * 0.30):
                if wy - WIN_W * 0.5 > y0 and wy + WIN_W * 0.5 < y1:
                    _append_panel(verts, uvs, faces_door, x0 - 0.06, wy,
                                  WIN_W, WIN_Z, WIN_Z + WIN_H, nx=True)

        # ---- 附属小屋：贴主楼 +X 侧，平顶矮房 ----
        if bw > 9.0 and bh > 9.0:
            ax0 = x1 + WALL_GAP
            ax1 = ax0 + bw * ANNEX_RATIO
            ay0 = y0 + bh * 0.15
            ay1 = y1 - bh * 0.15
            ahgt = hgt * ANNEX_H_RATIO
            _append_wall_box(verts, uvs, faces_annex, ax0, ay0, ax1, ay1,
                             z0, gz + ahgt)
            # 附属小屋顶盖一块四边形（平顶）
            a_base = len(verts)
            for (px_, py_) in ((ax0, ay0), (ax1, ay0), (ax1, ay1), (ax0, ay1)):
                verts.append((px_, py_, gz + ahgt)); uvs.append((0.0, 0.0))
            faces_annex.append((a_base + 1, a_base + 2, a_base + 3))
            faces_annex.append((a_base + 1, a_base + 3, a_base + 4))

        # ---- 院墙：主楼 +X 与 -Y 两侧各一段矮墙，留门缺口 ----
        if bw > 10.0 and bh > 10.0:
            wx0 = x0 - WALL_GAP
            wx1 = x1 + WALL_GAP
            wy0 = y0 - WALL_GAP
            wy1 = y1 + WALL_GAP
            wz0, wz1 = gz - BLD_BASE_SINK * 0.5, gz + WALL_H
            # -Y 院墙（正面，中间留 2m 门缺口）
            gate = DOOR_W + 0.8
            gy0 = wy0
            _append_wall_box(verts, uvs, faces_wall2, wx0, gy0,
                             door_x - gate * 0.5, gy0 + WALL_T, wz0, wz1)
            _append_wall_box(verts, uvs, faces_wall2,
                             door_x + gate * 0.5, gy0, wx1, gy0 + WALL_T,
                             wz0, wz1)
            # +X 院墙
            _append_wall_box(verts, uvs, faces_wall2,
                             wx1 - WALL_T, wy0, wx1, wy1, wz0, wz1)

        bld_info.append({
            "id": idx, "roi": b["roi"],
            "box_px": [bx0, by0, bx1, by1],
            "size_m": [round(bw, 1), round(bh, 1)],
            "height_m": round(hgt, 1),
            "ground_z": round(gz, 2),
        })

    # ---- 写文件 ----
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# reconstructed from PUBG map screenshot\n")
        f.write(f"# grid: {CELL_PX:.0f}px per cell, 1px = {px2m:.4f} m\n")
        f.write(f"# extent: {W*px2m:.1f} x {H*px2m:.1f} m\n")
        f.write(f"# terrain verts: {GX*GY}, buildings: {len(buildings)}\n\n")
        f.write(f"mtllib {os.path.basename(path).replace('.obj', '.mtl')}\n\n")

        for (x, y, z) in verts:
            f.write(f"v {x:.3f} {y:.3f} {z:.3f}\n")
        for (u, v) in uvs:
            f.write(f"vt {u:.5f} {v:.5f}\n")

        def write_group(name, mat, faces, textured=False):
            if not faces:
                return
            f.write(f"\no {name}\nusemtl {mat}\n")
            f.write("s 1\n" if textured else "s off\n")
            for (a, b_, c) in faces:
                if textured:
                    f.write(f"f {a}/{a} {b_}/{b_} {c}/{c}\n")
                else:
                    f.write(f"f {a} {b_} {c}\n")

        write_group("terrain", "earth", faces_earth, textured=True)
        write_group("terrain_rock", "rock", faces_rock, textured=True)
        write_group("terrain_veg", "veg", faces_veg, textured=True)
        write_group("buildings_wall", "wall", faces_wall)
        write_group("buildings_roof", "roof", faces_roof)
        write_group("buildings_detail", "door", faces_door)
        write_group("buildings_annex", "wall", faces_annex)
        write_group("buildings_wallfence", "fence", faces_wall2)

    # ---- MTL ----
    mtl = path.replace(".obj", ".mtl")
    with open(mtl, "w", encoding="utf-8", newline="\n") as f:
        f.write("newmtl earth\n")
        f.write("Ka 1.000 1.000 1.000\n")
        f.write("Kd 1.000 1.000 1.000\n")
        f.write("Ks 0.000 0.000 0.000\n")
        f.write(f"map_Kd {tex_name}\n\n")
        f.write("newmtl rock\n")
        f.write("Ka 0.320 0.300 0.270\n")
        f.write("Kd 0.620 0.580 0.500\n")
        f.write("Ks 0.020 0.020 0.020\n")
        f.write(f"map_Kd {tex_name}\n\n")
        f.write("newmtl veg\n")
        f.write("Ka 0.180 0.220 0.150\n")
        f.write("Kd 0.340 0.420 0.260\n")
        f.write("Ks 0.000 0.000 0.000\n")
        f.write(f"map_Kd {tex_name}\n\n")
        f.write("newmtl wall\n")
        f.write("Ka 0.300 0.280 0.240\n")
        f.write("Kd 0.720 0.680 0.580\n")
        f.write("Ks 0.000 0.000 0.000\n\n")
        f.write("newmtl roof\n")
        f.write("Ka 0.350 0.330 0.290\n")
        f.write("Kd 0.840 0.810 0.700\n")
        f.write("Ks 0.050 0.050 0.050\n\n")
        f.write("newmtl door\n")
        f.write("Ka 0.120 0.100 0.080\n")
        f.write("Kd 0.280 0.220 0.160\n")
        f.write("Ks 0.000 0.000 0.000\n\n")
        f.write("newmtl fence\n")
        f.write("Ka 0.260 0.250 0.220\n")
        f.write("Kd 0.520 0.500 0.440\n")
        f.write("Ks 0.000 0.000 0.000\n")

    return {
        "verts": len(verts),
        "tris_earth": len(faces_earth),
        "tris_rock": len(faces_rock),
        "tris_veg": len(faces_veg),
        "tris_wall": len(faces_wall),
        "tris_roof": len(faces_roof),
        "tris_detail": len(faces_door),
        "tris_annex": len(faces_annex),
        "tris_fence": len(faces_wall2),
        "buildings": bld_info,
    }


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=DEFAULT_SRC)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--cell-px", type=float, default=CELL_PX,
                    help="一格的像素数；不传 --auto-grid 时使用")
    ap.add_argument("--cell-m", type=float, default=100.0)
    ap.add_argument("--step", type=int, default=4)
    ap.add_argument("--decimate", type=int, default=1,
                    help="地形网格抽稀倍率（1=不抽稀，2=面数约降到 1/4）")
    ap.add_argument("--adaptive", type=int, default=2,
                    help="自适应减面：平坦区按该步长抽稀、陡坡保留；0=关闭，2=默认")
    ap.add_argument("--slope-tol", type=float, default=1.0,
                    help="自适应减面坡度阈值（米），低于视为平坦可抽稀；基线坡度中位约 0.95m")
    ap.add_argument("--auto-grid", action="store_true",
                    help="自动从图像网格线标定像素格距，覆盖 --cell-px")
    ap.add_argument("--auto-roi", action="store_true",
                    help="不使用写死的聚落 ROI，全图检测建筑")
    args = ap.parse_args()

    if args.cell_px <= 0:
        ap.error("--cell-px 必须大于 0")
    if args.cell_m <= 0:
        ap.error("--cell-m 必须大于 0")
    if args.step < 1:
        ap.error("--step 必须 >= 1")
    if args.decimate < 1:
        ap.error("--decimate 必须 >= 1")

    os.makedirs(args.out, exist_ok=True)

    src_path = args.src
    if not os.path.exists(src_path) and os.path.exists(LOCAL_TEX):
        src_path = LOCAL_TEX
        print(f"[提示] 原截图路径不存在，改用本地副本 {LOCAL_TEX}")

    print("=" * 62)
    print("build_map3d  —  从地图截图重建 3D 模型")
    print("=" * 62)

    try:
        im = Image.open(src_path).convert("RGB")
    except FileNotFoundError:
        print(f"[错误] 贴图/截图不存在: {src_path}")
        sys.exit(1)
    except Exception as e:
        print(f"[错误] 图片加载失败: {e}")
        sys.exit(1)
    W, H = im.size
    px = im.load()

    print("\n[1] 灰度化")
    gray = to_gray(px, W, H)

    if args.auto_grid:
        cell_px, vlines, hlines = auto_grid(gray, W, H)
        if cell_px is None or cell_px <= 0:
            print(f"[警告] 自动标定失败，回退 --cell-px={args.cell_px}")
            cell_px = args.cell_px
            vlines, hlines = [], []
        print(f"\n[1b] 自动标定网格：格距 {cell_px:.1f}px"
              f"（竖线 {len(vlines)} 条 / 横线 {len(hlines)} 条）")
    else:
        cell_px = args.cell_px
        vlines, hlines = [], []
    px2m = args.cell_m / cell_px
    print(f"    输入 {W}x{H}   比例 {cell_px:.0f}px = {args.cell_m:.0f}m")
    print(f"    1px = {px2m:.4f} m   场景范围 {W*px2m:.0f} x {H*px2m:.0f} m")

    print("\n[3] 建筑检测")
    buildings = detect_buildings(px, gray, W, H, use_roi=not args.auto_roi)
    print(f"    合计 {len(buildings)} 个体块")

    # 用于地形填补的 mask = 建筑 bbox 本身（不外扩，避免把周围坡地整片填平）
    block = [[False] * W for _ in range(H)]
    for b in buildings:
        bx0, by0, bx1, by1 = b["box"]
        for y in range(max(0, by0), min(H, by1 + 1)):
            row = block[y]
            for x in range(max(0, bx0), min(W, bx1 + 1)):
                row[x] = True

    print("\n[4] 高度场（先剔除屋顶再算，避免房子隆起成山）")
    eff_step = args.step * max(1, args.decimate)
    h, GX, GY = build_heightfield(gray, W, H, args.step, block,
                                  decimate=max(1, args.decimate))
    print(f"    网格 {GX} x {GY} = {GX*GY} 顶点 （有效步长 {eff_step}px）")

    # 自适应减面：平坦区抽稀、陡坡与边界保留；输出压缩后的网格索引，供压平/导出取原高度
    grid_rows = list(range(GY))
    grid_cols = list(range(GX))
    if args.adaptive and args.adaptive > 1:
        gx0, gy0 = GX, GY
        kept = adaptive_thin(h, GX, GY, keep=args.adaptive,
                             slope_tol=args.slope_tol)
        # 强制保留后缘/前缘边界段：尾部行被整段抽稀后，预览网格会把
        # 大片纹理压成横条纹，故前后各留 18 行不参与减面。
        EDGE_KEEP = 18
        for j in list(range(EDGE_KEEP)) + list(range(GY - EDGE_KEEP, GY)):
            for i in range(GX):
                kept[j][i] = True
        h, grid_rows, grid_cols = compact_grid(h, kept, GX, GY)
        GX, GY = len(grid_cols), len(grid_rows)
        kept_n = GX * GY
        print(f"    自适应减面后 {GX} x {GY} = {kept_n} 顶点 "
              f"（保留 {kept_n} / {gx0*gy0}，剔除 {gx0*gy0-kept_n}）")

    print("\n[5] 建筑地基压平")
    h = flatten_under_buildings(h, GX, GY, eff_step, buildings,
                                grid_cols=grid_cols, grid_rows=grid_rows)

    print("\n[6] 导出 OBJ")
    tex_name = "miramar_tex.png"
    obj_path = os.path.join(args.out, "miramar.obj")
    info = export_obj(obj_path, tex_name, h, GX, GY, eff_step, buildings,
                      W, H, px2m, gray=gray,
                      grid_cols=grid_cols, grid_rows=grid_rows)
    tex_dst = os.path.join(args.out, tex_name)
    if os.path.abspath(src_path) != os.path.abspath(tex_dst):
        shutil.copyfile(src_path, tex_dst)

    size = os.path.getsize(obj_path)
    print(f"    {obj_path}  ({size/1024/1024:.2f} MB)")
    print(f"    顶点 {info['verts']}   地形面 {info['tris_earth']+info['tris_rock']+info['tris_veg']}  "
          f"(沙 {info['tris_earth']} / 岩 {info['tris_rock']} / 草 {info['tris_veg']})   "
          f"墙面 {info['tris_wall']}   顶面 {info['tris_roof']}   "
          f"门窗 {info['tris_detail']}   附属 {info['tris_annex']}   院墙 {info['tris_fence']}")

    # 记录中间数据，供预览/核对
    meta = {
        "src": src_path,
        "image_wh": [W, H],
        "cell_px": round(cell_px, 4),
        "cell_m": args.cell_m,
        "px_to_m": round(px2m, 6),
        "extent_m": [round(W * px2m, 1), round(H * px2m, 1)],
        "grid": [GX, GY],
        "grid_rows": grid_rows,
        "grid_cols": grid_cols,
        "step_px": eff_step,
        "decimate": max(1, args.decimate),
        "adaptive": args.adaptive,
        "auto_grid": args.auto_grid,
        "auto_roi": args.auto_roi,
        "grid_lines": {"v": vlines, "h": hlines} if args.auto_grid else {},
        "terrain_z_range": [
            round(min(h[j][i] for j in range(GY) for i in range(GX)), 2),
            round(max(h[j][i] for j in range(GY) for i in range(GX)), 2),
        ],
        "heightfield": [[round(h[j][i], 3) for i in range(GX)] for j in range(GY)],
        "buildings": info["buildings"],
    }
    with open(os.path.join(args.out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)

    print("\n[7] 建筑清单")
    print("   id roi      bbox(px)                尺寸(m)        高(m)  地面z")
    for b in info["buildings"]:
        bx0, by0, bx1, by1 = b["box_px"]
        print(f"   {b['id']:2d} {b['roi']:7s} ({bx0:3d},{by0:3d})-({bx1:3d},{by1:3d})  "
              f"{b['size_m'][0]:6.1f} x {b['size_m'][1]:5.1f}  {b['height_m']:5.1f}  {b['ground_z']:6.2f}")

    print("\n完成。")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[错误] {e}", file=sys.stderr)
        sys.exit(1)
