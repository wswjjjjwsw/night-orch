"""common.llaat —— LLAAT 资源层客户端（排队 / 并发闸 / 机械判据 / 依赖 / 窗口）。

铁律（架构文档 §S1 / §2.7）：
  * 一切模型调用经 LLAAT 转线性（排队 + 并发闸）；同一时刻至多一个 pi；
  * ★ 不直连 pi：本模块只跟 LLAAT 的 HTTP 面说话，绝不自己起 pi 进程；
  * LLAAT 是资源层，【不重写、不改其内部】（端点/协议沿用现状）。

对接的 LLAAT 现状接口（核对自 ~/mini/llaat/queue.py 2026-10-16）：
  GET  /health          -> 队列与模型现状（window_open / running / model_ok ...）
  GET  /stats           -> 账本汇总
  GET  /task/<id>       -> 单任务状态（404 = 没有）
  GET  /plan            -> 计划
  POST /submit          -> 提交任务，body 为 Task 请求（202 {id} / 400 {rejected}）
  POST /cancel/<id>     -> 撤销（未跑的任务）
  POST /update/<id>     -> 改主意（重排 / 前置）
默认端点：http://127.0.0.1:8903（可用环境变量 LLAAT_URL 覆盖）。

命令行（只读连通性自检，不提交、不起进程）：
    python3 -m common.llaat            # 探 LLAAT 现状
    python3 -m common.llaat --stats    # 附账本汇总
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

DEFAULT_BASE_URL = (os.environ.get("LLAAT_URL")
                    or os.environ.get("LLAAT_BASE_URL")
                    or "http://127.0.0.1:8903")

# 任务终态（queue.py Task.state 口径）
TERMINAL_STATES = frozenset({"done", "failed", "rejected"})


class LlaatError(RuntimeError):
    """LLAAT 交互失败（协议 / HTTP 异常）。"""


class LlaatUnreachable(LlaatError):
    """LLAAT 端点不可达（环境类，对应 exit_class=环境）。"""


class LlaatRejected(LlaatError):
    """LLAAT 在提交口拒收了任务（judge 不合规 / prompt 为空 / 超长…）。"""
    def __init__(self, why: str):
        self.why = why
        super().__init__(why)


@dataclass
class LlaatClient:
    """LLAAT HTTP 客户端。只读探测绝不改 LLAAT 任何状态。"""
    base_url: str = DEFAULT_BASE_URL
    timeout: float = 10.0
    src: str = "orch"  # 归属标记（写进 tags.src，便于 LLAAT 限权/统计）

    # ---------------------------------------------------------------- HTTP 底层
    def _url(self, path: str) -> str:
        return self.base_url.rstrip("/") + path

    def _request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None,
                 timeout: Optional[float] = None) -> Any:
        """发一次请求，@returns (status_code, obj)。网络不通 => LlaatUnreachable。"""
        url = self._url(path)
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url, data=data, method=method,
            headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as exc:   # 4xx/5xx：HTTP 层通，业务层错
            status, raw = exc.code, exc.read()
        except (urllib.error.URLError, OSError) as exc:   # 端点不可达
            raise LlaatUnreachable(f"LLAAT 不可达：{url}（{exc}）") from exc
        try:
            obj = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception as exc:  # noqa: BLE001
            raise LlaatError(f"LLAAT 回的不是 JSON：{raw[:200]!r}") from exc
        return status, obj

    # ---------------------------------------------------------------- 读（只读）
    def health(self) -> Dict[str, Any]:
        st, obj = self._request("GET", "/health")
        if st != 200:
            raise LlaatError(f"/health 异常：HTTP {st} {obj}")
        return obj

    def stats(self) -> Dict[str, Any]:
        st, obj = self._request("GET", "/stats")
        if st != 200:
            raise LlaatError(f"/stats 异常：HTTP {st} {obj}")
        return obj

    def plan(self) -> Dict[str, Any]:
        st, obj = self._request("GET", "/plan")
        if st != 200:
            raise LlaatError(f"/plan 异常：HTTP {st} {obj}")
        return obj

    def get(self, task_id: str) -> Optional[Dict[str, Any]]:
        if not task_id:
            raise LlaatError("task_id 不能为空")
        st, obj = self._request("GET", "/task/" + urllib.parse.quote(task_id))
        if st == 404:
            return None
        if st != 200:
            raise LlaatError(f"/task/{task_id} 异常：HTTP {st} {obj}")
        return obj

    # ---------------------------------------------------------------- 写（提交）
    def submit(self, req: Dict[str, Any]) -> str:
        """提交一个任务，@returns task_id。被拒收 => LlaatRejected。

        ★ tier 默认 ``instant``（2026-10-17 修；本方法是三个提交方法（submit /
        submit_text / submit_agent）的**唯一收口点**，故默认在此补一次即可）：
        ``~/mini/llaat/queue.py`` 的规则是「``tier`` 不填 ⇒ 按 ``priority`` 推：
        interactive ⇒ instant，其余 ⇒ night」；接纳闸为
        ``if not (tier == "instant" or admitted_in_window or window_open): 挂起``。
        本流水线要「即时执行、纯串行」（架构 §2），若不显式给 ``tier``，任务会掉进
        ``night``，**闭窗时一律挂起**（实测：``/plan`` 里任务全是 ``night``、``queued``
        单调增长、``running`` 恒 0）。故默认补 ``tier="instant"``；
        **调用方显式给了 ``tier`` 则不覆盖**（``setdefault``）。
        """
        if not isinstance(req, dict) or not req:
            raise LlaatError("submit 的 req 必须是非空对象")
        body = dict(req)
        tags = dict(body.get("tags") or {})
        tags.setdefault("src", self.src)
        body["tags"] = tags
        # ★ tier 默认 instant：闭窗时 night 会挂起；本流水线要即时执行。
        #   显式传入的 tier 不被覆盖。
        body.setdefault("tier", "instant")
        st, obj = self._request("POST", "/submit", body=body)
        if st == 400:
            raise LlaatRejected(str(obj.get("rejected") or "被 LLAAT 拒收"))
        if st not in (200, 201, 202):
            raise LlaatError(f"提交异常：HTTP {st} {obj}")
        tid = str(obj.get("id") or "")
        if not tid:
            raise LlaatError(f"提交成功但没回 id：{obj}")
        return tid

    def submit_text(self, prompt: str, judge: Dict[str, Any], **kw: Any) -> str:
        """提交 kind=text 任务（本地执行器做纯文本转换，判据机械）。

        ``tier`` 默认 ``instant``（由 :meth:`submit` 补；显式传入则不覆盖）。
        """
        req: Dict[str, Any] = {"prompt": prompt, "judge": judge, "kind": "text"}
        req.update(kw)
        return self.submit(req)

    def submit_agent(self, prompt: str, workdir: str, **kw: Any) -> str:
        """提交 kind=agent 任务（跑一次 agent 会话；判据=退出码 0 + 产物齐全）。

        ``tier`` 默认 ``instant``（由 :meth:`submit` 补；显式传入则不覆盖）。
        """
        req: Dict[str, Any] = {"prompt": prompt, "workdir": workdir,
                               "kind": "agent", "agent": kw.pop("agent", "pi")}
        req.update(kw)
        return self.submit(req)

    def cancel(self, task_id: str, src: Optional[str] = None) -> Dict[str, Any]:
        st, obj = self._request("POST", "/cancel/" + urllib.parse.quote(task_id),
                                body={"src": self.src if src is None else src})
        if st not in (200, 409):
            raise LlaatError(f"cancel 异常：HTTP {st} {obj}")
        return obj

    def update(self, task_id: str, req: Dict[str, Any],
               src: Optional[str] = None) -> Dict[str, Any]:
        body = dict(req)
        body["src"] = self.src if src is None else src
        st, obj = self._request("POST", "/update/" + urllib.parse.quote(task_id), body=body)
        if st not in (200, 409):
            raise LlaatError(f"update 异常：HTTP {st} {obj}")
        return obj

    # ---------------------------------------------------------------- 等待
    def wait(self, task_id: str, poll_interval: float = 2.0,
             timeout: float = 1800.0,
             on_poll: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        """轮询到任务进终态（done/failed/rejected）。超时 => LlaatError。"""
        deadline = time.monotonic() + float(timeout)
        last: Optional[Dict[str, Any]] = None
        while True:
            task = self.get(task_id)
            if task is None:
                raise LlaatError(f"任务 {task_id} 不见了（LLAAT 里查不到）")
            last = task
            if on_poll is not None:
                on_poll(task)
            if task.get("state") in TERMINAL_STATES:
                return task
            if time.monotonic() >= deadline:
                raise LlaatError(
                    f"等待任务 {task_id} 超时（{timeout}s，当前 state={task.get('state')}）")
            time.sleep(max(0.1, float(poll_interval)))

    # ----------------------------------------------------- 只读连通性自检（★）
    def self_check(self) -> Dict[str, Any]:
        """只读探测 LLAAT 现状：不打提交、不起任何进程、不改 LLAAT 一个字节。"""
        result: Dict[str, Any] = {"base_url": self.base_url}
        health = self.health()
        result["health"] = health
        result["reachable"] = bool(health.get("ok"))
        result["model_ok"] = bool(health.get("model_ok"))
        result["window_open"] = bool(health.get("window_open"))
        result["running"] = health.get("running")
        result["served_model"] = health.get("served_model")
        result["judge_kinds"] = list(health.get("judge_kinds") or [])
        # 只读探一条不存在的任务（验证 /task 面通，不改状态）
        probe_id = "llaat-selftest-nonexistent"
        try:
            result["task_probe_404"] = self.get(probe_id) is None
        except LlaatError as exc:  # 非致命：仅记录
            result["task_probe_404"] = False
            result["task_probe_error"] = str(exc)
        return result


def main(argv: Optional[List[str]] = None) -> int:
    """`python3 -m common.llaat [--stats]`：只读连通性自检。"""
    ap = argparse.ArgumentParser(description="LLAAT 只读连通性自检")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--stats", action="store_true", help="附 /stats 账本汇总")
    ap.add_argument("--json", action="store_true", help="以 JSON 打印")
    a = ap.parse_args(list(sys.argv[1:] if argv is None else argv))

    cli = LlaatClient(base_url=a.base_url)
    try:
        check = cli.self_check()
    except LlaatUnreachable as exc:
        print(f"LLAAT 连通性自检：不可达 —— {exc}", file=sys.stderr)
        return 3
    except LlaatError as exc:
        print(f"LLAAT 连通性自检：协议错 —— {exc}", file=sys.stderr)
        return 3

    if a.stats:
        try:
            check["stats"] = cli.stats()
        except LlaatError as exc:
            check["stats_error"] = str(exc)

    if a.json:
        print(json.dumps(check, ensure_ascii=False, indent=2))
        return 0

    h = check["health"]
    print(f"LLAAT 连通性自检（只读，不直连 pi）")
    print(f"  base_url       = {check['base_url']}")
    print(f"  reachable      = {check['reachable']}")
    print(f"  model_ok       = {check['model_ok']}")
    print(f"  served_model   = {check.get('served_model')}")
    print(f"  window_open    = {check['window_open']}  (night_window={h.get('night_window')})")
    print(f"  running        = {check['running']}  (serial={h.get('serial_running')} "
          f"parallel={h.get('parallel_running')})")
    print(f"  queued/pending = {h.get('queued')}/{h.get('pending')}")
    print(f"  workers        = {h.get('workers')}  total_max={h.get('total_max')}")
    print(f"  judge_kinds    = {check['judge_kinds']}")
    print(f"  /task 404 probe= {check.get('task_probe_404')}")
    if "stats" in check:
        s = check["stats"]
        print(f"  stats: finished={s.get('finished')} done={s.get('done')} "
              f"failed={s.get('failed')} mean_elapsed_s={s.get('mean_elapsed_s')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
