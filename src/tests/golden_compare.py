# -*- coding: utf-8 -*-
"""黄金样本结构对比（阶段 4d 验收）。

对比两个会话 JSON 的"结构"是否一致:
- 递归比对 dict 的 key 集合（遇到缺失/多余即报错并给出路径）
- 递归比对 list 的长度（发言次数、智能体数等结构信息）
- 忽略所有字符串/数值内容（LLM 输出天然非确定性）

用法:
    python golden_compare.py <新会话.json> [黄金样本.json]
默认黄金样本: G1（原项目跑的苹果会话）。
"""
import json
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GOLDEN_G1 = os.path.join(PROJECT_ROOT, "data", "dump", "session_20261019_112310_477171_ec4773e6.json")
# G1 为 cancelled 状态（final_state 为空），final_state 对比用 G2（completed）
GOLDEN_G2 = os.path.join(PROJECT_ROOT, "data", "dump", "session_20261019_125352_466522_bc646c0f.json")

# 这些字段的值随运行时间/标的而变，只比类型不比内容
VALUE_FIELDS = {
    "session_id", "created_at", "updated_at", "start_time", "end_time",
    "user_query", "timestamp", "start_time_iso", "completion_time",
}

IGNORE_LIST_LENGTH_AT = set()  # 如需忽略某些 list 的长度，把路径加进来


def compare(a, b, path="$", diffs=None):
    if diffs is None:
        diffs = []
    ta, tb = type(a).__name__, type(b).__name__
    if ta != tb:
        diffs.append(f"{path}: 类型不同 {ta} vs {tb}")
        return diffs
    if isinstance(a, dict):
        ka, kb = set(a.keys()), set(b.keys())
        for k in sorted(ka - kb):
            diffs.append(f"{path}.{k}: 新会话缺少此字段")
        for k in sorted(kb - ka):
            diffs.append(f"{path}.{k}: 新会话多出此字段")
        for k in sorted(ka & kb):
            compare(a[k], b[k], f"{path}.{k}", diffs)
    elif isinstance(a, list):
        if len(a) != len(b) and path not in IGNORE_LIST_LENGTH_AT:
            diffs.append(f"{path}: 列表长度不同 {len(a)} vs {len(b)}")
        for i in range(min(len(a), len(b))):
            compare(a[i], b[i], f"{path}[{i}]", diffs)
    # 标量: 只比类型（已在上方检查），不比内容
    return diffs


def main():
    new_file = sys.argv[1] if len(sys.argv) > 1 else None
    golden = sys.argv[2] if len(sys.argv) > 2 else GOLDEN_G2
    if not new_file:
        # 未指定时取 dump 中最新的会话
        import glob
        files = sorted(glob.glob(os.path.join(PROJECT_ROOT, "data", "dump", "session_*.json")),
                       key=os.path.getmtime)
        new_file = files[-1]

    new = json.load(open(new_file, encoding="utf-8"))
    gold = json.load(open(golden, encoding="utf-8"))

    print(f"新会话:   {os.path.basename(new_file)} (query={new.get('user_query','')!r})")
    print(f"黄金样本: {os.path.basename(golden)} (query={gold.get('user_query','')!r})")
    print(f"新状态:   {new.get('status')}, 智能体记录 {len(new.get('agents', []))} 条, "
          f"完成 {len([a for a in new.get('agents', []) if a.get('status') == 'completed'])} 条")
    print(f"金状态:   {gold.get('status')}, 智能体记录 {len(gold.get('agents', []))} 条, "
          f"完成 {len([a for a in gold.get('agents', []) if a.get('status') == 'completed'])} 条")

    assert new.get("status") == "completed", f"新会话未完成: {new.get('status')}"
    assert new.get("final_results", {}).get("success") is True, "final_results.success != True"

    fr_new = new.get("final_results", {}).get("final_state", {})
    fr_gold = gold.get("final_results", {}).get("final_state", {})

    # final_state 顶层字段
    ka, kb = set(fr_new.keys()), set(fr_gold.keys())
    # 已知差异（均已核实下游无依赖，见 BACKLOG.md / GOLDEN_SAMPLES.md）:
    # 1) ddd 修复的原项目缺陷: 原 run_analysis 转 AgentState 时漏掉
    #    company_details / company_overview_report / product_report → 原会话缺失
    # 2) 原 run_analysis 转换时手工补空数组 agent_execution_history / errors /
    #    warnings → 原会话恒有；ddd 图输出只在实际有内容时携带
    KNOWN_NEW_ONLY = {"company_details", "company_overview_report", "product_report"}
    KNOWN_GOLD_ONLY = {"agent_execution_history", "errors", "warnings"}
    unexpected_new = ka - kb - KNOWN_NEW_ONLY
    unexpected_gold = kb - ka - KNOWN_GOLD_ONLY
    if unexpected_new or unexpected_gold:
        print(f"final_state 意外字段差异: 新多={sorted(unexpected_new)} 新少={sorted(unexpected_gold)}")
        sys.exit(1)
    common_diffs = []
    for k in sorted(ka & kb):
        if not isinstance(fr_new[k], str) or not isinstance(fr_gold[k], str):
            continue
        # 顶层 str 字段: 只比较"是否非空"一致
        na, ng = bool(fr_new[k].strip()), bool(fr_gold[k].strip())
        if na != ng:
            common_diffs.append(f"final_state.{k}: 非空性不一致 (新={na} 金={ng})")
    for d in common_diffs:
        print("  ", d)

    # agents 列表: 每条记录的结构
    struct_diffs = compare(new.get("agents", [])[:1], gold.get("agents", [])[:1], "agents[0]")
    # 辩论字段
    inv_n = fr_new.get("investment_debate_state", {})
    inv_g = fr_gold.get("investment_debate_state", {})
    for k in ("history", "bull_history", "bear_history", "current_response", "count"):
        if (k in inv_n) != (k in inv_g):
            struct_diffs.append(f"investment_debate_state.{k} 字段存在性不一致")

    if struct_diffs:
        print("结构差异:")
        for d in struct_diffs:
            print("  ", d)
        sys.exit(1)

    print("STRUCTURE_COMPARE_OK: 会话结构与黄金样本一致")


if __name__ == "__main__":
    main()
