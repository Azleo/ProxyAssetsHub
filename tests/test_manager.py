# tests/test_manager.py

# 测试对象：core/manager.py 的写入分发逻辑
#
# 重点验证"同一客户端目录下文件名必须唯一"这条规则：
# 第二个规则集想写同名文件时，应该被拒绝，而不是互相覆盖。
#
# 运行方式（在项目根目录）：
#   python -m unittest discover -s tests -v

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import core.manager as manager_module
from core.logger import Logger
from core.manager import Manager


class FakeFormatter:
    """测试用的假翻译器：一个规则集输出一个文件。"""

    @staticmethod
    def format_rules(rules, collection, policy="Default", header_lines=None):
        return [
            {
                "dir": "Fake",
                "filename": f"{collection}.list",
                "content": list(rules),
                "rule_count": len(rules),
                "header": True,
                "comment": "#",
            }
        ]


class TestJudge(unittest.TestCase):
    """任务状态判定：失败要能传出去，别把"没产出"或"没写成"报成成功。"""

    @staticmethod
    def record(ok_src=1, n_src=1, out=10):
        return {"ok_src": ok_src, "n_src": n_src, "out": out}

    @staticmethod
    def written(files=1, ok=True):
        """构造一条写盘结果，字段与 manager 内部约定一致。"""
        return {"ok": ok, "files": files}

    def test_all_good_is_success(self):
        state, _ = Manager._judge(self.record(), [self.written()])
        self.assertEqual(state, "成功")

    def test_no_source_succeeded_is_failure(self):
        state, _ = Manager._judge(self.record(ok_src=0, out=0), [])
        self.assertEqual(state, "失败")

    def test_zero_output_is_failure(self):
        """下载成功但一条规则都没剩下：不应写入文件，且必须判失败。"""
        state, _ = Manager._judge(self.record(out=0), [])
        self.assertEqual(state, "失败")

    def test_empty_output_flag_is_failure(self):
        """清洗后一条不剩（已跳过写入）：判失败。"""
        record = self.record(out=0)
        record["empty_output"] = True
        state, _ = Manager._judge(record, [])
        self.assertEqual(state, "失败")

    def test_partial_sources_is_warning(self):
        state, _ = Manager._judge(self.record(ok_src=1, n_src=2), [self.written()])
        self.assertEqual(state, "警告")

    def test_one_format_write_failure_is_warning(self):
        """多格式里一个成功一个失败：产物还在，记警告。"""
        state, _ = Manager._judge(
            self.record(), [self.written(), self.written(files=0, ok=False)]
        )
        self.assertEqual(state, "警告")

    def test_no_file_written_is_failure(self):
        """有规则但一个文件都没写成：产物没更新，判失败。"""
        state, _ = Manager._judge(
            self.record(), [self.written(files=0, ok=False)]
        )
        self.assertEqual(state, "失败")

    def test_no_output_format_is_warning(self):
        """没写输出格式是配置问题，不是源出错，不该记失败。"""
        record = self.record(ok_src=0, out=0)
        record["no_format"] = True
        state, _ = Manager._judge(record, [])
        self.assertEqual(state, "警告")

    def test_crashed_task_is_failure(self):
        """任务中途抛异常必须判失败，不能因为"无产出"只报警告。

        警告的退出码是 0：CI 绿着、产物少一份，不点开日志根本看不出来。
        """
        record = self.record()
        record["crashed"] = True
        state, _ = Manager._judge(record, [self.written()])
        self.assertEqual(state, "失败")


