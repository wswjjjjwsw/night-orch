"""infrastructure.storage.files —— FileOpsPort 的 L1 实现（唯一的常规文件读写点）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, List

__all__ = ["LocalFiles"]


class LocalFiles:
    def exists(self, path: Any) -> bool:
        return Path(path).exists()

    def read_text(self, path: Any) -> str:
        try:
            return Path(path).read_text(encoding="utf-8")
        except OSError:
            return ""

    def write_text(self, path: Any, text: str) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def glob(self, base: Any, pattern: str) -> List[Path]:
        return sorted(Path(base).glob(pattern))
