# 黄金样本（Golden Samples）

> 用途：重构期间的行为对照基准。对比方法见 `../DDD重构实施方案.md` 第九节。
> 样本文件位于原项目 `data/dump/`（只读，不迁移）。

| 编号 | 文件 | 标的/查询 | 状态 | 用途 |
|---|---|---|---|---|
| G1 | `session_20261019_112310_477171_ec4773e6.json` | 苹果公司（美股） | **cancelled**（14/15 完成） | agents 记录结构对比（final_state 为空，不可用于最终状态对比） |
| G2 | `session_20261019_125352_466522_bc646c0f.json` | 华为（A股相关） | completed（15/15） | **final_state 结构对比基准** |
| G3 | `session_20261019_144152_112326_fc69b9d7.json` | 小米（港股） | completed（15/15） | 备用基准 |
| D1 | `session_20261019_211335_429179_882fc18d.json` | 苹果公司（美股） | completed（15/15） | **ddd 重构版首个真实运行**（阶段 4d） |

## 已知结构差异（2026-10-19 阶段 4d 核实，见 golden_compare.py 许可清单）

1. **ddd 修复的原项目缺陷**：原 `run_analysis` 将 LangGraph 结果转为 AgentState 时
   漏掉 `company_details` / `company_overview_report` / `product_report` 三个字段，
   导致原会话 final_state 恒缺这三项。ddd 版直接输出图的完整状态，三个字段均在。
   已核实下游（dumptools 导出、前端展示）只读 `agents` 列表，不受影响。
2. **空数组字段**：原转换手工补 `agent_execution_history` / `errors` / `warnings`
   空数组（原系统中执行记录写入的键名 `agent_executions` 与 schema 不符，恒为空）；
   ddd 图输出只在实际有内容时携带。已核实下游无依赖。
3. **执行记录键名不一致**（原项目死代码证据）：executor dict 分支写
   `state['agent_executions']`，而 schema/前端读取 `agent_execution_history` ——
   因此新旧 CLI 均打印"智能体执行次数: 0"。ddd 版忠实保留此行为（P5），
   修正方案记录在 BACKLOG，重构完成后统一处理。

## 对比规则

1. **结构强校验**：`golden_compare.py` 递归比对会话 JSON 的 key 结构与
   列表长度，忽略字符串内容。任何重构后新会话必须先过此校验。
2. **内容抽查**：仅比对 LLM 非确定性输出之外的部分（章节标题、枚举取值、统计数字）。
3. **提示词快照**：`test_stage3_prompts.py` 对 `domain/prompts/` 与
   原 `src/agents/*.py` 内嵌 prompt 做逐字断言。