class TestOutputConflict(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)

        manager_module.AVAILABLE_FORMATTERS["rule"]["fake"] = FakeFormatter
        manager_module.AVAILABLE_FORMATTERS["rewrite"]["fake"] = FakeFormatter
        self.mgr = Manager(level=1, project_root=self._tmp.name)

    def tearDown(self):
        manager_module.AVAILABLE_FORMATTERS["rule"].pop("fake", None)
        manager_module.AVAILABLE_FORMATTERS["rewrite"].pop("fake", None)
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    @staticmethod
    def make_cfg(name, collection):
        return {"name": name, "collection": collection, "__sub_path__": ""}

    def dispatch(self, cfg, category="rule"):
        """调用一次写入分发；日志输出被吞掉，避免污染测试输出。"""
        with redirect_stdout(io.StringIO()):
            return self.mgr._dispatch_write(cfg, ["DOMAIN,a.com"], "fake", {}, category)

    def test_first_write_is_ok(self):
        row = self.dispatch(self.make_cfg("A规则集", "Same"))
        self.assertTrue(row["ok"])
        self.assertEqual(row["files"], 1)

    def test_second_write_with_same_filename_is_blocked(self):
        self.dispatch(self.make_cfg("A规则集", "Same"))
        row = self.dispatch(self.make_cfg("B规则集", "Same"))

        self.assertFalse(row["ok"])
        self.assertEqual(row["files"], 0, "冲突时不应该写文件")
        self.assertIn("文件名冲突", row["error"])
        self.assertIn("A规则集", row["error"], "错误里要能看出是谁占用了这个名字")

    def test_same_name_in_different_phase_is_not_conflict(self):
        """rule 和 rewrite 是两个输出根目录，同名文件互不影响。"""
        self.dispatch(self.make_cfg("A规则集", "Same"), category="rule")
        row = self.dispatch(self.make_cfg("B规则集", "Same"), category="rewrite")

        self.assertTrue(row["ok"], "不同阶段同名文件不该判冲突")
        self.assertEqual(row["files"], 1)

    def test_different_ident_has_no_conflict(self):
        self.dispatch(self.make_cfg("A规则集", "A"))
        row = self.dispatch(self.make_cfg("B规则集", "B"))

        self.assertTrue(row["ok"])
        self.assertEqual(row["files"], 1)

    def test_same_filename_in_different_subdir_is_not_conflict(self):
        """不同子目录下的同名文件互不影响，不能误判成冲突。"""
        cfg_a = {**self.make_cfg("A规则集", "Same"), "__sub_path__": "AI"}
        cfg_b = {**self.make_cfg("B规则集", "Same"), "__sub_path__": "Block"}

        row_a = self.dispatch(cfg_a)
        row_b = self.dispatch(cfg_b)

        self.assertTrue(row_a["ok"])
        self.assertTrue(row_b["ok"], "不同子目录下的同名文件不该判冲突")
        for sub in ("AI", "Block"):
            path = os.path.join("rule", "Fake", sub, "Same.list")
            self.assertTrue(os.path.exists(path), f"{path} 应该被写出来")


