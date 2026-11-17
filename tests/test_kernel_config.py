"""kernel.config 单测（role 表加载 / 校验 / effective / apply_overrides）。"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts import roles as kconfig  # noqa: E402
from design_system.infrastructure.config.roles_loader import load_roles

ROLE_YAML = ROOT / "config" / "roles.yaml"


class TestConfigValid(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_roles(ROLE_YAML)
        self.raw = yaml.safe_load(ROLE_YAML.read_text(encoding="utf-8"))

    def test_六个内置role齐全(self) -> None:
        for name in kconfig.REQUIRED_ROLES:
            self.assertIn(name, self.cfg.roles)
        self.assertEqual(len(self.cfg.roles), 6)

    def test_每role_11旋钮齐全(self) -> None:
        self.assertEqual(len(kconfig.KNOBS), 11)
        for name in kconfig.REQUIRED_ROLES:
            r = self.cfg.get(name)
            for k in kconfig.KNOBS:
                self.assertIn(k, r.knobs, "role %s 缺旋钮 %s" % (name, k))

    def test_acts覆盖(self) -> None:
        for name in ("根", "规划", "决策"):
            self.assertEqual(tuple(self.cfg.get(name).acts), kconfig.ACT_ENUM)
        for name in ("执行", "调研", "审计"):
            self.assertEqual(self.cfg.get(name).acts, ())

    def test_effective由act覆盖(self) -> None:
        self.assertEqual(self.cfg.effective("根", "spawn")["thinking"], "none")
        self.assertEqual(self.cfg.effective("根", "plan")["thinking"], "medium")
        self.assertEqual(self.cfg.effective("根", "spawn")["ctx_budget"], 32000)
        self.assertEqual(self.cfg.effective("根", "plan")["ctx_budget"], 48000)
        self.assertEqual(self.cfg.effective("规划", "merge")["ctx_budget"], 40000)

    def test_叶子无act(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            self.cfg.effective("执行", "plan")

    def test_未知role报错(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            self.cfg.get("不存在")

    def test_apply_overrides放宽预算(self) -> None:
        knobs = self.cfg.apply_overrides("执行", {"out_budget": 4000})
        self.assertEqual(knobs["out_budget"], 4000)

    def test_apply_overrides不许放宽能力(self) -> None:
        for bad in ("thinking", "may_spawn", "max_rounds", "role_prompt"):
            with self.assertRaises(kconfig.ConfigError):
                self.cfg.apply_overrides("执行", {bad: "x"})


class TestConfigInvalid(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = yaml.safe_load(ROLE_YAML.read_text(encoding="utf-8"))

    def _cfg(self, mutate):
        obj = copy.deepcopy(self.raw)
        mutate(obj)
        return kconfig.Config.from_dict(obj)

    def test_缺旋钮(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            self._cfg(lambda o: o["roles"]["根"].pop("min_out_chars"))

    def test_值域外(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            self._cfg(lambda o: o["roles"]["执行"].update({"max_rounds": 999}))

    def test_acts缺项(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            self._cfg(lambda o: o["roles"]["根"].update({"acts": ["plan", "spawn"]}))

    def test_thinking非法值(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            self._cfg(lambda o: o["roles"]["执行"].update({"thinking": "high"}))

    def test_缺role(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            self._cfg(lambda o: o["roles"].pop("审计"))

    def test_min_ctx大于ctx(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            self._cfg(lambda o: o["roles"]["规划"].update({"min_ctx_tokens": 999999}))

    def test_文件不存在(self) -> None:
        with self.assertRaises(kconfig.ConfigError):
            load_roles(ROOT / "kernel" / "nope.yaml")


if __name__ == "__main__":
    unittest.main()
