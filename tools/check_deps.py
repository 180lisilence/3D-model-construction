#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
3D 模型构建工程 · 依赖护栏（分层解耦 A 档）

扫描 3D/core 下的本地 #include（引号 + 项目内尖括号），做依赖方向与循环检测：

模块归类（相对 3D/core）：
  core/math · core/ue4math · core/util · core/visible · core/mock   业务分层
  compat/dmalibrary  = mock/DMALibrary/**（影子内存适配，落 MockMemory 模拟空间）
  compat/embree4     = mock/embree4/** 与 mock/EmbreeCompat.h（纯 CPU Embree 兼容层）

判定：
  [ERROR 阻断]
    1. 出现未登记的模块级强连通环（Tarjan SCC，size>1）；
    2. 底层数学模块 core/math、core/ue4math 依赖任何其他模块；
    3. core/util 依赖 core/visible 或 core/mock（C1 util↔visible 环回潮护栏）；
    4. 引号形式的本地 include 解析不到（路径/前缀拼错）。
  [WARNING 不阻断 · 已登记技术债]
    - C2：core/visible -> compat/dmalibrary，且经 compat/dmalibrary -> core/mock
      形成 visible<->mock 债务环（Physx.h 直接使用全局 mem；待 C 档抽 IMemoryReader
      注入后切断，届时须从 KNOWN_DEBT_SCC 移除该 baseline）；
    - 位置债：core/util、core/visible 依赖 compat/embree4（兼容层物理放在 mock/ 目录，
      B 档目录归位时迁到 third_party/compat）。
  尖括号解析不到按系统/第三方头忽略（<vector>、<windows.h> 等）。

用法：
    python tools/check_deps.py            # 检查；存在 ERROR 时退出码 1
    python tools/check_deps.py --graph    # 额外打印完整模块级依赖图

仅用标准库，可在工程根任意位置运行（自动定位 ../3D）。
"""

from __future__ import annotations

import os
import re
import sys
from collections import defaultdict
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TOOL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = TOOL_DIR.parent
SRC_ROOT = PROJECT_ROOT / "3D"
CORE = SRC_ROOT / "core"

# 与 3D/build.cmd 的 /I 保持一致：core、core/mock、3D、third_party/tinyobjloader
SEARCH_ROOTS = [
    CORE,
    CORE / "mock",
    SRC_ROOT,
    SRC_ROOT / "third_party" / "tinyobjloader",
]

# 已登记、允许暂时存在的债务环（C2：内存读取依赖倒置，C 档清偿后删除）
KNOWN_DEBT_SCC = {
    frozenset({"core/visible", "core/mock", "compat/dmalibrary"}),
}

INCLUDE_RE = re.compile(r'#\s*include\s*([<"])([^>"]+)[>"]')
SOURCE_EXTS = {".h", ".hpp", ".hh", ".cpp", ".cc", ".c"}


def module_of(rel_posix: str) -> str:
    """把相对 3D/core 的文件路径映射到模块节点。"""
    if rel_posix.startswith("mock/DMALibrary/"):
        return "compat/dmalibrary"
    if rel_posix.startswith("mock/embree4/") or rel_posix == "mock/EmbreeCompat.h":
        return "compat/embree4"
    parts = rel_posix.split("/")
    top = parts[0]
    if top in {"util", "visible", "mock", "math", "ue4math"}:
        return "core/" + top
    if top == "third_party":
        return "third_party"
    return top


def collect_files() -> dict[str, Path]:
    files: dict[str, Path] = {}
    for dirpath, dirnames, filenames in os.walk(CORE):
        dirnames[:] = [d for d in dirnames if d not in {"build", "__pycache__"}]
        for name in filenames:
            if Path(name).suffix.lower() in SOURCE_EXTS:
                full = Path(dirpath) / name
                files[full.relative_to(CORE).as_posix()] = full
    return files


def resolve_include(src_rel: str, inc: str, kind: str, files: dict[str, Path]):
    """返回 (相对 CORE 的 posix 路径或 None, 是否可解析)。"""
    inc_norm = inc.replace("\\", "/")
    src_dir = os.path.dirname(src_rel)

    # 1) 相对当前文件目录（./ 与 ../ 最关键）
    if inc_norm.startswith(("./", "../")):
        cand = os.path.normpath(os.path.join(src_dir, inc_norm)).replace("\\", "/")
        if cand in files:
            return cand, True

    # 2) 按 build.cmd 的 /I 搜索根解析
    for root in SEARCH_ROOTS:
        cand_path = (root / inc_norm).resolve()
        try:
            cand_rel = cand_path.relative_to(CORE.resolve()).as_posix()
        except ValueError:
            # 落在 CORE 之外（如 third_party）：外部依赖，不算项目边
            if cand_path.is_file():
                return None, True
            continue
        if cand_rel in files:
            return cand_rel, True

    # 3) 引号 include 的 basename 唯一兜底
    if kind == '"':
        base = os.path.basename(inc_norm)
        hits = [rel for rel in files if os.path.basename(rel) == base]
        if len(hits) == 1:
            return hits[0], True

    return None, False


def tarjan_scc(nodes, edges):
    index, low, stack, on_stack = {}, {}, [], set()
    result = []
    counter = 0
    sys.setrecursionlimit(100000)

    def strongconnect(v):
        nonlocal counter
        index[v] = low[v] = counter
        counter += 1
        stack.append(v)
        on_stack.add(v)
        for w in edges.get(v, ()):  # type: ignore[union-attr]
            if w not in index:
                strongconnect(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack.discard(w)
                comp.append(w)
                if w == v:
                    break
            result.append(comp)

    for n in nodes:
        if n not in index:
            strongconnect(n)
    return result


def main() -> int:
    show_graph = "--graph" in sys.argv
    if not CORE.is_dir():
        print(f"[FATAL] 找不到源码目录: {CORE}")
        return 2

    files = collect_files()
    mod_edges: dict[str, set[str]] = defaultdict(set)
    unresolved_quote = []

    for rel, full in sorted(files.items()):
        try:
            text = full.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"[WARN] 无法读取 {rel}: {exc}")
            continue

        for m in INCLUDE_RE.finditer(text):
            kind, inc = m.group(1), m.group(2)
            dst, resolved = resolve_include(rel, inc, kind, files)
            if not resolved:
                if kind == '"':
                    unresolved_quote.append((rel, inc))
                continue  # 尖括号未解析 = 系统/第三方头
            if dst is None or dst == rel:
                continue
            a, b = module_of(rel), module_of(dst)
            if a != b:
                mod_edges[a].add(b)

    errors = []
    warnings = []
    infos = []

    mods = sorted(set(mod_edges) | {m for ds in mod_edges.values() for m in ds})

    # ---- 规则 1：模块级环（区分已登记债务环）----
    sccs = tarjan_scc(mods, mod_edges)
    debt_cycles_seen = set()
    for comp in sccs:
        if len(comp) <= 1:
            continue
        key = frozenset(comp)
        cyc = " <-> ".join(sorted(comp))
        if key in KNOWN_DEBT_SCC:
            debt_cycles_seen.add(key)
            warnings.append(f"[C2 已登记债务环] {cyc}（内存读取依赖倒置，C 档 IMemoryReader 切断）")
        else:
            errors.append(f"未登记的模块级循环依赖: {cyc}")
            for a in sorted(comp):
                for b in sorted(mod_edges.get(a, ())):
                    if b in comp:
                        print(f"        边: {a} -> {b}")

    for known in KNOWN_DEBT_SCC:
        if known not in debt_cycles_seen:
            infos.append("债务环已消除，可从 KNOWN_DEBT_SCC 移除 baseline: " + " <-> ".join(sorted(known)))

    # ---- 规则 2/3：分层方向不变量 ----
    for a, dsts in sorted(mod_edges.items()):
        for b in sorted(dsts):
            if a in ("core/math", "core/ue4math") and not b.startswith(("core/math", "core/ue4math")):
                errors.append(f"底层数学模块 {a} 反向依赖 {b}")
            if a == "core/util" and b in ("core/visible", "core/mock"):
                errors.append(f"core/util 不得依赖 {b}（C1 分层护栏回潮）")

    # ---- 规则 4：引号本地头缺失 ----
    for rel, inc in sorted(set(unresolved_quote)):
        errors.append(f"本地 include 解析失败: {rel} -> \"{inc}\"")

    # ---- 位置/架构债 WARNING（不阻断）----
    for a, dsts in sorted(mod_edges.items()):
        for b in sorted(dsts):
            if a == "core/visible" and b == "compat/dmalibrary":
                warnings.append("C2: core/visible 依赖 compat/dmalibrary（Physx.h 直接用全局 mem，待接口化）")
            if a in ("core/util", "core/visible") and b == "compat/embree4":
                warnings.append(f"位置债: {a} 依赖 compat/embree4（兼容层物理位于 mock/，B 档目录归位时迁移）")

    # ---- 输出 ----
    print("=" * 74)
    print(f"依赖护栏检查  源码根: {CORE}")
    print(f"文件数: {len(files)}   模块数: {len(mods)}")
    print("=" * 74)

    if show_graph:
        print("\n[模块级依赖图]  A -> B 表示 A include B")
        for a in sorted(mod_edges):
            print(f"  {a:20s} -> {sorted(mod_edges[a])}")
        print()

    for w in sorted(set(warnings)):
        print("  ! " + w)
    for i in sorted(set(infos)):
        print("  i " + i)
    if warnings or infos:
        print()

    if errors:
        print(f"[ERROR] {len(errors)} 项违规:")
        for e in errors:
            print("  x " + e)
        print("\n结果: FAIL（退出码 1）")
        return 1

    print("[PASS] 无未登记环；分层方向不变量成立；本地 include 均可解析。")
    if warnings:
        print(f"       另有 {len(set(warnings))} 项已登记技术债 warning（不阻断）。")
    print("结果: OK（退出码 0）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
