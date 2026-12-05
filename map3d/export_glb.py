# -*- coding: utf-8 -*-
"""把 miramar.obj 导出成浏览器可加载的 GLB（含贴图），供本地 3D 查看器使用。"""
import os, trimesh, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

scene = trimesh.load("miramar.obj", process=False)

# 统一把模型放到以中心为原点、按高度归一化，方便查看器自动取景
verts_all = np.vstack([g.vertices for g in scene.geometry.values()])
center = (verts_all.min(0) + verts_all.max(0)) / 2.0
scale = (verts_all.max(0) - verts_all.min(0)).max()

for name, g in scene.geometry.items():
    g.vertices = (g.vertices - center) / scale

out = "miramar.glb"
scene.export(out)
print("exported", out, os.path.getsize(out), "bytes")
print("groups:", {k: (len(v.vertices), len(v.faces)) for k, v in scene.geometry.items()})
