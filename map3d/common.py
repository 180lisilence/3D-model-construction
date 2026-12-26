# -*- coding: utf-8 -*-
"""map3d 管线公共样板（分层解耦 A 档抽取）。

收敛 export_glb.py / build_viewer.py 等 CLI 脚本重复的：
  - 工作目录定位（始终在 map3d/ 下读写产物）；
  - trimesh/numpy 依赖检查与安装提示；
  - OBJ 加载、空几何体/空顶点校验；
  - 包围盒中心与归一化缩放（含零尺寸兜底）。

各脚本仍保持独立 CLI 与各自的错误文案，只复用无副作用的公共流程。
仅依赖标准库；trimesh/numpy 在 require_trimesh() 时才导入。
"""

import os
import sys

OBJ_NAME = "miramar.obj"

_TRIMESH = None
_NP = None


def setup_workdir() -> str:
    """切换到本文件所在目录，保证相对路径的 OBJ/贴图/产物始终落在 map3d/。"""
    here = os.path.dirname(os.path.abspath(__file__))
    os.chdir(here)
    return here


def require_trimesh():
    """导入 trimesh + numpy；缺失时打印安装提示并以退出码 1 结束。返回 (trimesh, numpy)。"""
    global _TRIMESH, _NP
    try:
        import trimesh
        import numpy as np
    except ImportError as e:
        print(f"[错误] 缺少依赖（trimesh/numpy）: {e}", file=sys.stderr)
        print("请先安装: pip install -r requirements.txt", file=sys.stderr)
        sys.exit(1)
    _TRIMESH = trimesh
    _NP = np
    return trimesh, np


def _numpy():
    if _NP is None:
        import numpy as np
        globals()["_NP"] = np
    return _NP


def load_scene(name: str = OBJ_NAME):
    """加载 OBJ（不做 process 合并，保留按材质分组的 geometry）。失败即退出。"""
    trimesh = _TRIMESH
    if trimesh is None:
        import trimesh as _tm
        trimesh = _tm
    try:
        return trimesh.load(name, process=False)
    except Exception as e:
        print(f"[错误] OBJ 加载失败: {e}", file=sys.stderr)
        sys.exit(1)


def get_geoms(scene, empty_message: str):
    """取 scene.geometry 的值列表；为空时用调用方的语义化文案退出。"""
    geoms = list(scene.geometry.values())
    if not geoms:
        print(f"[错误] {empty_message}", file=sys.stderr)
        sys.exit(1)
    return geoms


def all_vertices(geoms, empty_message: str = "顶点为空"):
    """拼接所有 geometry 的顶点；空数组保护后返回 numpy 数组。"""
    np = _numpy()
    verts_all = np.vstack([g.vertices for g in geoms])
    if verts_all.size == 0:
        print(f"[错误] {empty_message}", file=sys.stderr)
        sys.exit(1)
    return verts_all


def center_scale(verts_all):
    """返回 (包围盒中心, 最大边长归一化缩放)；零尺寸模型 scale 兜底为 1.0 防除零。"""
    np = _numpy()
    center = (verts_all.min(0) + verts_all.max(0)) / 2.0
    scale = float((verts_all.max(0) - verts_all.min(0)).max())
    if scale <= 1e-9:
        scale = 1.0
    return center, scale
