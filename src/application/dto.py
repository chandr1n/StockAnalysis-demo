"""应用层 DTO: 用例的入参/出参（不可变数据结构）。

表现层只看 DTO，不接触领域模型。
过渡期说明: AnalysisResultDto 内部暂以原项目的状态字典承载结果，
阶段 4 领域模型就位后将替换为领域聚合的只读投影。
"""

from dataclasses import dataclass, field
from typing import Optional, Tuple, Any, Dict


@dataclass(frozen=True)
class AnalyzeStockCommand:
    """用例"执行一次分析"的入参。"""

    query: str
    # 本轮启用的智能体名列表；None/空 表示全部启用（与原 run_analysis 语义一致）
    active_agents: Optional[Tuple[str, ...]] = None
    # 辩论轮次覆盖；None 表示沿用环境变量默认值
    investment_debate_rounds: Optional[int] = None
    risk_debate_rounds: Optional[int] = None
    # 发起人（认证关闭时为 None，表示单用户/匿名）
    user_id: Optional[str] = None


@dataclass(frozen=True)
class WorkflowInfoDto:
    """工作流静态信息（智能体数量、MCP 工具概况），供表现层展示。"""

    agents_count: int
    max_debate_rounds: int
    max_risk_debate_rounds: int
    mcp_total_tools: int
    mcp_enabled_agents: Tuple[str, ...]


@dataclass(frozen=True)
class AnalysisResultDto:
    """用例"执行一次分析"的出参。

    过渡期持有原项目最终状态（dict 或 AgentState 转成的 dict）。
    提供 get()/get_list() 安全访问器，表现层不再自行处理两种形态。
    """

    state: Dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = "") -> Any:
        return self.state.get(key, default)

    def get_list(self, key: str) -> list:
        value = self.state.get(key, [])
        return value if isinstance(value, list) else []
