# tests/test_project.py

# 测试对象：仓库整体契约 + 入口退出码
#
# 1. 真实 configs/ 能被加载：模板改坏、文件挪位置、默认值失配都能立刻发现，
#    而不是等 GitHub Actions 跑一次才知道。
# 2. main.py 的退出码语义：CI 靠它判断成败，语义不能悄悄改变。

import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import main as main_module
from core.loader import load_all_configs

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestRealConfigs(unittest.TestCase):
    """用仓库里真实的配置跑一遍加载。"""

    def test_rule_configs_load_without_errors(self):
        configs, problems = load_all_configs("rule", str(ROOT))

        errors = [p for p in problems if p["level"] == "error"]
        self.assertEqual(errors, [], f"真实配置加载出现错误：{errors}")

        # 配置数量经常变（测试阶段只留 1~2 个），所以和磁盘上的文件数比对，
        # 不写死数字：每个 .yaml 要么加载成功，要么被显式 disabled。
        yaml_files = list((ROOT / "configs" / "rule").rglob("*.yaml"))
        disabled = [p for p in problems if p["code"] == "CONFIG_DISABLED"]
        self.assertEqual(
            len(configs) + len(disabled),
            len(yaml_files),
            "configs/rule 下的每个 .yaml 都应该被加载或被显式禁用",
        )

    def test_all_configs_request_known_formats(self):
        """配置里请求的每个格式都要有对应翻译器，否则任务只会产出半份。"""
        from core.manager import AVAILABLE_FORMATTERS

        configs, _ = load_all_configs("rule", str(ROOT))

        for cfg in configs:
            for fmt in cfg["formats_data"]:
                self.assertIn(
                    fmt,
                    AVAILABLE_FORMATTERS["rule"],
                    f"{cfg['collection']} 请求了没有实现的格式 {fmt}",
                )


class TestMainExitCode(unittest.TestCase):
    """入口退出码：全成功 0，有失败 / 有加载错误 / 没跑任务 都是 1。"""

    def run_main(self, records, load_errors=0):
        fake_manager = SimpleNamespace(run=lambda: records, load_errors=load_errors)
        with patch.object(main_module, "Manager", return_value=fake_manager), patch.object(
            sys, "argv", ["main.py"]
        ):
            return main_module.main()

    def test_all_success_is_zero(self):
        self.assertEqual(self.run_main([{"state": "成功"}]), 0)

    def test_any_failure_is_one(self):
        self.assertEqual(self.run_main([{"state": "成功"}, {"state": "失败"}]), 1)

    def test_no_task_is_one(self):
        """一个任务都没跑不等于成功，否则配置目录丢失也会显示绿。"""
        self.assertEqual(self.run_main([]), 1)

    def test_load_error_is_one_even_if_tasks_succeeded(self):
        """坏配置不生成任务，但退出码必须非 0，否则坏规则集的旧产物没人发现。"""
        self.assertEqual(self.run_main([{"state": "成功"}], load_errors=1), 1)


if __name__ == "__main__":
    unittest.main()
