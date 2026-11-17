"""orch.decl —— 外层唯一真源 stages.yaml 的加载 / 校验 / 数据模型。

职责：
  * 读 YAML（唯一真源）-> [StageSpec]；
  * 加载即校验：非法结构立刻 raise（不静默、不降级）；
  * 提供环节域、按号取环节、covers 展开等只读查询。

本模块不做任何执行、不拼 prompt 正文、不管排队（§2.3 编排器职责边界）。
命令行：  python3 -m orch.decl stages.yaml   # 打印环节域与每环节 form/covers
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml

# form 的两个取值（★ 唯一分派依据）
# 输入/输出形态（三值，owner 2026-10-17 定）
IO_READ = "read-heavy"      # 要读的多、要写的少（审核类：通篇审核 / 压缩交付 / 忠实性审核）
IO_WRITE = "write-heavy"    # 要写的多（入口逐字记账 / 需求结构化 / 选驱动打分）
IO_BALANCED = "balanced"    # 读写都重（问题界定：取证 + 写现象表）
IO_PROFILES = (IO_READ, IO_WRITE, IO_BALANCED)
FORM_NODE = "node"
FORM_TREE = "tree"
FORMS = (FORM_NODE, FORM_TREE)


class DeclError(ValueError):
    """stages.yaml 结构非法。加载即抛，绝不静默。"""


def _require_str(raw: Dict[str, Any], key: str, where: str) -> str:
    v = raw.get(key)
    if not isinstance(v, str) or not v.strip():
        raise DeclError(f"{where}: 缺 {key}（必须是非空字符串）")
    return v


def _opt_str_list(raw: Dict[str, Any], key: str, where: str) -> List[str]:
    v = raw.get(key, [])
    if v is None:
        return []
    if not isinstance(v, list) or any(not isinstance(x, str) for x in v):
        raise DeclError(f"{where}: {key} 必须是字符串数组")
    return list(v)


def _opt_int_list(raw: Dict[str, Any], key: str, where: str) -> List[int]:
    v = raw.get(key, [])
    if v is None:
        return []
    if not isinstance(v, list) or any(
            isinstance(x, bool) or not isinstance(x, int) for x in v):
        raise DeclError(f"{where}: {key} 必须是整数数组")
    return list(v)


@dataclass(frozen=True)
class TreeBinding:
    """form=tree 环节的内核绑定（§2.2.2）。

    executor / argv / run_dir / produces 必填；argv_if_frame / input_globs /
    frame_globs / pending 缺省为空。
    """
    executor: str
    argv: List[str] = field(default_factory=list)
    argv_if_frame: List[str] = field(default_factory=list)
    input_globs: List[str] = field(default_factory=list)
    frame_globs: List[str] = field(default_factory=list)
    run_dir: str = ""
    produces: str = ""
    pending: str = ""

    @classmethod
    def from_dict(cls, raw: Any, where: str) -> "TreeBinding":
        if not isinstance(raw, dict):
            raise DeclError(f"{where}: tree 必须是对象，当前 {type(raw).__name__}")
        executor = _require_str(raw, "executor", where + ".tree")
        argv = _opt_str_list(raw, "argv", where + ".tree")
        if not argv:
            raise DeclError(f"{where}: tree.argv 必填且非空")
        run_dir = _require_str(raw, "run_dir", where + ".tree")
        produces = _require_str(raw, "produces", where + ".tree")
        return cls(
            executor=executor,
            argv=argv,
            argv_if_frame=_opt_str_list(raw, "argv_if_frame", where + ".tree"),
            input_globs=_opt_str_list(raw, "input_globs", where + ".tree"),
            frame_globs=_opt_str_list(raw, "frame_globs", where + ".tree"),
            run_dir=run_dir,
            produces=produces,
            pending=str(raw.get("pending") or ""),
        )


@dataclass(frozen=True)
class StageSpec:
    """一个环节的声明（§2.2.2）。

    n        环节号（-1 起；排序即推进顺序）
    name     环节名
    form     node | tree（★ 唯一分派依据）
    covers   本条 stage 吸收的原始环节号（表达「坍缩 / 合并」）
    prompt   L1 骨架文件名（prompts/ 下，相对引用）
    artifact 该环节产物文件名
    gate     收口闸子命令名；None = 无收口闸
    l3       知识层文件（prompts/knowledge/ 下）
    inputs   本环节要读的**上游材料**（glob，相对 staging/<req>/；`@req` = REQ/<req_id>.md）
    io       本拍的**输入/输出形态**（read-heavy / write-heavy / balanced；空=不声明）
             —— 说清这一拍是「要读的多」还是「要写的多」，渲染成给 agent 的取读策略提示。
             ★ 为什么要有它：读重的环节最容易一次性把上游大文件全量读进来，
               而本机 8091 的总上下文只有 26K（--dflash-max-ctx），一次全量读就撞顶。
               同时它给「将来按形态接 fastpath（--fastpath-max-tokens）」留了显式依据。
    tree     仅 form=tree 时非空
    """
    n: int
    name: str
    form: str
    covers: List[int] = field(default_factory=list)
    prompt: str = ""
    artifact: str = ""
    gate: Optional[str] = None
    l3: List[str] = field(default_factory=list)
    inputs: List[str] = field(default_factory=list)
    io: str = ""
    tree: Optional[TreeBinding] = None

    @property
    def is_tree(self) -> bool:
        return self.form == FORM_TREE

    def prompt_path(self, root: Path) -> Path:
        """prompt 正文的相对引用 -> 绝对路径。"""
        return (Path(root) / self.prompt).resolve()

    @classmethod
    def from_dict(cls, raw: Any, idx: int) -> "StageSpec":
        where = f"stages[{idx}]"
        if not isinstance(raw, dict):
            raise DeclError(f"{where}: 每条 stage 必须是对象")
        # n
        n = raw.get("n")
        if isinstance(n, bool) or not isinstance(n, int):
            raise DeclError(f"{where}: 缺 n 或 n 不是整数（当前 {n!r}）")
        where = f"stages[{idx}] (n={n})"
        # name
        name = _require_str(raw, "name", where)
        # form ★ 唯一分派依据，必填
        form = raw.get("form")
        if form is None:
            raise DeclError(f"{where}: 缺 form（必须是 {'/'.join(FORMS)} 之一）")
        if form not in FORMS:
            raise DeclError(f"{where}: form={form!r} 非法，只能是 {'/'.join(FORMS)}")
        # covers
        covers = _opt_int_list(raw, "covers", where)
        if not covers:
            covers = [n]
        if n not in covers:
            raise DeclError(f"{where}: covers={covers} 必须包含本环节号 {n}")
        # prompt / artifact
        prompt = _require_str(raw, "prompt", where)
        artifact = _require_str(raw, "artifact", where)
        # gate（可选）
        gate = raw.get("gate")
        if gate is not None and (not isinstance(gate, str) or not gate.strip()):
            raise DeclError(f"{where}: gate 必须是非空字符串或 null")
        # l3
        l3 = _opt_str_list(raw, "l3", where)
        # inputs（可选）：本环节要读的上游材料 glob（★★ 2026-10-17 新增）
        #   修的是「node 环节之间完全没有材料传递」：此前只有 form=tree 有 input_globs，
        #   0/1/2/8/9/10 全拿不到上游产物，L2「已有材料」永远是空壳，
        #   agent 只能自己 ls/cat 满目录找上下文（实测每拍 11–16 次工具调用全耗在这）。
        inputs = _opt_str_list(raw, "inputs", where)
        # io（可选）：只接受三个已知值，拼错的当场报错，不静默当默认
        io = raw.get("io", "") or ""
        if not isinstance(io, str):
            raise DeclError(f"{where}: io 必须是字符串（read-heavy / write-heavy / balanced）")
        if io and io not in IO_PROFILES:
            raise DeclError(f"{where}: io={io!r} 非法，只能是 {' / '.join(IO_PROFILES)}")
        # tree ★ 仅 form=tree 时必填；form=node 时不许出现
        tree_raw = raw.get("tree")
        if form == FORM_TREE:
            if tree_raw is None:
                raise DeclError(
                    f"{where}: form=tree 但缺 tree 子对象"
                    f"（executor/argv/run_dir/produces…）")
            tree = TreeBinding.from_dict(tree_raw, where)
        else:
            if tree_raw is not None:
                raise DeclError(f"{where}: form=node 不该有 tree 子对象（改 form 才改形态）")
            tree = None
        return cls(n=n, name=name, form=form, covers=covers, prompt=prompt,
                   artifact=artifact, gate=gate, l3=l3, inputs=inputs, io=io, tree=tree)


def _stage_to_raw(s: StageSpec) -> Dict[str, Any]:
    """把一个 :class:`StageSpec` 还原成 :meth:`Decl.from_dict` 能吃的原始 dict。

    ★ 与 :meth:`StageSpec.from_dict` / :meth:`TreeBinding.from_dict` **严格互逆**，
      只用于「逐单覆盖重建」（:meth:`Decl.without`），保证重建后校验口径一致。
    """
    d: Dict[str, Any] = {
        "n": s.n, "name": s.name, "form": s.form, "covers": list(s.covers),
        "prompt": s.prompt, "artifact": s.artifact, "l3": list(s.l3),
    }
    if s.inputs:
        d["inputs"] = list(s.inputs)
    if s.io:
        d["io"] = s.io
    if s.gate is not None:
        d["gate"] = s.gate
    if s.tree is not None:
        t: Dict[str, Any] = {
            "executor": s.tree.executor, "argv": list(s.tree.argv),
            "run_dir": s.tree.run_dir, "produces": s.tree.produces,
        }
        if s.tree.argv_if_frame:
            t["argv_if_frame"] = list(s.tree.argv_if_frame)
        if s.tree.input_globs:
            t["input_globs"] = list(s.tree.input_globs)
        if s.tree.frame_globs:
            t["frame_globs"] = list(s.tree.frame_globs)
        if s.tree.pending:
            t["pending"] = s.tree.pending
        d["tree"] = t
    return d


@dataclass
class Decl:
    """整张 stages.yaml 的只读模型。"""
    version: int
    stages: List[StageSpec]
    delivery: List[int] = field(default_factory=list)
    meta: Dict[str, Any] = field(default_factory=dict)
    source: Optional[Path] = None

    # ---- 查询 ----
    @property
    def domain(self) -> List[int]:
        """环节域（升序）：stages 的 n，去重排序。"""
        return sorted({s.n for s in self.stages})

    @property
    def main_domain(self) -> List[int]:
        """主推进域的环节号（排除 delivery）。"""
        d = set(self.delivery)
        return [n for n in self.domain if n not in d]

    def get(self, n: int) -> StageSpec:
        for s in self.stages:
            if s.n == n:
                return s
        raise KeyError(f"环节 {n} 不在 stages.yaml 里")

    def covers_map(self) -> Dict[int, int]:
        """原始环节号 -> 吸收它的 stage.n（展开 covers，校验不重复）。"""
        m: Dict[int, int] = {}
        for s in self.stages:
            for c in s.covers:
                if c in m:
                    raise DeclError(
                        f"环节号 {c} 被多条 stage 重复 covers（{m[c]} 与 {s.n}）")
                m[c] = s.n
        return m

    # ---- 逐单覆盖（per-req override）----
    def without(self, skip: Iterable[int]) -> "Decl":
        """返回**去掉指定环节号**的新 :class:`Decl`（不改本对象、不改真源文件）。

        ★ 用途：per-req 覆盖（见 ``orch.req``）。例如 ``EXPLORE_ENTRY_SOP=off``
          ⇒ 去掉 ``-1`` 入口 SOP 环节。被去掉的环节：不进 ``stages``、从 ``delivery``
          一并剔除；其 ``covers`` 随之消失（covers 唯一性由重建时重新校验）。

        重建仍走 :meth:`from_dict`，故**结构与校验与加载真源完全同一口径**。
        """
        sk = {int(x) for x in skip}
        raw = {
            "version": self.version,
            "delivery": [d for d in self.delivery if d not in sk],
            "stages": [_stage_to_raw(s) for s in self.stages if s.n not in sk],
            "meta": dict(self.meta),
        }
        return Decl.from_dict(raw, source=self.source)

    # ---- 加载 / 校验 ----
    @classmethod
    def load(cls, path: Any) -> "Decl":
        p = Path(path).expanduser().resolve()
        if not p.exists():
            raise DeclError(f"stages.yaml 不存在：{p}")
        try:
            raw = yaml.safe_load(p.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise DeclError(f"YAML 解析失败：{exc}") from exc
        return cls.from_dict(raw, source=p)

    @classmethod
    def from_dict(cls, raw: Any, source: Optional[Path] = None) -> "Decl":
        if not isinstance(raw, dict):
            raise DeclError("顶层必须是对象（version / delivery / stages）")
        version = raw.get("version")
        if isinstance(version, bool) or not isinstance(version, int):
            raise DeclError("缺 version 或 version 不是整数")
        stages_raw = raw.get("stages")
        if not isinstance(stages_raw, list) or not stages_raw:
            raise DeclError("stages 必须是非空数组")
        stages = [StageSpec.from_dict(s, i) for i, s in enumerate(stages_raw)]
        seen: Dict[int, StageSpec] = {}
        for s in stages:
            if s.n in seen:
                raise DeclError(f"环节号 {s.n} 出现两次")
            seen[s.n] = s
        delivery = _opt_int_list(raw, "delivery", "top")
        for d in delivery:
            if d not in seen:
                raise DeclError(f"delivery 里的环节 {d} 不在 stages 里")
        d = cls(version=version, stages=stages, delivery=delivery,
                meta=dict(raw.get("meta") or {}), source=source)
        d.covers_map()  # 触发重复 covers 校验
        return d

    # ---- 人读摘要 ----
    def summary_lines(self) -> List[str]:
        lines: List[str] = []
        lines.append(f"source    = {self.source}")
        lines.append(f"version   = {self.version}")
        lines.append(f"环节域     = {self.domain}")
        lines.append(f"主推进域   = {self.main_domain}")
        lines.append(f"delivery  = {self.delivery}")
        lines.append("")
        lines.append(f"{'n':>3}  {'form':<5}  {'covers':<16}  {'gate':<13}  name")
        for s in self.stages:
            lines.append(f"{s.n:>3}  {s.form:<5}  {str(s.covers):<16}  "
                         f"{str(s.gate if s.gate is not None else '-'):<13}  {s.name}")
        lines.append("")
        cm = self.covers_map()
        lines.append("covers 展开：" + ", ".join(f"{k}->{v}" for k, v in sorted(cm.items())))
        return lines


def main(argv: Optional[List[str]] = None) -> int:
    """`python3 -m orch.decl <stages.yaml>`：打印环节域与每环节 form/covers。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("用法：python3 -m orch.decl <stages.yaml>", file=sys.stderr)
        return 2
    try:
        decl = Decl.load(args[0])
    except DeclError as exc:
        print(f"decl 校验失败：{exc}", file=sys.stderr)
        return 2
    print("\n".join(decl.summary_lines()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
