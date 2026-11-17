"""infrastructure.storage.stages_loader —— stages.yaml 加载（L1，唯一 YAML 读取点）。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, List, Optional, Union

import yaml

from design_system.contracts.stages import Decl, DeclError

__all__ = ["load_stages", "main"]


def load_stages(path: Union[str, Path]) -> Decl:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise DeclError("stages.yaml 不存在：%s" % p)
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise DeclError("YAML 解析失败：%s" % exc) from exc
    return Decl.from_dict(raw, source=p)


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("用法：python3 -m design_system.infrastructure.storage.stages_loader <stages.yaml>",
              file=sys.stderr)
        return 2
    try:
        decl = load_stages(args[0])
    except DeclError as exc:
        print(f"decl 校验失败：{exc}", file=sys.stderr)
        return 2
    print("\n".join(decl.summary_lines()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
