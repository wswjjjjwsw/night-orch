"""tools/check_layers.py —— 六层纵向架构的机械检查器（声明 + AST）。

唯一真源：各层目录下的 ``layer.json``（owns / exports / depends_on / io）。
检查项：
  1. 未归属架构层的源码文件（src/ 下）
  2. 未声明依赖（source layer depends_on 不含 target layer）
  3. 私有模块访问（target module 不在 target layer.exports）
  4. 反向依赖（低层 import 高层）
  5. L2–L4 直接依赖 L1 具体实现（基础设施泄漏）
  6. L0 依赖任何其他层
  7. 非法 I/O（io=false 的层 import 文件/网络/进程库）
  8. 循环依赖（含函数内延迟 import）

用法：
  PYTHONPATH=src python3 tools/check_layers.py [--json] [--graph] [--repo ROOT]
退出码：0 通过；1 有违规；2 用法/声明错误。
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

IO_MODULES = frozenset({
    "os", "io", "pathlib", "subprocess", "socket", "urllib", "http",
    "fcntl", "shutil", "sqlite3", "tempfile", "requests",
})

LAYER_DIRS = ("contracts", "infrastructure", "kernel", "cognition",
              "orchestration", "entrypoints")


class DeclError(RuntimeError):
    pass


def _load_decl(layer_dir: Path) -> Dict[str, Any]:
    p = layer_dir / "layer.json"
    if not p.exists():
        raise DeclError("缺少 layer.json：%s" % p)
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DeclError("layer.json 不可读：%s（%s）" % (p, exc)) from exc
    for key in ("layer", "name", "owns", "exports", "depends_on"):
        if key not in obj:
            raise DeclError("%s 缺字段 %s" % (p, key))
    try:
        obj["_level"] = int(str(obj["layer"]).lstrip("L"))
    except ValueError as exc:
        raise DeclError("%s 的 layer 非法：%r" % (p, obj.get("layer"))) from exc
    obj["_dir"] = layer_dir.name
    return obj


def _module_name(src: Path, path: Path) -> str:
    rel = path.relative_to(src).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _iter_modules(src: Path) -> Iterable[Tuple[str, Path]]:
    base = src / "design_system"
    for p in sorted(base.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        yield _module_name(src, p), p


def _imports(tree: ast.AST) -> List[Tuple[str, int, bool]]:
    """返回 (module, line, is_from)。含函数内 import（ast.walk 覆盖）。"""
    out: List[Tuple[str, int, bool]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                out.append((a.name, getattr(node, "lineno", 0), False))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for a in node.names:
                if mod:
                    out.append((mod + "." + a.name, getattr(node, "lineno", 0), True))
                out.append((mod or a.name, getattr(node, "lineno", 0), True))
    return out


def _match(pattern: str, module: str) -> bool:
    if pattern.endswith(".*"):
        prefix = pattern[:-2]
        return module == prefix or module.startswith(prefix + ".")
    return module == pattern


def _layer_of(module: str, modules: Dict[str, Path],
              decls: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    parts = module.split(".")
    if len(parts) >= 2 and parts[0] == "design_system" and parts[1] in decls:
        return decls[parts[1]]
    return None


def _resolve(imported: str, modules: Dict[str, Path]) -> str:
    """把 import 目标解析到真实模块（找不到就回落到存在的父前缀）。"""
    parts = imported.split(".")
    while parts:
        cand = ".".join(parts)
        if cand in modules:
            return cand
        parts = parts[:-1]
    return imported


def check(repo: Path) -> Dict[str, Any]:
    src = repo / "src"
    base = src / "design_system"
    if not base.exists():
        raise DeclError("缺少 src/design_system：%s" % base)

    decls: Dict[str, Dict[str, Any]] = {}
    for name in LAYER_DIRS:
        d = base / name
        if not d.exists():
            raise DeclError("缺少架构层目录：%s" % d)
        decls[name] = _load_decl(d)

    modules: Dict[str, Path] = dict(_iter_modules(src))
    violations: List[Dict[str, Any]] = []
    graph: Dict[str, Set[str]] = {m: set() for m in modules}
    layer_edges: Dict[Tuple[str, str], int] = defaultdict(int)

    # 顶层包文件：__init__.py 豁免；__main__.py 归 L5
    top_files = [p for p in base.glob("*.py")]
    for p in top_files:
        if p.name in ("__init__.py", "__main__.py"):
            continue
        violations.append({"rule": "unassigned_source", "file": str(p),
                           "detail": "顶层包内未归属架构层的源码文件"})

    for name, path in modules.items():
        if name == "design_system":
            continue                      # 顶层包 __init__ 是包标记，不是源码模块
        if name == "design_system.__main__":
            layer = decls["entrypoints"]  # 顶层 -m 入口归 L5
        else:
            layer = _layer_of(name, modules, decls)
        if layer is None:
            violations.append({"rule": "unassigned_source", "file": str(path),
                               "module": name})
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            violations.append({"rule": "parse", "module": name, "file": str(path),
                               "line": exc.lineno or 0, "detail": str(exc)})
            continue

        seen_edges: Set[Tuple[str, int]] = set()
        for imported, line, _is_from in _imports(tree):
            if not imported.startswith("design_system"):
                top = imported.split(".")[0]
                if layer["io"] is False and top in IO_MODULES:
                    violations.append({"rule": "illegal_io", "module": name,
                                       "import": imported, "line": line,
                                       "detail": "io=false 的层不得直接 import I/O"})
                continue
            target_mod = _resolve(imported, modules)
            target = _layer_of(target_mod, modules, decls)
            if target is None:
                continue
            if target_mod == name:
                continue
            if (target_mod, line) in seen_edges:
                continue
            seen_edges.add((target_mod, line))
            graph[name].add(target_mod)
            src_l, tgt_l = layer["_level"], target["_level"]
            layer_edges[(layer["layer"], target["layer"])] += 1
            if src_l == tgt_l:
                continue                  # 同层内部依赖自由；跨层才受 exports 约束
            # 反向依赖（低层 import 高层）
            if tgt_l > src_l:
                violations.append({"rule": "reverse_dependency", "module": name,
                                   "import": target_mod, "line": line,
                                   "detail": "%s 不得依赖更高层 %s"
                                             % (layer["layer"], target["layer"])})
            # L0 不得依赖其他层
            if src_l == 0:
                violations.append({"rule": "L0_depends_outward", "module": name,
                                   "import": target_mod, "line": line})
            # L2–L4 不得直接依赖 L1 实现
            if src_l in (2, 3, 4) and tgt_l == 1:
                violations.append({"rule": "infrastructure_leak", "module": name,
                                   "import": target_mod, "line": line,
                                   "detail": "L2–L4 须经 L0 端口访问 I/O，不得依赖 L1 实现"})
            # 未声明依赖
            dep = (layer.get("depends_on") or {}).get(target["layer"])
            if dep is None:
                violations.append({"rule": "undeclared_dependency", "module": name,
                                   "import": target_mod, "line": line,
                                   "detail": "%s 未声明依赖 %s"
                                             % (layer["layer"], target["layer"])})
            # 私有模块访问
            elif not any(_match(pat, target_mod) for pat in dep):
                violations.append({"rule": "private_import", "module": name,
                                   "import": target_mod, "line": line,
                                   "detail": "%s 不在 %s 对 %s 的公开 exports 中"
                                             % (target_mod, target["layer"],
                                                layer["layer"])})

    cycles = _find_cycles(graph)
    for cyc in cycles:
        violations.append({"rule": "cycle", "cycle": cyc, "module": cyc[0]})

    # 顶层 __main__ 归 L5 的映射仅用于文档说明；不参与依赖边
    return {
        "repo": str(repo),
        "layers": {k: {"layer": v["layer"], "name": v["name"],
                       "exports": v["exports"], "io": v["io"]}
                   for k, v in decls.items()},
        "n_modules": len(modules),
        "layer_edges": {"%s->%s" % k: v for k, v in sorted(layer_edges.items())},
        "violations": violations,
        "cycles": cycles,
        "ok": not violations,
    }


def _find_cycles(graph: Dict[str, Set[str]]) -> List[List[str]]:
    color: Dict[str, int] = {}
    stack: List[str] = []
    out: List[List[str]] = []
    seen: Set[Tuple[str, ...]] = set()

    def dfs(u: str) -> None:
        color[u] = 1
        stack.append(u)
        for v in sorted(graph.get(u, ())):
            if color.get(v, 0) == 0:
                dfs(v)
            elif color.get(v, 0) == 1 and v in stack:
                i = stack.index(v)
                cyc = tuple(stack[i:] + [v])
                key = tuple(sorted(set(cyc)))
                if key not in seen:
                    seen.add(key)
                    out.append(list(cyc))
        stack.pop()
        color[u] = 2

    for m in sorted(graph):
        if color.get(m, 0) == 0:
            dfs(m)
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="六层架构机械检查")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--graph", action="store_true", help="输出层间依赖图（Mermaid）")
    ns = ap.parse_args(argv)
    try:
        result = check(Path(ns.repo).resolve())
    except DeclError as exc:
        print("层声明错误：%s" % exc, file=sys.stderr)
        return 2

    if ns.graph:
        print("```mermaid")
        print("flowchart TD")
        for edge, n in sorted(result["layer_edges"].items()):
            a, b = edge.split("->")
            print("    %s -->|%d| %s" % (a, b, n))
        print("```")
        return 0
    if ns.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("modules=%d violations=%d cycles=%d"
              % (result["n_modules"], len(result["violations"]), len(result["cycles"])))
        for v in result["violations"][:60]:
            print("  - %s: %s" % (v.get("rule"), v))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
