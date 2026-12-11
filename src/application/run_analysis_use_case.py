"""用例: 执行一次多智能体分析（阶段 4c: 已切换到 ddd 组件链）。

组件链: ddd MCPManager（infra）+ DddWorkflowEngine（infra，内含领域聚合
AnalysisSession 与 AgentExecutor/domain prompts）+ ProgressTracker（infra，
会话 JSON 持久化，与原项目 data/dump 互通）。

对外契约（与原 orchestrator 转发版一致，不得改变行为）:
- initialize(): 连接 MCP；失败不抛异常，返回 False 并以无工具模式继续
- execute():    返回最终状态 dict（与原 run_analysis 返回形态一致）
- close():      释放 MCP 资源
"""

import asyncio
import os
import sys
from datetime import datetime
from typing import Any, Dict, Optional

# 将项目根目录加入 sys.path
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from src.domain.model.agent import AgentRole, DebatePolicy  # noqa: E402
from src.domain.model.analysis_session import AnalysisSession  # noqa: E402
from src.domain.service import workflow_policy as wp  # noqa: E402
from src.infrastructure.mcp.manager import MCPManager  # noqa: E402
from src.infrastructure.persistence.progress_tracker import ProgressTracker  # noqa: E402
from src.infrastructure.workflow.langgraph_engine import DddWorkflowEngine  # noqa: E402

from .dto import AnalyzeStockCommand, AnalysisResultDto, WorkflowInfoDto  # noqa: E402


