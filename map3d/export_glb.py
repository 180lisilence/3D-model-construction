# -*- coding: utf-8 -*-
"""把 miramar.obj 导出成浏览器可加载的 GLB（含贴图），供本地 3D 查看器使用。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common

common.require_trimesh()
common.setup_workdir()

scene = common.load_scene()
geoms = common.get_geoms(scene, "OBJ 中没有可导出的几何体")

# 统一把模型放到以中心为原点、按高度归一化，方便查看器自动取景
verts_all = common.all_vertices(geoms, "顶点为空")
center, scale = common.center_scale(verts_all)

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
