"""scripts/layering_check.py —— 机械分层检查（AST，含负例可测）。

依据 docs/design-system-v1-final.md §3.1：

* 含函数内 import；拦截领域/应用规则直接 I/O、跨领域私有 import、循环依赖；
* 检查器纳入离线测试，配备负例；历史例外只减不增并有删除条件；
* 静态检查不是安全沙箱，也不能证明运行时的独占写入。

规则：
  R1  orch 不得 import kernel.*；kernel 不得 import orch.*（只经子进程/窄合同）
  R2  common 不得 import orch.* / kernel.*（共享叶子包只向下）
  R3  领域模块不得 import 直接 I/O 模块（os / io / pathlib / subprocess / socket /
      urllib / http / fcntl / shutil）——I/O 归 adapter/store
  R4  模块级真实 import 不得成环

用法：
  python3 scripts/layering_check.py [--json] [repo_root]
退出码：0 干净（或未超基线）；1 有新增违规；2 用法。
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

IO_MODULES = frozenset({
    "os", "io", "pathlib", "subprocess", "socket", "urllib", "http",
    "fcntl", "shutil",
})

# 领域规则（必须可脱离 I/O 测试）
DOMAIN_MODULES = frozenset({
    "orch.contracts",
    "kernel.nodes",
    "kernel.contract",
    "kernel.judge",
    "kernel.gates",
})

BASELINE_NAME = "layering-baseline.json"


def _module_name(root: Path, path: Path) -> str:
    rel = path.relative_to(root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _iter_modules(root: Path) -> Iterable[Tuple[str, Path]]:
    for pkg in ("orch", "kernel", "common"):
        base = root / pkg
        if not base.exists():
            continue
        for p in sorted(base.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            yield _module_name(root, p), p


def _parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imports(tree: ast.AST) -> List[Tuple[str, int]]:
    out: List[Tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                out.append((a.name, getattr(node, "lineno", 0)))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for a in node.names:
                # from pkg import name：先尝试 pkg.name 作为模块
                out.append(((mod + "." + a.name) if mod else a.name,
                            getattr(node, "lineno", 0)))
                if mod:
                    out.append((mod, getattr(node, "lineno", 0)))
    return out


def _is_prefix(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def check(root: Path) -> Dict[str, Any]:
    modules = {name: path for name, path in _iter_modules(root)}
    violations: List[Dict[str, Any]] = []
    graph: Dict[str, Set[str]] = {m: set() for m in modules}

    for name, path in modules.items():
        try:
            tree = _parse(path)
        except SyntaxError as exc:
            violations.append({"rule": "parse", "module": name,
                               "detail": str(exc), "line": exc.lineno or 0})
            continue
        for imported, line in _imports(tree):
            target = imported
            if target not in modules:
                # from a import b 的 a.b 不存在时，回落到顶层包
                parts = target.split(".")
                while parts and ".".join(parts) not in modules:
                    parts = parts[:-1]
                target = ".".join(parts)
            if target in modules and target != name:
                graph[name].add(target)

            # R1 跨领域私有 import
            if _is_prefix(name, "orch") and _is_prefix(imported, "kernel"):
                violations.append({"rule": "R1_orch_imports_kernel",
                                   "module": name, "import": imported, "line": line})
            if _is_prefix(name, "kernel") and _is_prefix(imported, "orch"):
                violations.append({"rule": "R1_kernel_imports_orch",
                                   "module": name, "import": imported, "line": line})
            # R2 common 向上
            if _is_prefix(name, "common") and (
                    _is_prefix(imported, "orch") or _is_prefix(imported, "kernel")):
                violations.append({"rule": "R2_common_upward",
                                   "module": name, "import": imported, "line": line})
            # R3 领域直接 I/O
            if name in DOMAIN_MODULES:
                top = imported.split(".")[0]
                if top in IO_MODULES:
                    violations.append({"rule": "R3_domain_io",
                                       "module": name, "import": imported, "line": line})

    # R4 环（仅模块级真实边）
    cycles = _find_cycles(graph)
    for cyc in cycles:
        violations.append({"rule": "R4_cycle", "cycle": cyc, "module": cyc[0], "line": 0})

    return {
        "root": str(root),
        "n_modules": len(modules),
        "n_violations": len(violations),
        "violations": violations,
        "cycles": cycles,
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


def _baseline_path(root: Path) -> Path:
    return root / "scripts" / BASELINE_NAME


def load_baseline(root: Path) -> Dict[str, int]:
    p = _baseline_path(root)
    if not p.exists():
        return {}
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): int(v) for k, v in (obj or {}).items()}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="AST 分层检查（§3.1）")
    ap.add_argument("root", nargs="?", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--update-baseline", action="store_true")
    ns = ap.parse_args(argv)
    root = Path(ns.root).resolve()
    result = check(root)
    counts: Dict[str, int] = {}
    for v in result["violations"]:
        counts[v["rule"]] = counts.get(v["rule"], 0) + 1
    result["counts"] = counts

    if ns.update_baseline:
        p = _baseline_path(root)
        p.write_text(json.dumps(counts, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
        result["baseline_written"] = str(p)

    baseline = load_baseline(root)
    regressions = {k: v for k, v in counts.items() if v > baseline.get(k, 0)}
    result["regressions"] = regressions
    result["ok"] = not regressions

    if ns.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"modules={result['n_modules']} violations={result['n_violations']} "
              f"cycles={len(result['cycles'])}")
        for v in result["violations"][:40]:
            print("  - %s: %s" % (v.get("rule"), v))
        if regressions:
            print("新增违规（超过基线）：%s" % regressions)
        else:
            print("无新增分层违规（基线：%s）" % (baseline or "空"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
