"""kernel.judge 单测（judge 三键 + exit_class 五值）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from design_system.contracts import judge as kj  # noqa: E402


class TestJudgeKeys(unittest.TestCase):
    def test_三键(self) -> None:
        self.assertEqual(list(kj.JUDGE_KEYS), ["json_keys", "chars_min", "chars_max"])

    def test_json_keys通过(self) -> None:
        r = kj.judge('{"要点": ["a"]}', {"json_keys": ["要点"]})
        self.assertTrue(r.ok)
        self.assertEqual(r.exit_class, kj.EXIT_DONE)

    def test_json_keys缺键(self) -> None:
        r = kj.judge('{"other": 1}', {"json_keys": ["要点"]})
        self.assertFalse(r.ok)
        self.assertEqual(r.exit_class, kj.EXIT_SHAPE)

    def test_非JSON(self) -> None:
        self.assertEqual(kj.judge("不是 json", {"json_keys": ["x"]}).exit_class, kj.EXIT_SHAPE)

    def test_JSON不是对象(self) -> None:
        self.assertEqual(kj.judge("[1,2]", {"json_keys": ["x"]}).exit_class, kj.EXIT_SHAPE)

    def test_chars_min(self) -> None:
        self.assertEqual(kj.judge("abc", {"chars_min": 5}).exit_class, kj.EXIT_JUDGE)
        self.assertTrue(kj.judge("abcde", {"chars_min": 5}).ok)

    def test_chars_max(self) -> None:
        self.assertEqual(kj.judge("abcdef", {"chars_max": 3}).exit_class, kj.EXIT_JUDGE)

    def test_围栏剥壳后判(self) -> None:
        text = '```json\n{"要点": ["a"]}\n```'
        self.assertTrue(kj.judge(text, {"json_keys": ["要点"]}).ok)

    def test_自创judge键报错(self) -> None:
        with self.assertRaises(kj.JudgeError):
            kj.judge("x", {"chars_min": 1, "自创": 2})

    def test_chars_min类型错(self) -> None:
        with self.assertRaises(kj.JudgeError):
            kj.judge("x", {"chars_min": "5"})


class TestExitClasses(unittest.TestCase):
    def test_五值(self) -> None:
        self.assertEqual(
            list(kj.EXIT_CLASSES),
            ["完成", "判据不过", "形状不合", "超时", "环境"],
        )

    def test_五值全可达(self) -> None:
        self.assertEqual(kj.judge("x", {}).exit_class, kj.EXIT_DONE)
        self.assertEqual(kj.judge("x", {"chars_min": 9}).exit_class, kj.EXIT_JUDGE)
        self.assertEqual(kj.judge("x", {"json_keys": ["k"]}).exit_class, kj.EXIT_SHAPE)
        self.assertEqual(kj.exit_class_from_status("timeout"), kj.EXIT_TIMEOUT)
        self.assertEqual(kj.exit_class_from_status("env"), kj.EXIT_ENV)

    def test_status映射(self) -> None:
        self.assertEqual(kj.exit_class_from_status("ok"), kj.EXIT_DONE)
        self.assertEqual(kj.exit_class_from_status("rework"), kj.EXIT_JUDGE)
        self.assertEqual(kj.exit_class_from_status("abort"), kj.EXIT_SHAPE)
        self.assertEqual(kj.exit_class_from_status("unknown"), kj.EXIT_ENV)

    def test_mechanical便捷式(self) -> None:
        self.assertEqual(kj.mechanical("abc", {"chars_min": 2}), kj.EXIT_DONE)


if __name__ == "__main__":
    unittest.main()
