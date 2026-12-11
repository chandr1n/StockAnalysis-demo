"""实体: 辩论（投资辩论 看涨↔看跌；风险辩论 激进↔保守↔中性）。

承接原项目 src/workflow_orchestrator.py 中的辩论循环规则
（_should_continue_investment_debate / _should_continue_risk_debate）
与 src/agents/{researchers,risk_management}.py 中的辩论历史拼接格式。
规则逐条对应原实现，单元测试与原 orchestrator 条件边做序列对拍。
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional, Tuple


class DebateKind(Enum):
    INVESTMENT = "investment"  # 每轮 = 看涨+看跌各发言1次
    RISK = "risk"              # 每轮 = 激进+保守+中性各发言1次


# 每轮发言人数
PER_ROUND = {DebateKind.INVESTMENT: 2, DebateKind.RISK: 3}

# 辩论历史中使用的角色显示名（与原 agents 内嵌字符串一致）
LABELS: Dict[DebateKind, Dict[str, str]] = {
    DebateKind.INVESTMENT: {
        "bull_researcher": "看涨研究员",
        "bear_researcher": "看跌研究员",
    },
    DebateKind.RISK: {
        "aggressive_risk_analyst": "激进风险分析师",
        "safe_risk_analyst": "保守风险分析师",
        "neutral_risk_analyst": "中性风险分析师",
    },
}

# 发言顺序（按 count 取模推进，与原条件边的分支顺序一致）
SPEAK_ORDER: Dict[DebateKind, Tuple[str, ...]] = {
    # 原投资辩论: count 为偶数 → 看涨发言，奇数 → 看跌发言
    DebateKind.INVESTMENT: ("bull_researcher", "bear_researcher"),
    # 原风险辩论: count%3==0 → 激进, ==1 → 保守, ==2 → 中性
    DebateKind.RISK: ("aggressive_risk_analyst", "safe_risk_analyst", "neutral_risk_analyst"),
}

# 辩论结束后的下游节点（与原条件边映射一致）
FINISH_NODE = {
    DebateKind.INVESTMENT: "research_manager",
    DebateKind.RISK: "risk_manager",
}

# 各发言方在 legacy state 中的历史字段名
SIDE_HISTORY_KEY = {
    DebateKind.INVESTMENT: {
        "bull_researcher": "bull_history",
        "bear_researcher": "bear_history",
    },
    DebateKind.RISK: {
        "aggressive_risk_analyst": "aggressive_history",
        "safe_risk_analyst": "safe_history",
        "neutral_risk_analyst": "neutral_history",
    },
}


@dataclass(frozen=True)
class Statement:
    """值对象: 一条辩论发言。ordinal 为全局发言序号（从 1 开始）。"""

    speaker: str
    content: str
    ordinal: int
    occurred_at: datetime


class Debate:
    """辩论实体: 轮次推进、发言顺序、历史拼接规则的唯一归属。"""

    def __init__(self, kind: DebateKind, max_rounds: int):
        if max_rounds < 0:
            raise ValueError("辩论轮次不能为负数")
        self.kind = kind
        self.max_rounds = max_rounds
        self._statements: List[Statement] = []
        self._count = 0  # 发言序号（含被跳过的发言位，与原 count 语义一致）

    # ----- 规则（对齐原 orchestrator 条件边） -----

    @property
    def count(self) -> int:
        return self._count

    @property
    def statements(self) -> Tuple[Statement, ...]:
        return tuple(self._statements)

    def current_round(self) -> int:
        """下一次发言所在的轮数（向上取整，与原公式一致）。"""
        per = PER_ROUND[self.kind]
        return (self._count + 1) // per + ((self._count + 1) % per > 0)

    def should_continue(self) -> bool:
        """是否继续辩论（原条件边: current_round <= max_rounds）。"""
        return self.current_round() <= self.max_rounds

    def next_speaker(self) -> Optional[str]:
        """下一个应发言的智能体名；辩论已结束返回下游节点名。"""
        if not self.should_continue():
            return None
        per = PER_ROUND[self.kind]
        return SPEAK_ORDER[self.kind][self._count % per]

    def next_node(self) -> str:
        """条件边的落点: 下一个发言者，或辩论结束后的下游节点。"""
        speaker = self.next_speaker()
        return speaker if speaker is not None else FINISH_NODE[self.kind]

    # ----- 状态变更 -----

    def record_statement(self, speaker: str, content: str, occurred_at: Optional[datetime] = None) -> Statement:
        """记录一条发言。

        与原实现一致: 原各辩论方 process() 无条件更新辩论状态（轮次门禁
        只存在于条件边），因此本方法不做"辩论是否结束"的校验；仅当辩论
        未结束时校验发言顺序。
        """
        if self.should_continue():
            expected = self.next_speaker()
            if speaker != expected:
                raise ValueError(f"发言顺序错误: 应为 {expected}，收到 {speaker}")
        self._count += 1
        statement = Statement(
            speaker=speaker,
            content=content,
            ordinal=self._count,
            occurred_at=occurred_at or datetime.now(),
        )
        self._statements.append(statement)
        return statement

    def record_skip(self) -> None:
        """发言位被跳过（智能体被禁用）: 仅推进计数，不产生发言。

        与原 orchestrator 禁用分支的 _increment_*_round 行为一致
        （原实现无条件 +1，不做轮次检查）。
        """
        self._count += 1

    # ----- 历史拼接（格式与原 agents 逐字一致） -----

    def history_text(self) -> str:
        """完整辩论历史（'\n\n【{显示名} 第{n}轮】:\n{内容}' 依次拼接）。"""
        labels = LABELS[self.kind]
        parts = []
        for s in self._statements:
            parts.append(f"\n\n【{labels[s.speaker]} 第{s.ordinal}轮】:\n{s.content}")
        return "".join(parts)

    def side_history_text(self, speaker: str) -> str:
        """单侧历史（'\n\n第{n}轮: {内容}' 依次拼接）。"""
        parts = []
        for s in self._statements:
            if s.speaker == speaker:
                parts.append(f"\n\n第{s.ordinal}轮: {s.content}")
        return "".join(parts)

    # ----- legacy state 桥接（阶段 4c 与 AgentState 字典互转） -----

    def to_legacy_investment_dict(self) -> Dict[str, str]:
        """导出为原 investment_debate_state 字典结构。"""
        d = {
            "history": self.history_text(),
            "bull_history": self.side_history_text("bull_researcher"),
            "bear_history": self.side_history_text("bear_researcher"),
            "current_response": "",
            "count": self._count,
        }
        if self._statements:
            d["current_response"] = self._statements[-1].content
        return d

    def to_legacy_risk_dict(self) -> Dict[str, str]:
        """导出为原 risk_debate_state 字典结构。"""
        last_by_speaker = {s.speaker: s.content for s in self._statements}
        return {
            "history": self.history_text(),
            "aggressive_history": self.side_history_text("aggressive_risk_analyst"),
            "safe_history": self.side_history_text("safe_risk_analyst"),
            "neutral_history": self.side_history_text("neutral_risk_analyst"),
            "current_aggressive_response": last_by_speaker.get("aggressive_risk_analyst", ""),
            "current_safe_response": last_by_speaker.get("safe_risk_analyst", ""),
            "current_neutral_response": last_by_speaker.get("neutral_risk_analyst", ""),
            "count": self._count,
        }

    @staticmethod
    def initial_legacy_investment_dict() -> Dict[str, str]:
        """与原 run_analysis 的初始 investment_debate_state 一致。"""
        return {"count": 0, "history": "", "bull_history": "", "bear_history": "", "current_response": ""}

    @staticmethod
    def initial_legacy_risk_dict() -> Dict[str, str]:
        """与原 run_analysis 的初始 risk_debate_state 一致。"""
        return {"count": 0, "history": "", "aggressive_history": "", "safe_history": "", "neutral_history": "",
                "current_aggressive_response": "", "current_safe_response": "", "current_neutral_response": ""}
