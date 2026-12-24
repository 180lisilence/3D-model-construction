# -*- coding: utf-8 -*-
"""把 miramar.obj 导出成浏览器可加载的 GLB（含贴图），供本地 3D 查看器使用。"""
import os
import sys

try:
    import trimesh
    import numpy as np
except ImportError as e:
    print(f"[错误] 缺少依赖（trimesh/numpy）: {e}", file=sys.stderr)
    print("请先安装: pip install trimesh numpy", file=sys.stderr)
    sys.exit(1)

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

try:
    scene = trimesh.load("miramar.obj", process=False)
except Exception as e:
    print(f"[错误] OBJ 加载失败: {e}", file=sys.stderr)
    sys.exit(1)

geoms = list(scene.geometry.values())
if not geoms:
    print("[错误] OBJ 中没有可导出的几何体", file=sys.stderr)
    sys.exit(1)

# 统一把模型放到以中心为原点、按高度归一化，方便查看器自动取景
verts_all = np.vstack([g.vertices for g in geoms])
if verts_all.size == 0:
    print("[错误] 顶点为空", file=sys.stderr)
    sys.exit(1)

center = (verts_all.min(0) + verts_all.max(0)) / 2.0
scale = float((verts_all.max(0) - verts_all.min(0)).max())
if scale <= 1e-9:
    scale = 1.0  # 零尺寸模型避免除零

for name, g in scene.geometry.items():
    g.vertices = (g.vertices - center) / scale

out = "miramar.glb"
try:
    scene.export(out)
except Exception as e:
    print(f"[错误] GLB 导出失败: {e}", file=sys.stderr)
    sys.exit(1)

print("exported", out, os.path.getsize(out), "bytes")
print("groups:", {k: (len(v.vertices), len(v.faces)) for k, v in scene.geometry.items()})
