# -*- coding: utf-8 -*-
"""架构守护测试: 用 AST 固化 DDD 分层依赖规则（阶段 6 验收之一）。

规则（与 DDD重构实施方案.md 5.2 一致）:
R0 src 非测试代码不得 import 原项目 src.*（原项目只读、只作黄金样本）
R1 domain     只准依赖标准库 + domain 内部（零框架、零其他层）
R2 application 准依赖 domain / infrastructure / application；禁 presentation
R3 infrastructure 准依赖 domain / infrastructure；禁 application / presentation
R4 presentation 准依赖 application / presentation；禁 domain / infrastructure / src.*
R5 reports    准依赖 reports 内部 + 标准库；禁分析上下文各层
违规即测试失败。新增代码触线会被本测试拦截。
"""
import ast
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DDD = os.path.join(PROJECT_ROOT, "src")

ALLOWED = {
    # 层: 允许 import 的顶层包/模块前缀
    # application 是上下文间的协调点（Customer–Supplier），允许编排 reports 上下文
    "domain": {"src.domain"},
    "application": {"src.domain", "src.infrastructure", "src.application", "src.reports"},
    "infrastructure": {"src.domain", "src.infrastructure"},
    "presentation": {"src.application", "src.presentation"},
    "reports": {"src.reports"},
}

# 例外文件: Worker 是独立进程的组合根（类似 CLI/API 入口），
# 负责装配 application 用例，允许跨入 application 层。
FILE_EXCEPTIONS = {
    # 组合根: 独立进程入口 / CLI，负责装配 application 用例
    "infrastructure/execution/worker.py": {"src.application"},
    "infrastructure/rag/ingest.py": {"src.application"},
}

# 全局禁止（框架/原项目）——domain 额外禁止一切 ddd 外依赖
# 原项目已退役（2026-10-21 src 更名），R0 禁令随之作废；
# 行为基准已物化为 tests/golden/ 下的基准文件。
BANNED_ALL = ()
BANNED_DOMAIN = ("langchain", "langgraph", "streamlit", "openai", "dotenv", "flask",
                 "pydantic", "src.application", "src.infrastructure",
                 "src.presentation", "src.reports")


def layer_of(rel_dir):
    parts = rel_dir.replace("\\", "/").split("/")
    if parts[0] == "domain":
        return "domain"
    if parts[0] == "application":
        return "application"
    if parts[0] == "infrastructure":
        return "infrastructure"
    if parts[0] == "presentation":
        return "presentation"
    if parts[0] == "reports":
        return "reports"
    return None  # 根级 __init__ 等


def module_matches(name, prefix):
    return name == prefix or name.startswith(prefix + ".")


def imports_of(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.module


def test_architecture_rules():
    violations = []
    checked = 0
    for root, dirs, files in os.walk(DDD):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "tests")]
        rel_dir = os.path.relpath(root, DDD)
        if rel_dir == ".":
            continue
        layer = layer_of(rel_dir)
        if layer is None:
            continue
        for name in files:
            if not name.endswith(".py"):
                continue
            checked += 1
            path = os.path.join(root, name)
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for mod in imports_of(tree):
                rel = os.path.relpath(path, DDD).replace("\\", "/")
                # R0: 任何层不得引用原项目
                if any(mod == b.rstrip(".") or mod.startswith(b) for b in BANNED_ALL):
                    violations.append(f"R0 {rel}: import 原项目 '{mod}'")
                # 明示例外文件（组合根）
                if rel in FILE_EXCEPTIONS and any(module_matches(mod, a) for a in FILE_EXCEPTIONS[rel]):
                    continue
                # 层内规则
                if layer == "domain":
                    if any(mod == b or mod.startswith(b + ".") for b in BANNED_DOMAIN):
                        violations.append(f"R1 {rel}: domain 违规 import '{mod}'")
                    elif mod.startswith("src.") and not module_matches(mod, "src.domain"):
                        violations.append(f"R1 {rel}: domain 依赖其他层 '{mod}'")
                else:
                    allowed = ALLOWED[layer]
                    if mod.startswith("src.") and not any(module_matches(mod, a) for a in allowed):
                        violations.append(f"{layer} 层规则 {rel}: 违规 import '{mod}'（允许: {sorted(allowed)}）")
    assert checked > 25, f"扫描文件数异常: {checked}"
    assert not violations, "架构规则违规:\n" + "\n".join(violations)
    print(f"ARCHITECTURE_RULES_OK ({checked} files scanned)")


if __name__ == "__main__":
    test_architecture_rules()
    print("ALL_ARCHITECTURE_TESTS_PASSED")
