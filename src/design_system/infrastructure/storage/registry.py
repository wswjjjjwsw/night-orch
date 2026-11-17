"""orch.registry —— 全局请求映射（并发 submit 幂等）。

依据 docs/design-system-v1-final.md §4：

* 同一 ``request_id`` 同一请求返回原 run；不同内容明确冲突；
* 全局请求映射必须在并发 submit 时同样幂等（单一入口原子登记），
  不能仅锁已知 run。

实现：一请求一文件，``O_CREAT|O_EXCL`` 原子登记；内容写入后 fsync。
竞争者读到既有登记后按 digest 判定「返回原 run / 冲突」。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from design_system.contracts.design import DesignRequest

__all__ = ["RegistryError", "RequestConflict", "RequestRegistry"]


class RegistryError(RuntimeError):
    """登记失败（目录不可写 / 既有登记损坏）。"""


class RequestConflict(ValueError):
    """同一 request_id 但内容不同。"""


class RequestRegistry:
    """``<workspace>/requests/<id-hash>.json`` 的原子登记簿。"""

    def __init__(self, root: Any) -> None:
        self.root = Path(root)

    def _path(self, request_id: str) -> Path:
        h = hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:40]
        return self.root / ("%s.json" % h)

    def lookup(self, request_id: str) -> Optional[Dict[str, Any]]:
        p = self._path(request_id)
        if not p.exists():
            return None
        return self._read(p)

    def register(self, request: DesignRequest, run_id: str) -> Tuple[str, bool]:
        """登记请求 -> run_id。

        返回 ``(run_id, created)``；已存在同内容登记返回原 run（created=False）。
        并发竞争由 ``O_CREAT|O_EXCL`` 决出唯一赢家。
        """
        self.root.mkdir(parents=True, exist_ok=True)
        digest = request.digest()
        p = self._path(request.request_id)
        payload = {
            "request_id": request.request_id,
            "digest": digest,
            "run_id": run_id,
            "contract_version": request.contract_version,
            "registered_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        try:
            fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            existing = self._read_with_retry(p)
            if existing.get("digest") != digest:
                raise RequestConflict(
                    "request_id %r 已有不同内容的登记（既有 run=%s）"
                    % (request.request_id, existing.get("run_id")))
            return str(existing.get("run_id") or ""), False
        try:
            os.write(fd, raw)
            os.fsync(fd)
        finally:
            os.close(fd)
        return run_id, True

    # ── 内部 ─────────────────────────────────────────────────────────────
    def _read(self, p: Path) -> Dict[str, Any]:
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RegistryError("请求登记不可读/坏：%s（%s）" % (p, exc)) from exc
        if not isinstance(obj, dict):
            raise RegistryError("请求登记不是对象：%s" % p)
        return obj

    def _read_with_retry(self, p: Path, attempts: int = 50) -> Dict[str, Any]:
        last: Optional[Exception] = None
        for _ in range(attempts):
            try:
                return self._read(p)
            except RegistryError as exc:
                last = exc
                time.sleep(0.01)
        raise RegistryError("并发登记未完成或损坏：%s（%s）" % (p, last))
