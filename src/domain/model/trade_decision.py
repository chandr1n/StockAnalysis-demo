"""值对象: 最终交易决策。

对应原项目: AgentState.final_trade_decision（一段格式化文本）。
保持原形态——不发明额外结构（原则 P5）。
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class TradeDecision:
    """风险经理产出的最终决策（不可变）。"""

    content: str
    occurred_at: datetime
