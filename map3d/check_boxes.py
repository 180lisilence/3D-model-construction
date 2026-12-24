"""把检测结果画回原图，核对建筑框和网格标定是否准确。

默认输入/输出相对脚本目录；可用 --src / --out 覆盖。
网格线优先从 meta.json 的 grid_lines 读取（自动标定结果），
缺省时退回原图的实测位置 34/142/250/358/466/574 与 108/216/324/432。
"""
import argparse
import json
import os
import sys
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))

ap = argparse.ArgumentParser()
ap.add_argument("--out", default=HERE)
ap.add_argument("--src", default=os.path.join(HERE, "miramar_tex.png"))
args = ap.parse_args()

try:
    with open(os.path.join(args.out, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    im = Image.open(args.src).convert("RGB")
except FileNotFoundError as e:
    print(f"[错误] 文件不存在: {e}", file=sys.stderr)
    sys.exit(1)
except Exception as e:
    print(f"[错误] 加载失败: {e}", file=sys.stderr)
    sys.exit(1)
W, H = im.size
d = ImageDraw.Draw(im)

# 网格线：优先用自动标定结果
vlines = meta.get("grid_lines", {}).get("v", [34, 142, 250, 358, 466, 574])
hlines = meta.get("grid_lines", {}).get("h", [108, 216, 324, 432])
for x in vlines:
    d.line([(x, 0), (x, H)], fill=(0, 220, 220), width=1)
for y in hlines:
    d.line([(0, y), (W, y)], fill=(0, 220, 220), width=1)

# 建筑框
for b in meta["buildings"]:
    x0, y0, x1, y1 = b["box_px"]
    d.rectangle([x0, y0, x1, y1], outline=(255, 40, 40), width=2)
    d.text((x0 + 2, max(0, y0 - 11)), str(b["id"]), fill=(255, 240, 0))

out_png = os.path.join(args.out, "check_boxes.png")
im.save(out_png)
print(f"已保存 {out_png}  建筑 {len(meta['buildings'])} 个")
for b in meta["buildings"]:
    print(f"  #{b['id']:2d} {b['roi']:7s} {b['box_px']}  {b['size_m']}m  h={b['height_m']}m")