class TestRunTaskFlow(unittest.TestCase):
    """
    跑通一个任务的完整骨架：下载 -> 解析 -> 转换 -> 写入 -> 判定。

    这些场景在真实数据里很难凑齐（比如"所有源同时失败"要看运气），
    用假的下载器和处理器来构造，毫秒级就能把四种结局都验证一遍。
    这正是单元测试相对"跑一次真实程序"的价值所在。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)

        manager_module.AVAILABLE_FORMATTERS["rule"]["fake"] = FakeFormatter
        self.mgr = Manager(level=1, project_root=self._tmp.name)

    def tearDown(self):
        manager_module.AVAILABLE_FORMATTERS["rule"].pop("fake", None)
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    @staticmethod
    def make_cfg(with_formats=True):
        cfg = {
            "name": "测试规则集",
            "collection": "Test",
            "__sub_path__": "",
            "sources": ["https://x/1.list", "https://x/2.list"],
            "formats_data": {"fake": {"policy": "Test", "header_lines": []}},
        }
        if not with_formats:
            cfg["formats_data"] = {}
        return cfg

    @staticmethod
    def stats(total):
        """处理器返回的统计，字段和真实处理器保持一致。"""
        return {
            "source": total,
            "skip": 0,
            "drop": 0,
            "drop_detail": {},
            "drop_samples": {},
            "filtered": 0,
            "dup_src": 0,
            "dup_vip": 0,
            "vip": 0,
            "total": total,
        }

    @staticmethod
    def sources(*oks):
        """
        按顺序构造每个源的结果，参数就是每个源成功与否。

        配置里写了两个源，这里就必须给两条结果——数量对不上会被判成
        "部分源失败"，测试就测不到想测的东西了。
        """
        return [
            {
                "index": i + 1,
                "total": len(oks),
                "ok": ok,
                "lines": 10 if ok else 0,
                "url": f"https://x/{i + 1}.list",
                "error": None if ok else "Timeout",
                "scope": "测试规则集",
            }
            for i, ok in enumerate(oks)
        ]

    def run_task(self, download, cfg=None, processor=None, seen=None):
        """执行一次 _run_task，把处理器收到的原始行记在 seen 里。"""
        cfg = cfg or self.make_cfg()

        def default_processor(processor_cfg, raw):
            if seen is not None:
                seen.append(raw)
            return ["DOMAIN,a.com"], self.stats(1)

        with patch.object(
            manager_module, "download_sources", return_value=download
        ), redirect_stdout(io.StringIO()):
            return self.mgr._run_task("rule", cfg, processor or default_processor, 1, 1)

    def test_all_sources_ok_is_success(self):
        record = self.run_task(
            (["DOMAIN,a.com"], self.sources(True, True))
        )

        self.assertEqual(record["state"], "成功")
        self.assertEqual(record["ok_src"], 2)
        self.assertEqual(record["n_src"], 2)
        self.assertEqual(record["lines_in"], 20)
        self.assertEqual(record["out"], 1)

    def test_partial_source_failure_is_warning(self):
        """一个源挂了但还有数据：能用，但不完整，记警告。"""
        record = self.run_task(
            (["DOMAIN,a.com"], self.sources(True, False))
        )

        self.assertEqual(record["state"], "警告")
        self.assertEqual(record["ok_src"], 1)

    def test_no_data_stops_before_parsing(self):
        """一个源都没成功，解析阶段不该被调用——没有原料就别开工。"""
        seen = []
        record = self.run_task(([], self.sources(False, False)), seen=seen)

        self.assertEqual(record["state"], "失败")
        self.assertEqual(seen, [])
        self.assertEqual(record["out"], 0)

    def test_no_format_skips_download(self):
        """配置里没写输出格式，连下载都不该发生。"""
        with patch.object(
            manager_module, "download_sources"
        ) as mock_download, redirect_stdout(io.StringIO()):
            record = self.mgr._run_task(
                "rule", self.make_cfg(with_formats=False), lambda c, r: ([], {}), 1, 1
            )

        mock_download.assert_not_called()
        self.assertEqual(record["state"], "警告", "没格式是配置问题，不是源失败")

    def test_empty_output_skips_write_and_fails(self):
        """清洗后一条不剩：不写文件（避免空文件覆盖旧产物），并判失败。"""

        def empty_processor(processor_cfg, raw):
            return [], self.stats(0)

        target = os.path.join(self._tmp.name, "rule", "Fake", "Test.list")
        os.makedirs(os.path.dirname(target))
        with open(target, "w", encoding="utf-8") as f:
            f.write("# 上一版正常产物\n")

        record = self.run_task(
            (["DOMAIN,a.com"], self.sources(True, True)), processor=empty_processor
        )

        self.assertEqual(record["state"], "失败")
        self.assertTrue(record.get("empty_output"))
        # 旧文件必须原封不动，不能被空文件覆盖
        with open(target, encoding="utf-8") as f:
            self.assertEqual(f.read(), "# 上一版正常产物\n")

    def test_processor_exception_is_failure(self):
        """处理器抛异常时任务记失败，但不能把整批拖垮。

        异常必须判失败：记成"警告"的话退出码是 0，CI 绿着，
        而实际产物已经缺了一份——不点开日志根本发现不了。
        """

        def broken_processor(processor_cfg, raw):
            raise ValueError("处理炸了")

        record = self.run_task(
            (["DOMAIN,a.com"], self.sources(True, True)), processor=broken_processor
        )

        self.assertEqual(record["out"], 0)
        self.assertEqual(record["state"], "失败")


class TestLoadErrors(unittest.TestCase):
    """配置加载出错要能被入口程序看到。

    坏掉的配置不会生成任务，records 里看不到它；只看 records 的话
    剩下任务全成功就会返回 0，坏配置的旧产物留在仓库里没人知道。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        # 真实仓库里 configs/rewrite 是存在的（占位目录），这里也建出来，
        # 否则 rewrite 阶段会报"配置目录不存在"，测试就测不到想测的东西了。
        os.makedirs(os.path.join("configs", "rule"))
        os.makedirs(os.path.join("configs", "rewrite"))

        manager_module.AVAILABLE_FORMATTERS["rule"]["fake"] = FakeFormatter
        self.mgr = Manager(level=1, project_root=self._tmp.name)

    def tearDown(self):
        manager_module.AVAILABLE_FORMATTERS["rule"].pop("fake", None)
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def write_config(self, filename, content):
        with open(os.path.join("configs", "rule", filename), "w", encoding="utf-8") as f:
            f.write(content)

    def run_manager(self):
        fake = (
            ["DOMAIN,a.com"],
            [
                {
                    "index": 1,
                    "total": 1,
                    "url": "https://x/1",
                    "ok": True,
                    "lines": 1,
                    "error": None,
                    "scope": "G",
                }
            ],
        )
        with patch.object(
            manager_module, "download_sources", return_value=fake
        ), redirect_stdout(io.StringIO()):
            return self.mgr.run()

    def test_broken_config_counts_as_load_error(self):
        self.write_config("good.yaml", "name: G\nformats: ['fake']\nsources: ['https://x/1']\n")
        self.write_config("bad.yaml", "name: [坏掉的 yaml\n")

        records = self.run_manager()

        self.assertEqual(len(records), 1, "坏配置不生成任务")
        self.assertEqual(self.mgr.load_errors, 1, "坏配置必须计入 load_errors")

    def test_healthy_configs_have_no_load_error(self):
        self.write_config("good.yaml", "name: G\nformats: ['fake']\nsources: ['https://x/1']\n")

        self.run_manager()

        self.assertEqual(self.mgr.load_errors, 0)

    def test_repeated_run_does_not_accumulate_problems(self):
        """run() 可以重复调用，问题清单不能一轮一轮累积。"""
        self.write_config("bad.yaml", "name: [坏掉的 yaml\n")
        fake = (["DOMAIN,a.com"], [])

        with patch.object(
            manager_module, "download_sources", return_value=fake
        ), redirect_stdout(io.StringIO()):
            self.mgr.run()
            first = len(Logger._problems)
            self.mgr.run()
            second = len(Logger._problems)

        self.assertEqual(first, second)

