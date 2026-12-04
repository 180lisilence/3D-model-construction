#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从源码产物组装 PC 投递包（可复现打包，不做上传）。

读取工程根 version.properties，把 3D 编译产物 + map3d 模型三件套 + 样例配置
组装到 release/stage-<编号>/，并打成 release/<编号>_<包名>_<code>_<版本>.zip。

用法：
  python tools/build_release.py            # 组装 + 打包
  python tools/build_release.py --clean     # 打包前清空暂存目录

前置：先在 3D/ 下跑 build.cmd 生成两个 exe；map3d/ 下已生成 OBJ/MTL/纹理。
"""
import argparse, hashlib, os, shutil, sys, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROP = ROOT / "version.properties"
REL = ROOT / "release"


def load_props():
    if not PROP.is_file():
        sys.exit("缺少 version.properties")
    raw = {}
    for line in PROP.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            raw[k.strip()] = v.strip()
    return raw


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", action="store_true", help="打包前清空暂存目录")
    a = ap.parse_args()

    p = load_props()
    code, ver = p["versionCode"], p["versionName"]
    no, pkg = p["marketNo"], p["packageName"]
    stage = REL / f"stage-{no}"

    exe_src = ROOT / "3D"
    needed_exe = ["AuroraLauncher.exe", "PhysxPUBGMock.exe"]
    for n in needed_exe:
        if not (exe_src / n).is_file():
            sys.exit(f"缺少编译产物 3D/{n}，请先跑 3D/build.cmd")

    if a.clean and stage.is_dir():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)

    # 1) 两个 exe + 样例配置
    for n in needed_exe:
        shutil.copy2(exe_src / n, stage / n)
    for n in ["scene.ini.example", "launcher.ini.example"]:
        src = exe_src / n
        if src.is_file():
            shutil.copy2(src, stage / n)

    # 2) map3d 模型三件套
    m3 = stage / "map3d"
    m3.mkdir(exist_ok=True)
    for n in ["miramar.obj", "miramar.mtl", "miramar_tex.png"]:
        src = ROOT / "map3d" / n
        if not src.is_file():
            sys.exit(f"缺少 map3d/{n}，请先跑 map3d/build_map3d.py")
        shutil.copy2(src, m3 / n)

    # 3) 打包
    REL.mkdir(exist_ok=True)
    zip_name = f"{no}_{pkg}_{code}_{ver}.zip"
    zip_path = REL / zip_name
    if zip_path.is_file():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(stage.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(stage).as_posix())

    size = zip_path.stat().st_size
    print(f"[ok] {zip_name}  {size} B")
    print(f"[sha256] {sha256(zip_path)}")
    print(f"[stage] {stage}")


if __name__ == "__main__":
    main()
