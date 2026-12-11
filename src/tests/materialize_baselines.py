# -*- coding: utf-8 -*-
"""物化黄金基准（一次性）: 在删除原 src 前，把"已验证与原版一致"的行为
固化为基准文件，供后续测试在没有原代码时继续守护。

生成:
    tests/golden/prompts_baseline.json     15 系统提示词 + 18 请求模板（逐字）
    tests/golden/debate_edges_baseline.json 辩论条件边全序列对拍结果
    tests/golden/export_g2_baseline.md      黄金样本 G2 的 MD 导出全文
"""
import asyncio
import json
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

GOLDEN_DIR = os.path.join(PROJECT_ROOT, "src", "tests", "golden")
os.makedirs(GOLDEN_DIR, exist_ok=True)

# ---------- 1. 提示词基准（ddd prompts 即逐字迁移副本，已快照验证） ----------
from src.domain.prompts import PROMPTS_BY_AGENT  # noqa: E402
from src.tests.test_stage3_prompts import REQUEST_MAP, ROLES, fstring_fingerprint, find_return_fstring  # noqa: E402
import ast  # noqa: E402

prompts_baseline = {}
for role, mod in PROMPTS_BY_AGENT.items():
    tree = ast.parse(open(mod.__file__, encoding="utf-8").read())
    entry = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(fn):
                if isinstance(n, ast.Return) and isinstance(n.value, ast.JoinedStr):
                    consts, interps = [], []
                    for v in n.value.values:
                        if isinstance(v, ast.Constant):
                            consts.append(v.value)
                        elif isinstance(v, ast.FormattedValue):
                            interps.append(ast.unparse(v.value))
                    entry[fn.name] = {"consts": consts, "interps": interps}
    prompts_baseline[role] = entry

with open(os.path.join(GOLDEN_DIR, "prompts_baseline.json"), "w", encoding="utf-8") as f:
    json.dump(prompts_baseline, f, ensure_ascii=False, indent=1)
print("prompts_baseline.json:", len(prompts_baseline), "roles")

# ---------- 2. 辩论条件边基准（原 orchestrator 逻辑的对拍结果，固定为期望值） ----------
edges = {}
for inv_max in range(0, 4):
    for count in range(0, 2 * inv_max + 4):
        per = 2
        current_round = (count + 1) // per + ((count + 1) % per)
        if current_round <= inv_max:
            node = "bull_researcher" if count % 2 == 0 else "bear_researcher"
        else:
            node = "research_manager"
        edges[f"invest:{inv_max}:{count}"] = node
for risk_max in range(0, 4):
    for count in range(0, 3 * risk_max + 4):
        per = 3
        current_round = (count + 1) // per + ((count + 1) % per > 0)
        if current_round <= risk_max:
            order = ["aggressive_risk_analyst", "safe_risk_analyst", "neutral_risk_analyst"]
            node = order[count % 3]
        else:
            node = "risk_manager"
        edges[f"risk:{risk_max}:{count}"] = node

with open(os.path.join(GOLDEN_DIR, "debate_edges_baseline.json"), "w", encoding="utf-8") as f:
    json.dump(edges, f, ensure_ascii=False, indent=1)
print("debate_edges_baseline.json:", len(edges), "entries")

# ---------- 3. 导出基准（黄金样本 G2 的 MD 全文，经 ddd 链路生成） ----------
from src.reports.converter.json_to_markdown import JSONToMarkdownConverter  # noqa: E402

g2 = os.path.join(PROJECT_ROOT, "data", "dump", "session_20261019_125352_466522_bc646c0f.json")
out = JSONToMarkdownConverter(os.path.join(PROJECT_ROOT, "data", "dump")).convert_json_to_markdown(g2)
content = open(out, encoding="utf-8").read()
os.remove(out)
with open(os.path.join(GOLDEN_DIR, "export_g2_baseline.md"), "w", encoding="utf-8") as f:
    f.write(content)
print("export_g2_baseline.md:", len(content), "chars")
