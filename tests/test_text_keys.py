# tests/test_text_keys.py

# 测试对象：文案键的一致性
#
# 代码里通过 _t() / Logger.msg() / _problem() 引用的文案键，
# 必须都能在 core/logger.py 的 TEXT 字典里找到。
# 否则要运行到那一步才会崩，而崩的往往正是报错路径——
# 本来要报告问题，结果自己先抛异常，真正的问题被掩盖。

import pathlib
import re
import unittest

from core.logger import TEXT

ROOT = pathlib.Path(__file__).resolve().parent.parent
CORE = ROOT / "core"
MAIN = ROOT / "main.py"

# 直接以字面量传入文案键的调用。
# 结尾要求是 ")" 或 ","：排除 _t("DROP_" + code) 这种拼接前缀的写法。
LITERAL_CALLS = [
    re.compile(r'_t\(\s*"([A-Z][A-Z0-9_]+)"\s*[,)]'),
    re.compile(r'Logger\.msg\(\s*"([A-Z][A-Z0-9_]+)"\s*[,)]'),
    re.compile(r'_problem\(\s*"(?:error|warn|debug)",\s*"([A-Z][A-Z0-9_]+)"\s*[,)]'),
]

# loader._check_field_types 里用变量传 code，键值写在 (字段, 类型, code) 元组里
TUPLE_CODES = re.compile(
    r'\(\s*"[a-z_]+",\s*[A-Za-z\[\]]+\s*,\s*"([A-Z][A-Z0-9_]+)"\s*\)'
)


class TestTextKeys(unittest.TestCase):
    def iter_sources(self):
        for path in sorted(CORE.rglob("*.py")):
            yield path, path.read_text(encoding="utf-8")
        yield MAIN, MAIN.read_text(encoding="utf-8")

    def test_literal_keys_exist(self):
        missing = []
        for path, text in self.iter_sources():
            for pattern in LITERAL_CALLS:
                for key in pattern.findall(text):
                    if key not in TEXT:
                        missing.append(f"{path.name}: {key}")

        self.assertEqual(missing, [], f"这些文案键在 TEXT 里不存在：{missing}")

    def test_check_field_types_codes_exist(self):
        text = (CORE / "loader.py").read_text(encoding="utf-8")
        missing = [code for code in TUPLE_CODES.findall(text) if code not in TEXT]

        self.assertEqual(
            missing, [], f"_check_field_types 里用到的 code 不在 TEXT 中：{missing}"
        )

    def test_no_empty_template(self):
        """文案模板不能是空的，否则日志里会打印出一行空白。"""
        for key, template in TEXT.items():
            self.assertTrue(template.strip(), f"{key} 的文案是空的")


if __name__ == "__main__":
    unittest.main()