class _BrokenFormatter:
    """模拟第二个格式转换时抛异常。"""

    @staticmethod
    def format_rules(*args, **kwargs):
        raise ValueError("第二个格式炸了")


def _one_rule_processor(processor_cfg, raw):
    return ["DOMAIN,a.com"], {
        "source": len(raw),
        "skip": 0,
        "drop": 0,
        "drop_detail": {},
        "drop_samples": {},
        "filtered": 0,
        "dup_src": 0,
        "dup_vip": 0,
        "vip": 0,
        "total": 1,
    }


class TestPartialFormat(unittest.TestCase):
    """某个格式中途抛异常时，前面已写成功的产物仍要登记进 record。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        manager_module.AVAILABLE_FORMATTERS["rule"]["fake"] = FakeFormatter
        manager_module.AVAILABLE_FORMATTERS["rule"]["broken"] = _BrokenFormatter
        self.mgr = Manager(level=1, project_root=self._tmp.name)

    def tearDown(self):
        manager_module.AVAILABLE_FORMATTERS["rule"].pop("fake", None)
        manager_module.AVAILABLE_FORMATTERS["rule"].pop("broken", None)
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def test_first_format_artifact_is_kept(self):
        cfg = {
            "name": "测试规则集",
            "collection": "Test",
            "__sub_path__": "",
            "sources": ["https://x/1.list"],
            "formats_data": {
                "fake": {"policy": "Test", "header_lines": []},
                "broken": {"policy": "Test", "header_lines": []},
            },
        }
        fake_download = (
            ["DOMAIN,a.com"],
            [
                {
                    "index": 1,
                    "total": 1,
                    "url": "https://x/1.list",
                    "ok": True,
                    "lines": 1,
                    "error": None,
                    "scope": "测试规则集",
                }
            ],
        )

        with patch.object(
            manager_module, "download_sources", return_value=fake_download
        ), redirect_stdout(io.StringIO()):
            record = self.mgr._run_task("rule", cfg, _one_rule_processor, 1, 1)

        self.assertEqual(record["state"], "失败")
        self.assertEqual(len(record["formats"]), 1, "第一个格式的产物要登记进 record")


class TestNoFormatter(unittest.TestCase):
    """配置了没有实现的格式：这块规则一条都没产出，丢弃数要如实记。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        self.mgr = Manager(level=1, project_root=self._tmp.name)

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def test_missing_formatter_counts_all_as_dropped(self):
        cfg = {
            "name": "X",
            "collection": "X",
            "__sub_path__": "",
            "formats_data": {"nosuchfmt": {}},
        }

        with redirect_stdout(io.StringIO()):
            row = self.mgr._dispatch_write(
                cfg, ["DOMAIN,a.com", "DOMAIN,b.com"], "nosuchfmt", {}, "rule"
            )

        self.assertFalse(row["ok"])
        self.assertEqual(row["dropped"], 2)


