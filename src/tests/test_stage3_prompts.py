# -*- coding: utf-8 -*-
"""阶段 3a 测试: 提示词快照断言（原则 P4——逐字搬移，一字不改）。

基准来源: tests/golden/prompts_baseline.json —— 在删除原项目 src 前，
从已验证与原版逐字一致的 ddd prompts 物化固化（原版已退役）。
任何 diff 都说明提示词被意外改动，必须回溯。
"""
import ast
import json
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)

GOLDEN = os.path.join(PROJECT_ROOT, "src", "tests", "golden", "prompts_baseline.json")
PROMPTS_DIR = os.path.join(PROJECT_ROOT, "src", "domain", "prompts")
BANNED = ("langchain", "langgraph", "streamlit", "openai", "dotenv", "flask")


def fingerprint(node):
    """f-string(JoinedStr) → (常量文本段序列, 插值表达式源码序列)。"""
    consts, interps = [], []
    for v in node.values:
        if isinstance(v, ast.Constant):
            consts.append(v.value)
        elif isinstance(v, ast.FormattedValue):
            interps.append(ast.unparse(v.value))
    return {"consts": consts, "interps": interps}


def test_prompts_match_baseline():
    baseline = json.load(open(GOLDEN, encoding="utf-8"))
    assert len(baseline) == 15, f"基准应含 15 个角色，实际 {len(baseline)}"
    checked = 0
    for role, entry in baseline.items():
        mod_path = os.path.join(PROMPTS_DIR, f"{role}.py")
        tree = ast.parse(open(mod_path, encoding="utf-8").read())
        for func_name, golden in entry.items():
            found = None
            for fn in ast.walk(tree):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name == func_name:
                    for n in ast.walk(fn):
                        if isinstance(n, ast.Return) and isinstance(n.value, ast.JoinedStr):
                            found = n.value
            assert found is not None, f"[{role}.{func_name}] 未找到 f-string 返回"
            fp = fingerprint(found)
            assert fp["consts"] == golden["consts"], (
                f"[{role}.{func_name}] 提示词文本与基准不一致！"
                f"\n--- 基准 ---\n{golden['consts']!r}\n--- 当前 ---\n{fp['consts']!r}")
            assert fp["interps"] == golden["interps"], (
                f"[{role}.{func_name}] 插值表达式与基准不一致！")
            checked += 1
    print(f"PROMPTS_MATCH_BASELINE_OK ({checked} templates across {len(baseline)} roles)")


def test_domain_has_no_framework_imports():
    """领域层验收: domain/ 下不得 import 任何框架或上层。"""
    for root, _dirs, files in os.walk(os.path.join(PROJECT_ROOT, "src", "domain")):
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            tree = ast.parse(open(path, encoding="utf-8").read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not alias.name.startswith(BANNED), f"{path}: import {alias.name}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert not node.module.startswith(BANNED), f"{path}: from {node.module}"
    print("DOMAIN_NO_FRAMEWORK_IMPORTS_OK")


if __name__ == "__main__":
    test_prompts_match_baseline()
    test_domain_has_no_framework_imports()
    print("ALL_STAGE3A_TESTS_PASSED")