class RunAnalysisUseCase:
    """一次分析会话的应用服务。持有 MCP 生命周期并编排领域流程。"""

    def __init__(
        self,
        config_file: str = "mcp_config.json",
        tracker_factory=None,
    ):
        self._mcp_manager = MCPManager(config_file)
        # 进度/会话 JSON 写入器工厂（默认写 data/dump/，测试可注入内存桩）
        self._tracker_factory = tracker_factory or ProgressTracker
        self.verbose_logging = os.getenv("VERBOSE_LOGGING", "true").lower() == "true"

    async def initialize(self) -> bool:
        """初始化 MCP 连接。"""
        from src.infrastructure.config.env_config import is_mcp_enabled
        try:
            success = await self._mcp_manager.initialize()
            if success:
                print("✅ 工作流编排器初始化成功")
            elif not is_mcp_enabled():
                print("ℹ️ MCP 已通过开关关闭，本次以无工具模式运行（不产生数据调用花销）")
            else:
                print("⚠️ MCP连接失败，将在无工具模式下运行")
            return success
        except Exception as e:
            print(f"❌ 工作流编排器初始化失败: {e}")
            return False

    async def execute(
        self,
        command: AnalyzeStockCommand,
        cancel_checker=None,
        progress_tracker=None,
    ) -> AnalysisResultDto:
        """执行一次完整分析，返回只读结果 DTO。

        行为对照原 orchestrator.run_analysis（启动打印、进度记录、
        取消/异常收敛路径逐一对齐）。

        progress_tracker: 可选注入的进度跟踪器（Worker 传入可回写任务表的
        NotifyingProgressTracker）；缺省自建（写会话 JSON，行为同原项目）。
        """
        print("🚀 智能交易分析系统启动")
        print(f"📝 用户查询: {command.query}")

        # 本轮启用的智能体（None/空 = 全启用，语义与原一致）
        enabled = AnalysisSession.enabled_agents_for(names=list(command.active_agents or []))

        # 辩论轮次: 命令覆盖优先，否则环境变量默认（与原 orchestrator 默认一致）
        invest_rounds = command.investment_debate_rounds
        risk_rounds = command.risk_debate_rounds
        if invest_rounds is None:
            invest_rounds = int(os.getenv("MAX_DEBATE_ROUNDS", "3"))
        if risk_rounds is None:
            risk_rounds = int(os.getenv("MAX_RISK_DEBATE_ROUNDS", "2"))

        # 领域会话聚合
        session = AnalysisSession(
            query=command.query,
            enabled_agents=enabled,
            debate_policy=DebatePolicy(invest_rounds=invest_rounds, risk_rounds=risk_rounds),
        )
        session.start()

        # 进度/会话 JSON 记录（写 data/dump/，供前端进度与历史查看）
        # Worker 场景注入 NotifyingProgressTracker 以回写任务表 progress
        tracker = progress_tracker or self._tracker_factory(user_id=command.user_id)
        tracker.update_user_query(command.query)
        try:
            tracker.set_active_agents(sorted(enabled))
        except Exception:
            pass
        tracker.log_workflow_start({"user_query": command.query})

        engine = DddWorkflowEngine(
            session=session,
            mcp_manager=self._mcp_manager,
            progress_manager=tracker,
            cancel_checker=cancel_checker,
        )

        try:
            engine.ctx.check_cancel()
            final_state = await engine.run(command.query)

            print("✅ 分析流程完成")
            tracker.set_final_results({
                "final_state": final_state,
                "completion_time": datetime.now().isoformat(),
                "success": True,
            })
            tracker.log_workflow_completion({"success": True})

            if self.verbose_logging:
                self._log_analysis_summary(final_state)

            return AnalysisResultDto(state=final_state)

        except asyncio.CancelledError as e:
            print(f"⚠️ 分析流程已取消: {e}")
            try:
                tracker.add_warning("分析已被用户取消")
                tracker.session_data["status"] = "cancelled"
                tracker._save_json()
                tracker.log_workflow_completion({"success": False, "cancelled": True})
            except Exception:
                pass

            state = wp.build_initial_legacy_state(command.query)
            if 'warnings' not in state:
                state['warnings'] = []
            state['warnings'].append("分析已被用户取消")
            return AnalysisResultDto(state=state)

        except Exception as e:
            print(f"❌ 分析流程失败: {e}")
            try:
                tracker.add_error(str(e))
                tracker.log_workflow_completion({"success": False})
            except Exception:
                pass

            state = wp.build_initial_legacy_state(command.query)
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(f"工作流执行失败: {str(e)}")
            return AnalysisResultDto(state=state)

    # ----- 信息查询 -----

    def _debate_defaults(self) -> Dict[str, int]:
        return {
            "max_debate_rounds": int(os.getenv("MAX_DEBATE_ROUNDS", "3")),
            "max_risk_debate_rounds": int(os.getenv("MAX_RISK_DEBATE_ROUNDS", "2")),
        }

    def get_workflow_info(self) -> WorkflowInfoDto:
        """获取工作流静态信息。"""
        info = self._mcp_manager.get_tools_info()
        defaults = self._debate_defaults()
        return WorkflowInfoDto(
            agents_count=len(list(AgentRole)),
            max_debate_rounds=defaults["max_debate_rounds"],
            max_risk_debate_rounds=defaults["max_risk_debate_rounds"],
            mcp_total_tools=info.get("total_tools", 0),
            mcp_enabled_agents=tuple(self._mcp_manager.get_enabled_agents()),
        )

    # ----- 过渡期转发方法（阶段 6 收敛，见 BACKLOG.md） -----

    def get_raw_workflow_info(self) -> dict:
        """过渡期: 原 orchestrator workflow_info 字典形状（Web 概览面板使用）。"""
        defaults = self._debate_defaults()
        return {
            "agents_count": len(list(AgentRole)),
            "max_debate_rounds": defaults["max_debate_rounds"],
            "max_risk_debate_rounds": defaults["max_risk_debate_rounds"],
            "debug_mode": os.getenv("DEBUG_MODE", "true").lower() == "true",
            "verbose_logging": self.verbose_logging,
            "mcp_tools_info": self._mcp_manager.get_tools_info(),
            "agents_info": {
                role.key: {"mcp_enabled": self._mcp_manager.is_agent_mcp_enabled(role.key)}
                for role in AgentRole
            },
        }

    def get_mcp_debug_info(self) -> dict:
        """过渡期: MCP 连接调试信息（Web 调试面板使用）。"""
        mcp = self._mcp_manager
        tools = list(getattr(mcp, "tools", []) or [])
        return {
            "connected": getattr(mcp, "client", None) is not None,
            "tools_count": len(tools),
            "tools_by_server_count": len(getattr(mcp, "tools_by_server", {}) or {}),
            "sample_tools": [
                {"name": getattr(t, "name", "?"), "description": (getattr(t, "description", "") or "")[:80]}
                for t in tools[:3]
            ],
            "configured_servers": list((getattr(mcp, "config", {}) or {}).get("servers", {}).keys()),
        }

    async def close(self) -> None:
        """释放资源。"""
        await self._mcp_manager.close()
        print("工作流编排器已关闭")

    # ----- 内部 -----

    @staticmethod
    def _log_analysis_summary(state: Dict[str, Any]) -> None:
        """分析摘要（原 _log_analysis_summary 的 dict 分支）。"""
        print("\n" + "="*50)
        print("分析流程摘要")
        print("="*50)

        user_query = state.get('user_query', '')
        agent_execution_history = state.get('agent_execution_history', [])
        mcp_tool_calls = state.get('mcp_tool_calls', [])
        investment_debate_state = state.get('investment_debate_state', {})
        risk_debate_state = state.get('risk_debate_state', {})
        errors = state.get('errors', [])
        warnings = state.get('warnings', [])

        print(f"用户问题: {user_query}")

        mcp_enabled_count = len([h for h in agent_execution_history if h.get("mcp_used", False)])
        total_executions = len(agent_execution_history)
        print(f"智能体执行次数: {total_executions}")
        print(f"MCP工具使用次数: {mcp_enabled_count}")
        print(f"MCP工具调用次数: {len(mcp_tool_calls)}")

        print(f"投资辩论轮次: {investment_debate_state.get('count', 0)}")
        print(f"风险辩论轮次: {risk_debate_state.get('count', 0)}")

        if errors:
            print(f"错误数量: {len(errors)}")
            for error in errors:
                print(f"  - {error}")

        if warnings:
            print(f"警告数量: {len(warnings)}")
            for warning in warnings:
                print(f"  - {warning}")

        print("="*50)
