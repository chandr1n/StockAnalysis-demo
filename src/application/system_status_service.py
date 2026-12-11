"""查询服务: 系统状态（服务面板数据源）。

将 MCP 开关/连接、LLM 配置、辩论默认轮次、会话存储概况收敛为
一个只读 DTO，供表现层状态面板使用——表现层不直接触碰基础设施。
"""

import os
from dataclasses import dataclass, field
from typing import Dict, Optional

from src.infrastructure.config.env_config import (
    is_mcp_enabled,
    load_agent_permissions,
    load_llm_config,
)


@dataclass(frozen=True)
class SystemStatusDto:
    """服务状态面板的只读数据。"""

    mcp_enabled: bool                  # MCP 总开关
    mcp_connected: bool                # 是否已连接 MCP 服务器
    mcp_total_tools: int
    llm_model: Optional[str]
    llm_base_url: Optional[str]
    max_debate_rounds: int
    max_risk_debate_rounds: int
    session_count: int
    agent_permissions: Dict[str, bool] = field(default_factory=dict)


def get_system_status(session_dir: Optional[str] = None,
                      use_case=None) -> SystemStatusDto:
    """收集系统状态。use_case 可传入已构建的 RunAnalysisUseCase 以复用连接信息。"""
    llm = load_llm_config()

    mcp_connected = False
    total_tools = 0
    defaults = {
        "max_debate_rounds": int(os.getenv("MAX_DEBATE_ROUNDS", "3")),
        "max_risk_debate_rounds": int(os.getenv("MAX_RISK_DEBATE_ROUNDS", "2")),
    }
    if use_case is not None:
        try:
            info = use_case.get_workflow_info()
            total_tools = info.mcp_total_tools
            mcp_connected = total_tools > 0
            defaults["max_debate_rounds"] = info.max_debate_rounds
            defaults["max_risk_debate_rounds"] = info.max_risk_debate_rounds
        except Exception:
            pass

    session_count = 0
    if session_dir:
        try:
            session_count = len([f for f in os.listdir(session_dir)
                                 if f.startswith("session_") and f.endswith(".json")])
        except OSError:
            pass

    return SystemStatusDto(
        mcp_enabled=is_mcp_enabled(),
        mcp_connected=mcp_connected,
        mcp_total_tools=total_tools,
        llm_model=llm["model_name"],
        llm_base_url=llm["base_url"],
        max_debate_rounds=defaults["max_debate_rounds"],
        max_risk_debate_rounds=defaults["max_risk_debate_rounds"],
        session_count=session_count,
        agent_permissions=load_agent_permissions(),
    )
