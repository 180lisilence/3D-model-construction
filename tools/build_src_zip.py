# -*- coding: utf-8 -*-
"""组装 15 号工程源码归档包（复刻上一版 -src.zip 范围）。"""
import hashlib, os, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REL = ROOT / "release"


def load_props():
    raw = {}
    for line in (ROOT / "version.properties").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            raw[k.strip()] = v.strip()
    return raw


P = load_props()
OUT = REL / f"{P['marketNo']}_{P['packageName']}_{P['versionCode']}_{P['versionName']}-src.zip"

EXCLUDE_DIRS = {".git", "release", "gt-particle", ".env-setup", "__pycache__",
                "build", "shots", "_send", ".idea", ".vscode"}
EXCLUDE_SUFFIX = {".pdb", ".bmp", ".pid", ".log", ".dmp", ".part", ".suo", ".user",
                  ".pyc", ".tmp"}
# 根目录纳入的文件
ROOT_FILES = {".gitignore", ".nojekyll", "后期方向展望.md", "开发记录.md",
              "AI开发对话总结记录.md", "分层解耦方案.md", "index.html", "README.md",
              "version.properties", "requirements.txt"}
# 纳入的顶层目录
INCLUDE_DIRS = ["3D", "map3d", "tools"]
# map3d 下排除的产物文件名
MAP3D_EXCLUDE = {"viewer.html", "model.json", "miramar.glb", "compare.png",
                 "check_boxes.png"}


def excluded(rel: Path) -> bool:
    parts = rel.parts
    if any(part in EXCLUDE_DIRS for part in parts):
        return True
    if rel.suffix.lower() in EXCLUDE_SUFFIX:
        return True
    if parts[0] == "map3d" and rel.name in MAP3D_EXCLUDE:
        return True
    if rel.match("map3d/preview_*.png"):
        return True
    return False


files = []
# 根文件
for name in ROOT_FILES:
    p = ROOT / name
    if p.is_file():
        files.append(p)
# 目录递归
for d in INCLUDE_DIRS:
    base = ROOT / d
    if not base.is_dir():
        continue
    for p in base.rglob("*"):
        if p.is_file() and not excluded(p.relative_to(ROOT)):
            files.append(p)

REL.mkdir(exist_ok=True)
if OUT.is_file():
    OUT.unlink()
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(files):
        z.write(p, p.relative_to(ROOT).as_posix())

h = hashlib.sha256(OUT.read_bytes()).hexdigest()
print("entries:", len(files))
print("out:", OUT.name)
print("size:", OUT.stat().st_size)
print("sha256:", h)