class TestProjectRoot(unittest.TestCase):
    def test_default_project_root_is_repository_root(self):
        """默认用仓库根而不是当前目录：从别处启动也能找到 configs。"""
        import pathlib

        mgr = Manager()
        self.assertTrue((pathlib.Path(mgr.project_root) / "configs" / "rule").is_dir())

class TestEndToEndSuccess(unittest.TestCase):
    """完整成功路径：真实 processor + 真实 formatter + 临时目录。

    之前的流程测试要么用假 processor、要么用假 formatter，跳过了真实转换
    和 README 生成，导致 _write_reports 写盘成功的路径一直没被覆盖。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        os.makedirs(os.path.join("configs", "rule"))
        os.makedirs(os.path.join("configs", "rewrite"))
        with open(
            os.path.join("configs", "rule", "Demo.yaml"), "w", encoding="utf-8"
        ) as f:
            f.write(
                "name: Demo\nformats: ['quantumultx']\nsources: ['https://x/1.list']\n"
            )
        self.mgr = Manager(level=1, project_root=self._tmp.name)

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def test_full_run_writes_rules_and_readme(self):
        fake_download = (
            ["HOST,a.com", "HOST-SUFFIX,b.com", "# 注释", ""],
            [
                {
                    "index": 1,
                    "total": 1,
                    "url": "https://x/1.list",
                    "ok": True,
                    "lines": 4,
                    "error": None,
                    "scope": "Demo",
                }
            ],
        )

        with patch.object(
            manager_module, "download_sources", return_value=fake_download
        ), redirect_stdout(io.StringIO()):
            records = self.mgr.run()

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["state"], "成功")

        rule_path = os.path.join(self._tmp.name, "rule", "QuantumultX", "Demo.list")
        readme_path = os.path.join(self._tmp.name, "rule", "QuantumultX", "README.md")
        self.assertTrue(os.path.exists(rule_path), "规则文件要写出来")
        self.assertTrue(os.path.exists(readme_path), "README 要写出来")

        with open(rule_path, encoding="utf-8") as f:
            rules = f.read()
        self.assertIn("HOST,a.com,Demo", rules)
        self.assertIn("HOST-SUFFIX,b.com,Demo", rules)

        with open(readme_path, encoding="utf-8") as f:
            readme = f.read()
        self.assertIn("Demo", readme)
        self.assertIn("- 更新时间：", readme, "README 要写更新时间")
        self.assertIn("rule/QuantumultX/Demo.list", readme)

class TestStaleArtifacts(unittest.TestCase):
    """配置移除后留下的旧产物要提示，但不能误报、不能删除。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        self.mgr = Manager(level=1, project_root=self._tmp.name)
        # 本次运行有 quantumultx 任务；产物目录下的其他格式才会被判"停用"
        self.mgr.records = [{"requested_formats": ["quantumultx"]}]
        self.out_dir = os.path.join(self._tmp.name, "rule", "QuantumultX")
        os.makedirs(self.out_dir)

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def write_artifact(self, name):
        path = os.path.join(self.out_dir, f"{name}.list")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"# NAME: {name}\nDOMAIN,a.com,Test\n")
        return path

    def collect(self, loaded_names):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.mgr._warn_stale_artifacts(loaded_names)
        return buf.getvalue()

    def test_removed_config_is_reported(self):
        path = self.write_artifact("旧规则集")
        self.assertTrue(os.path.exists(path), "提示不能顺手删掉文件")
        output = self.collect({"当前规则集"})
        self.assertIn("旧规则集.list", output)
        self.assertIn("1 个未配置的旧产物", output)

    def test_configured_artifact_is_not_reported(self):
        self.write_artifact("当前规则集")
        self.assertEqual(self.collect({"当前规则集"}), "")

    def test_disabled_format_is_reported(self):
        """格式被停用后，旧产物也要提示，不能只看 NAME。"""
        self.write_artifact("当前规则集")
        self.mgr.records = [{"requested_formats": ["loon"]}]
        output = self.collect({"当前规则集"})
        self.assertIn("当前规则集.list", output)

    def test_readme_and_headerless_files_are_ignored(self):
        with open(os.path.join(self.out_dir, "README.md"), "w", encoding="utf-8") as f:
            f.write("# README\n")
        with open(os.path.join(self.out_dir, "unknown.list"), "w", encoding="utf-8") as f:
            f.write("DOMAIN,a.com\n")
        self.assertEqual(self.collect({"当前规则集"}), "")

    def test_undecodable_and_hidden_files_are_ignored(self):
        """二进制或隐藏文件（如 .DS_Store）读不懂时只跳过，不能让整次运行崩掉。"""
        with open(os.path.join(self.out_dir, "binary.list"), "wb") as f:
            f.write(b"\x80\x81\x82")
        with open(os.path.join(self.out_dir, ".DS_Store"), "wb") as f:
            f.write(b"\x80\x81")
        self.assertEqual(self.collect({"当前规则集"}), "")


class TestWriteFailureReporting(unittest.TestCase):
    """同一个失败只上报一次，且不能把缺翻译器误报成写入失败。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        self.mgr = Manager(level=1, project_root=self._tmp.name)
        Logger.init(1)

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def test_missing_formatter_reported_once(self):
        cfg = {
            "name": "X",
            "collection": "X",
            "__sub_path__": "",
            "formats_data": {"nosuchfmt": {}},
        }
        row = self.mgr._dispatch_write(cfg, ["DOMAIN,a.com"], "nosuchfmt", {}, "rule")
        with redirect_stdout(io.StringIO()):
            Logger.write_summary([{**row, "scope": "X"}], 0.0)

        self.assertEqual(len(Logger._problems), 1, "同一个失败不应该报两次")
        self.assertIn("没有对应翻译器", Logger._problems[0][1])
        self.assertNotIn("写入失败", Logger._problems[0][1])


if __name__ == "__main__":
    unittest.main()
