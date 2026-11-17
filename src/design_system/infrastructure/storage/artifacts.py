"""orch.artifacts —— 产物封存（不可变 blob + digest + manifest）。

依据 docs/design-system-v1-final.md §8.2：

* 产物由受控 store/提交逻辑封存（不是模型声称已写即提交）；
* Sealed 引用实际 blob；``out/`` 是公开结果的投影而非权威，缺失投影可重建；
* 审核与投影均绑定具体版本/digest。

本模块只做内容寻址存储与 journal 记账，不判设计质量。
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from design_system.contracts.design import ArtifactRef, Manifest
from design_system.infrastructure.journal.run_journal import Journal

__all__ = ["ArtifactError", "ArtifactStore"]


class ArtifactError(RuntimeError):
    """产物封存失败（IO / digest 不匹配 / journal 未就绪）。"""


class ArtifactStore:
    """run 级产物仓库：``blobs/<digest>`` + ``out/<id>`` 投影。"""

    def __init__(self, run_dir: Any, journal: Journal) -> None:
        self.run_dir = Path(run_dir)
        self.journal = journal
        self.blob_dir = self.run_dir / "blobs"
        self.out_dir = self.run_dir / "out"

    # ── 封存 ─────────────────────────────────────────────────────────────
    def seal(self, artifact_id: str, content: str, *,
             version: Optional[int] = None) -> ArtifactRef:
        """把正文封存为不可变 blob，追加 ``ArtifactSealed``，并更新公开投影。

        同一 ``artifact_id`` + 同一 digest 的重封存是幂等的：返回既有版本，
        不重复追加事件（恢复/重试不产生新版本）。
        """
        if not artifact_id or not str(artifact_id).strip():
            raise ArtifactError("artifact_id 必须是非空字符串")
        data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        digest = hashlib.sha256(data).hexdigest()
        existing = self.find(artifact_id)
        if existing is not None and existing.digest == digest:
            return existing

        self.blob_dir.mkdir(parents=True, exist_ok=True)
        blob = self.blob_dir / digest
        if not blob.exists():
            tmp = self.blob_dir / (digest + ".tmp")
            with tmp.open("wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(str(tmp), str(blob))
            self._fsync_dir(self.blob_dir)

        if version is None:
            version = self._next_version(artifact_id)
        ref = ArtifactRef(id=str(artifact_id), digest=digest,
                          ref=str(blob), version=int(version), bytes=len(data))
        self.journal.append("ArtifactSealed", id=ref.id, digest=ref.digest,
                            ref=ref.ref, version=ref.version, bytes=ref.bytes)
        self._project(ref, data)
        return ref

    def _project(self, ref: ArtifactRef, data: bytes) -> None:
        """公开投影 ``out/<id>``；投影失败不否定已封存事实，只记诊断。"""
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            safe = ref.id.replace("/", "_")
            p = self.out_dir / safe
            tmp = p.with_suffix(p.suffix + ".tmp")
            with tmp.open("wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(str(tmp), str(p))
        except OSError as exc:
            self.journal.append("Diagnostic", event="projection_failed",
                                artifact=ref.id, why=str(exc)[:200])

    # ── 查询 / 校验 ──────────────────────────────────────────────────────
    def _events(self) -> List[Dict[str, Any]]:
        out = []
        for ev in self.journal.read():
            if ev.type == "ArtifactSealed":
                out.append(ev.payload)
        return out

    def find(self, artifact_id: str) -> Optional[ArtifactRef]:
        hit = None
        for p in self._events():
            if str(p.get("id")) == artifact_id:
                hit = p
        if hit is None:
            return None
        return ArtifactRef(id=str(hit.get("id")), digest=str(hit.get("digest") or ""),
                           ref=str(hit.get("ref") or ""),
                           version=int(hit.get("version") or 1),
                           bytes=int(hit.get("bytes") or 0))

    def _next_version(self, artifact_id: str) -> int:
        vs = [int(p.get("version") or 1) for p in self._events()
              if str(p.get("id")) == artifact_id]
        return (max(vs) + 1) if vs else 1

    def manifest(self) -> Manifest:
        latest: Dict[str, ArtifactRef] = {}
        for p in self._events():
            aid = str(p.get("id") or "")
            if not aid:
                continue
            latest[aid] = ArtifactRef(
                id=aid, digest=str(p.get("digest") or ""),
                ref=str(p.get("ref") or ""), version=int(p.get("version") or 1),
                bytes=int(p.get("bytes") or 0))
        arts = [latest[k] for k in sorted(latest)]
        version = max([a.version for a in arts] or [0])
        return Manifest(version=version, artifacts=arts)

    def read_text(self, ref: Any) -> str:
        """读回已封存 blob（调用方只拿到公开 ref，不直接碰文件系统）。"""
        path = getattr(ref, "ref", ref)
        return Path(str(path)).read_text(encoding="utf-8")

    def verify(self, ref: ArtifactRef) -> bool:
        """按 digest 校验 blob 内容（审核/终态校验用）。"""
        p = Path(ref.ref)
        if not p.exists():
            return False
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest() == ref.digest

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        try:
            fd = os.open(str(path), os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)
