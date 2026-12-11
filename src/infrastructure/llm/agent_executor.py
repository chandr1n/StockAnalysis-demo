"""LLM 智能体执行器: 提示词组装、LLM 调用、MCP 工具路径、结果记录。

对应原项目: src/base_agent.py 的执行部分（call_llm_with_context /
build_context_prompt / build_analyst_context_prompt / call_mcp_tool /
validate_state / format_output）逐字迁入。

差异:
- 不再是智能体基类——系统提示词经 system_prompt_fn 注入（来自
  domain/prompts，阶段 4 由领域智能体提供），执行能力与身份分离。
- 保留了原实现对 dict / AgentState 两种状态的兼容分支（逐字），
  阶段 4 确定状态传输形态后再收敛。
"""

from typing import Dict, Any, List, Optional
from datetime import datetime
from langchain_core.messages import HumanMessage, AIMessage  # noqa: F401


class AgentExecutor:
    """智能体执行器——回答"怎么把话发给模型并记录结果"。"""

    def __init__(self, agent_name: str, mcp_manager, role_description: str = "",
                 system_prompt_fn=None):
        self.agent_name = agent_name
        self.mcp_manager = mcp_manager
        self.role_description = role_description
        self.system_prompt_fn = system_prompt_fn

        # 获取LLM实例
        self.llm = mcp_manager.llm

        # 检查是否启用MCP工具
        self.mcp_enabled = mcp_manager.is_agent_mcp_enabled(agent_name)

        # 不在初始化时获取工具，而是在使用时动态获取
        self.available_tools = []

        # 延迟创建智能体实例，等到MCP工具初始化完成后再创建
        self.agent = None

        print(f"智能体 {agent_name} 初始化完成，MCP工具: {'启用' if self.mcp_enabled else '禁用'}")

    def ensure_agent_created(self):
        """确保智能体实例已创建（在MCP工具初始化后调用）"""
        if self.agent is None:
            self.agent = self.mcp_manager.create_agent_with_tools(self.agent_name)
            print(f"智能体 {self.agent_name} 实例创建完成")

    def get_system_prompt(self, state) -> str:
        """系统提示词由领域侧注入（domain/prompts）。"""
        if self.system_prompt_fn is None:
            raise ValueError(f"智能体 {self.agent_name} 未注入系统提示词")
        return self.system_prompt_fn(state)

    def build_context_prompt(self, state) -> str:
        """构建上下文提示词"""
        context_parts = []

        # 添加当前日期时间信息
        current_datetime = datetime.now()
        context_parts.append(f"当前日期时间: {current_datetime.strftime('%Y年%m月%d日 %H:%M:%S')} ({current_datetime.strftime('%A')})")

        # 处理状态可能是字典或AgentState对象的情况
        if isinstance(state, dict):
            user_query = state.get('user_query', '')
            investment_plan = state.get('investment_plan', '')
            trader_investment_plan = state.get('trader_investment_plan', '')

            # 获取报告
            company_overview_report = state.get('company_overview_report', '')
            market_report = state.get('market_report', '')
            sentiment_report = state.get('sentiment_report', '')
            news_report = state.get('news_report', '')
            fundamentals_report = state.get('fundamentals_report', '')
            shareholder_report = state.get('shareholder_report', '')
            product_report = state.get('product_report', '')

            reports = {
                "company_overview_report": company_overview_report,
                "market_report": market_report,
                "sentiment_report": sentiment_report,
                "news_report": news_report,
                "fundamentals_report": fundamentals_report,
                "shareholder_report": shareholder_report,
                "product_report": product_report
            }

            # 获取辩论历史
            investment_debate_state = state.get('investment_debate_state', {})
            risk_debate_state = state.get('risk_debate_state', {})
            investment_history = investment_debate_state.get("history", "")
            risk_history = risk_debate_state.get("history", "")

            debate_summary = ""
            if investment_history:
                debate_summary += f"投资辩论历史:\n{investment_history}\n\n"
            if risk_history:
                debate_summary += f"风险管理辩论历史:\n{risk_history}\n\n"
            debate_summary = debate_summary.strip()
        else:
            user_query = state.user_query
            investment_plan = state.investment_plan
            trader_investment_plan = state.trader_investment_plan
            reports = state.get_all_reports()
            debate_summary = state.get_debate_summary()

        # 基础信息
        context_parts.append(f"用户问题: {user_query}")
        # 交易日期和市场类型信息现在通过当前日期时间提供

        # 分析师报告
        for report_name, report_content in reports.items():
            if report_content.strip():
                context_parts.append(f"{report_name}: {report_content}")

        # 辩论历史
        if debate_summary:
            context_parts.append(f"辩论历史:\n{debate_summary}")

        # 投资计划
        if investment_plan:
            context_parts.append(f"研究经理决策: {investment_plan}")

        # 交易员计划
        if trader_investment_plan:
            context_parts.append(f"交易员计划: {trader_investment_plan}")

        return "\n\n".join(context_parts)

    def build_analyst_context_prompt(self, state) -> str:
        """为分析师构建上下文提示词（包含company_details占位符）"""
        context_parts = []

        # 添加当前日期时间信息
        current_datetime = datetime.now()
        context_parts.append(f"当前日期时间: {current_datetime.strftime('%Y年%m月%d日 %H:%M:%S')} ({current_datetime.strftime('%A')})")

        # 处理状态可能是字典或AgentState对象的情况
        if isinstance(state, dict):
            user_query = state.get('user_query', '')
            company_details = state.get('company_details', '')
        else:
            user_query = state.user_query
            company_details = state.company_details

        # 基础信息
        context_parts.append(f"用户问题: {user_query}")

        # 公司基础信息（仅供分析师使用）
        if company_details.strip():
            context_parts.append(f"公司基础信息: {company_details}")

        return "\n\n".join(context_parts)

    async def call_llm_with_context(self, state, user_message: str, progress_tracker=None) -> str:
        """调用LLM并处理上下文"""
        try:
            # 确保智能体实例已创建
            self.ensure_agent_created()

            # 记录开始执行（只在没有已存在的running状态agent时才记录）
            if progress_tracker:
                # 检查是否已经有正在运行的同名agent
                should_start_new = True
                if hasattr(progress_tracker, 'session_data'):
                    for agent in progress_tracker.session_data.get("agents", []):
                        if agent.get("agent_name") == self.agent_name and agent.get("status") == "running":
                            should_start_new = False
                            break

                if should_start_new:
                    if hasattr(progress_tracker, 'start_agent'):
                        # 构建系统提示和上下文信息
                        system_prompt = self.get_system_prompt(state)
                        # 全局输出格式规范：连续段落，不使用标题符号/项目符号/编号
                        system_prompt = (
                            system_prompt
                            + "\n\n输出格式要求：请将本次输出写成一篇完整的说明文，使用连续段落表述，不要使用标题符号（如##）、项目符号或编号，保持逻辑清晰、语言连贯。若需输出代码/伪代码，可使用代码块，不受上述限制。"
                        )
                        is_analyst = self.agent_name.endswith('_analyst')
                        if is_analyst:
                            context_prompt = self.build_analyst_context_prompt(state)
                        else:
                            context_prompt = self.build_context_prompt(state)

                        # 新的ProgressManager接口
                        progress_tracker.start_agent(
                            agent_name=self.agent_name,
                            action=f"分析: {user_message}",
                            system_prompt=system_prompt,
                            user_prompt=user_message,
                            context=context_prompt
                        )
                    elif hasattr(progress_tracker, 'log_agent_start'):
                        # 旧的ProgressTracker接口（兼容性）
                        progress_tracker.log_agent_start(self.agent_name, {
                            "user_message_length": len(user_message),
                            "mcp_enabled": self.mcp_enabled,
                            "available_tools_count": len(self.available_tools) if self.available_tools else 0
                        })

            # 开始分析
            print(f"🤖 [{self.agent_name}] 开始分析...")

            # 构建系统提示和上下文（如果之前没有构建的话）
            if 'system_prompt' not in locals():
                system_prompt = self.get_system_prompt(state)
                # 全局输出格式规范：连续段落，不使用标题符号/项目符号/编号
                system_prompt = (
                    system_prompt
                    + "\n\n输出格式要求：请将本次输出写成一篇完整的说明文，使用连续段落表述，不要使用标题符号（如##）、项目符号或编号，保持逻辑清晰、语言连贯。若需输出代码/伪代码，可使用代码块，不受上述限制。"
                )
            if 'context_prompt' not in locals():
                # 检查是否是分析师，如果是则使用专门的分析师上下文
                is_analyst = self.agent_name.endswith('_analyst')
                if is_analyst:
                    context_prompt = self.build_analyst_context_prompt(state)
                else:
                    context_prompt = self.build_context_prompt(state)

            # 将系统和上下文组合成一个系统消息
            system_level_prompt = f"""{system_prompt}

{context_prompt}"""

            # 动态获取当前可用工具（MCP + 本地 RAG，后者独立于 MCP 开关）
            current_tools = self.mcp_manager.get_tools_for_agent(self.agent_name)

            # 打印一次当前LLM关键配置
            try:
                print(
                    f"[LLM CALL] agent={self.agent_name}, model={getattr(self.llm, 'model', getattr(self.llm, 'model_name', None))}, "
                    f"temperature={getattr(self.llm, 'temperature', None)}, max_tokens={getattr(self.llm, 'max_tokens', None)}"
                )
            except Exception as _:
                pass

            # 有任一工具（MCP 或本地 RAG）即走带工具的智能体
            if current_tools:
                print(f"⚡ [{self.agent_name}] 正在调用LLM（带工具，共 {len(current_tools)} 个）...")

                used_tools = False
                try:
                    # 构建简单的消息列表，让框架自动处理工具绑定
                    messages = [
                        {"role": "system", "content": system_level_prompt},
                        {"role": "user", "content": user_message}
                    ]

                    response = await self.agent.ainvoke({
                        "messages": messages
                    })
                    used_tools = True

                    # 解析和显示工具调用信息
                    messages = response.get("messages", [])
                    tool_calls_found = []

                    for msg in messages:
                        # 检查是否是工具调用消息
                        if hasattr(msg, 'tool_calls') and msg.tool_calls:
                            for tool_call in msg.tool_calls:
                                tool_name = tool_call.get('name', 'unknown')
                                tool_args = tool_call.get('args', {})
                                tool_id = tool_call.get('id', 'unknown')

                                print(f"🔧 [{self.agent_name}] 调用工具: {tool_name}")
                                print(f"   参数: {tool_args}")

                                tool_calls_found.append({
                                    'tool_name': tool_name,
                                    'tool_args': tool_args,
                                    'tool_id': tool_id
                                })

                        # 检查是否是工具返回结果消息
                        elif hasattr(msg, 'tool_call_id'):
                            tool_result = getattr(msg, 'content', 'No result')
                            print(f"📋 [{self.agent_name}] 工具返回结果: {str(tool_result)[:200]}...")

                            # 按 tool_call_id 精确匹配（7.4: 旧实现会重复记录，
                            # 一次真实调用被写成 N 条）
                            for tool_call in tool_calls_found:
                                if tool_call.get('tool_id') != getattr(msg, 'tool_call_id', None):
                                    continue
                                if progress_tracker:
                                    progress_tracker.add_mcp_tool_call(
                                        agent_name=self.agent_name,
                                        tool_name=tool_call['tool_name'],
                                        tool_args=tool_call['tool_args'],
                                        tool_result=tool_result
                                    )
                                if isinstance(state, dict):
                                    state.setdefault('mcp_tool_calls', []).append({
                                        'agent_name': self.agent_name,
                                        'tool_name': tool_call['tool_name'],
                                        'tool_args': tool_call['tool_args'],
                                        'tool_result': str(tool_result),
                                        'timestamp': datetime.now().isoformat()
                                    })
                                else:
                                    state.record_tool_call(
                                        agent_name=self.agent_name,
                                        tool_name=tool_call['tool_name'],
                                        tool_args=tool_call['tool_args'],
                                        tool_result=tool_result
                                    )
                                break

                        # 提取最终回复
                        if messages:
                            # 通常最后一个消息是最终的AI回复
                            final_message = messages[-1]
                            if hasattr(final_message, 'content'):
                                result = final_message.content
                            else:
                                result = "(无法提取内容)"
                        else:
                            result = "(未收到消息)"

                except Exception as mcp_error:
                    print(f"⚠️ [{self.agent_name}] MCP工具调用失败，回退到无工具模式: {mcp_error}")
                    # 回退到无工具模式
                    full_prompt = f"""{system_level_prompt}\n\n用户请求: {user_message}"""
                    response = await self.llm.ainvoke([HumanMessage(content=full_prompt)])
                    result = response.content

                self._record_execution(
                    state,
                    action="LLM调用(带工具)" if used_tools else "LLM调用(无工具-回退)",
                    result=result,
                    mcp_used=bool(self.mcp_enabled and used_tools and self.mcp_manager.client),
                )
            else:
                # 如果没有启用MCP工具，直接调用LLM
                print(f"⚡ [{self.agent_name}] 正在调用LLM（无工具）...")
                full_prompt = f"""{system_level_prompt}\n\n用户请求: {user_message}"""
                response = await self.llm.ainvoke([HumanMessage(content=full_prompt)])
                result = response.content

                # 检查最终响应中是否包含工具调用
                if hasattr(response, 'tool_calls') and response.tool_calls:
                    print(f"🔧 [{self.agent_name}] LLM响应包含 {len(response.tool_calls)} 个新的工具调用")

                # 记录执行（7.4: 键名统一为 agent_execution_history，
                # 且一次调用只记一条）
                self._record_execution(
                    state, action="LLM调用(无工具)", result=result, mcp_used=False)

            # 显示分析结果
            print(f"✅ [{self.agent_name}] 分析完成，结果长度: {len(result)} 字符")

            # 记录执行完成
            if progress_tracker:
                if hasattr(progress_tracker, 'complete_agent'):
                    # 修复：传递完整的result内容而不是True
                    progress_tracker.complete_agent(self.agent_name, result, True)
                elif hasattr(progress_tracker, 'log_agent_complete'):
                    # 旧的ProgressTracker接口（兼容性）
                    progress_tracker.log_agent_complete(self.agent_name, result, {
                        "result_length": len(result),
                        "success": True,
                        "mcp_used": self.mcp_enabled and self.available_tools
                    })

            return result

        except Exception as e:
            error_msg = f"LLM调用失败: {str(e)}"
            print(f"❌ 智能体 {self.agent_name} - {error_msg}")
            # 完整堆栈进日志（排障用；会话内仍只存简洁错误串）
            import traceback
            traceback.print_exc()

            # 记录执行失败
            if progress_tracker:
                if hasattr(progress_tracker, 'complete_agent'):
                    # 修复：传递错误信息而不是False
                    progress_tracker.complete_agent(self.agent_name, error_msg, False)
                elif hasattr(progress_tracker, 'log_agent_complete'):
                    # 旧的ProgressTracker接口（兼容性）
                    progress_tracker.log_agent_complete(self.agent_name, error_msg, {
                        "error": error_msg,
                        "success": False
                    })

            if isinstance(state, dict):
                if 'errors' not in state:
                    state['errors'] = []
                state['errors'].append(f"{self.agent_name}: {error_msg}")
            else:
                state.add_error(f"{self.agent_name}: {error_msg}")
            return f"抱歉，处理过程中出现错误: {error_msg}"

    def _record_execution(self, state, action: str, result: str, mcp_used: bool) -> None:
        """记录一次智能体执行（供摘要统计使用）。"""
        record = {
            "agent_name": self.agent_name,
            "action": action,
            "result": result,
            "mcp_used": mcp_used,
            "timestamp": datetime.now().isoformat(),
        }
        if isinstance(state, dict):
            state.setdefault("agent_execution_history", []).append(record)
        else:
            state.record_execution(
                agent_name=self.agent_name, action=action,
                result=result, mcp_used=mcp_used)

    async def call_mcp_tool(self, state, tool_name: str, tool_args: Dict) -> Any:
        """调用MCP工具"""
        if not self.mcp_enabled:
            error_msg = f"智能体 {self.agent_name} 未启用MCP工具"
            print(f"⚠️ {error_msg}")
            if isinstance(state, dict):
                if 'warnings' not in state:
                    state['warnings'] = []
                state['warnings'].append(error_msg)
            else:
                state.add_warning(error_msg)
            return {"error": error_msg}

        try:
            print(f"🔧 [{self.agent_name}] 准备调用工具: {tool_name}")

            result = await self.mcp_manager.call_tool_for_agent(
                agent_name=self.agent_name,
                tool_name=tool_name,
                tool_args=tool_args
            )

            # 记录工具调用
            if isinstance(state, dict):
                if 'mcp_tool_calls' not in state:
                    state['mcp_tool_calls'] = []
                state['mcp_tool_calls'].append({
                    'agent_name': self.agent_name,
                    'tool_name': tool_name,
                    'tool_args': tool_args,
                    'tool_result': result
                })
            else:
                state.add_mcp_tool_call(
                    agent_name=self.agent_name,
                    tool_name=tool_name,
                    tool_args=tool_args,
                    tool_result=result
                )

            # 显示工具调用结果
            result_str = str(result)
            print(f"✅ [{self.agent_name}] 工具 {tool_name} 调用成功，结果长度: {len(result_str)} 字符")

            return result

        except Exception as e:
            error_msg = f"MCP工具调用失败: {str(e)}"
            print(f"❌ [{self.agent_name}] {error_msg}")
            if isinstance(state, dict):
                if 'errors' not in state:
                    state['errors'] = []
                state['errors'].append(f"{self.agent_name}: {error_msg}")
            else:
                state.add_error(f"{self.agent_name}: {error_msg}")
            return {"error": error_msg}

    def get_agent_info(self) -> Dict[str, Any]:
        """获取智能体信息"""
        return {
            "name": self.agent_name,
            "role_description": self.role_description,
            "mcp_enabled": self.mcp_enabled,
            "available_tools_count": len(self.available_tools),
            "available_tools": [tool.name for tool in self.available_tools] if self.available_tools else []
        }

    def validate_state(self, state) -> bool:
        """验证状态有效性"""
        # 处理状态可能是字典或AgentState对象的情况
        if isinstance(state, dict):
            user_query = state.get('user_query', '')
            if not user_query:
                if 'errors' not in state:
                    state['errors'] = []
                state['errors'].append(f"{self.agent_name}: 缺少用户查询信息")
                return False
        else:
            if not state.user_query:
                state.add_error(f"{self.agent_name}: 缺少用户查询信息")
                return False

        return True

    def format_output(self, content: str, state) -> str:
        """格式化输出内容"""
        # 处理状态可能是字典或AgentState对象的情况
        if isinstance(state, dict):
            user_query = state.get('user_query', '')
        else:
            user_query = state.user_query

        formatted_content = f"""
=== {self.agent_name} 分析报告 ===
时间: {datetime.now().strftime('%Y%m%d %H:%M:%S')}
用户问题: {user_query}
MCP工具: {'启用' if self.mcp_enabled else '禁用'}

{content}

=== 报告结束 ===
"""
        return formatted_content.strip()
