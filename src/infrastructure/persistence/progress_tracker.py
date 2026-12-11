# -*- coding: utf-8 -*-
"""会话进度跟踪与持久化（写入 data/dump/session_*.json）。

对应原项目: src/progress_tracker.py 整体迁入，逐字保留写入格式与打印行为。
唯一差异: dump 目录显式指向项目根的 data/dump/（原实现为 src 包旁的 dump/），
保证与原项目写出的会话文件互通（黄金样本对比的基础）。
"""

import json
import os
import uuid
from datetime import datetime
from typing import Dict, Any, Optional

from src.infrastructure.persistence.json_session_repository import JsonSessionRepository


class ProgressTracker:
    """简化的进度跟踪器 - 输出核心agent结果并保存到JSON"""
    
    def __init__(self, session_id: str = None, user_id: Optional[str] = None):
        # 生成强唯一的会话ID：微秒 + UUID短码，避免并发同秒冲突
        self.session_id = session_id or f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:8]}"
        self.user_id = user_id
        self.current_stage = ""
        self.current_agent = ""
        
        # 初始化dump文件夹和JSON文件
        self.dump_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "data", "dump")
        os.makedirs(self.dump_dir, exist_ok=True)
        self.json_file = os.path.join(self.dump_dir, f"session_{self.session_id}.json")
        # 写入统一走仓储（7.4），避免与 JsonSessionRepository 两套写逻辑
        self._repo = JsonSessionRepository(self.dump_dir)
        
        # 初始化JSON数据结构
        self.session_data = {
            "session_id": self.session_id,
            "user_id": user_id,
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "status": "active",
            "user_query": "",
            "active_agents": [],
            "stages": [],
            "agents": [],
            "actions": [],
            "mcp_calls": [],
            "errors": [],
            "warnings": [],
            "final_results": {}
        }
        
        # 首次写入时确保原子创建，若意外存在则重新生成ID
        self._init_json_file()
        print(f"🚀 会话开始: {self.session_id}")
    
    def _init_json_file(self):
        """原子创建JSON文件，避免并发命名冲突。"""
        try:
            # 尝试独占创建；如已存在则换一个ID
            while True:
                try:
                    with open(self.json_file, 'x', encoding='utf-8') as f:
                        json.dump(self.session_data, f, ensure_ascii=False, indent=2)
                    break
                except FileExistsError:
                    # 极小概率碰撞，重生成ID与路径
                    self.session_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:8]}"
                    self.json_file = os.path.join(self.dump_dir, f"session_{self.session_id}.json")
        except Exception as e:
            print(f"❌ 初始化JSON失败: {e}")

    def _save_json(self):
        """保存数据：统一委托 JsonSessionRepository（原子写 + 重试）。"""
        self.session_data["updated_at"] = datetime.now().isoformat()
        try:
            self._repo.save_session(self.session_data)
        except Exception as e:
            print(f"❌ 保存会话 JSON 失败: {e}")
    
    def update_user_query(self, query: str):
        """更新用户查询"""
        self.session_data["user_query"] = query
        self._save_json()
        print(f"📝 用户查询: {query}")

    def set_active_agents(self, active_agents):
        """记录本轮启用的智能体列表"""
        try:
            self.session_data["active_agents"] = list(active_agents or [])
            self._save_json()
        except Exception:
            pass
    
    def start_stage(self, stage_name: str, description: str = ""):
        """开始新阶段"""
        self.current_stage = stage_name
        stage_data = {
            "stage_name": stage_name,
            "description": description,
            "start_time": datetime.now().isoformat()
        }
        self.session_data["stages"].append(stage_data)
        self._save_json()
        print(f"📍 阶段开始: {stage_name}")
        if description:
            print(f"   描述: {description}")
    
    def start_agent(self, agent_name: str, action: str = "", system_prompt: str = "", user_prompt: str = "", context: str = ""):
        """开始智能体工作"""
        self.current_agent = agent_name
        agent_data = {
            "agent_name": agent_name,
            "action": action,
            "start_time": datetime.now().isoformat(),
            "status": "running",
            "result": "",
            "system_prompt": system_prompt,
            "user_prompt": user_prompt, 
            "context": context
        }
        self.session_data["agents"].append(agent_data)
        self._save_json()
        print(f"🤖 智能体开始工作: {agent_name}")
        if action:
            print(f"   执行: {action}")
    
    def complete_agent(self, agent_name: str, result: str = "", success: bool = True):
        """完成智能体工作"""
        # 更新对应的agent记录
        for agent in self.session_data["agents"]:
            if agent["agent_name"] == agent_name and agent["status"] == "running":
                agent["status"] = "completed" if success else "failed"
                agent["result"] = result
                agent["end_time"] = datetime.now().isoformat()
                break
        
        self._save_json()
        status = "✅ 成功" if success else "❌ 失败"
        print(f"🏁 智能体完成: {agent_name} - {status}")
        
        # 输出完整的agent结果内容
        if result:
            print(f"\n📋 {agent_name} 输出结果:")
            print("=" * 50)
            print(result)
            print("=" * 50)
    
    def add_agent_action(self, agent_name: str, action: str, details: Dict[str, Any] = None):
        """添加智能体行动记录"""
        action_data = {
            "agent_name": agent_name,
            "action": action,
            "details": details or {},
            "timestamp": datetime.now().isoformat()
        }
        self.session_data["actions"].append(action_data)
        self._save_json()
        print(f"🔄 {agent_name}: {action}")
    
    def add_mcp_tool_call(self, agent_name: str, tool_name: str, tool_args: Dict, tool_result: Any):
        """记录MCP工具调用"""
        mcp_data = {
            "agent_name": agent_name,
            "tool_name": tool_name,
            "tool_args": tool_args,
            "tool_result": str(tool_result),
            "timestamp": datetime.now().isoformat()
        }
        self.session_data["mcp_calls"].append(mcp_data)
        self._save_json()
        print(f"🔧 {agent_name} 调用工具: {tool_name}")
    
    def update_global_state(self, state_key: str, state_value: Any):
        """更新全局状态"""
        pass  # 简化：不再保存状态
    
    def update_debate_state(self, debate_type: str, debate_data: Dict[str, Any]):
        """更新辩论状态"""
        print(f"🗣️ 辩论更新: {debate_type} - 轮次 {debate_data.get('count', 0)}")
    
    def add_error(self, error_msg: str, agent_name: str = None):
        """添加错误记录"""
        error_data = {
            "error_msg": error_msg,
            "agent_name": agent_name or "",
            "timestamp": datetime.now().isoformat()
        }
        self.session_data["errors"].append(error_data)
        self._save_json()
        if agent_name:
            print(f"❌ {agent_name} 错误: {error_msg}")
        else:
            print(f"❌ 错误: {error_msg}")
    
    def add_warning(self, warning_msg: str, agent_name: str = None):
        """添加警告记录"""
        warning_data = {
            "warning_msg": warning_msg,
            "agent_name": agent_name or "",
            "timestamp": datetime.now().isoformat()
        }
        self.session_data["warnings"].append(warning_data)
        self._save_json()
        if agent_name:
            print(f"⚠️ {agent_name} 警告: {warning_msg}")
        else:
            print(f"⚠️ 警告: {warning_msg}")
    
    def set_final_results(self, results: Dict[str, Any]):
        """设置最终结果"""
        self.session_data["final_results"] = results
        self.session_data["status"] = "completed"
        self._save_json()
        print(f"🏁 会话完成")
        print("\n📊 最终结果:")
        print("=" * 60)
        for key, value in results.items():
            print(f"{key}: {value}")
        print("=" * 60)
    
    def log_workflow_start(self, workflow_info: Dict[str, Any]):
        """记录工作流开始"""
        print(f"🚀 工作流开始: {workflow_info.get('user_query', '')}")
    
    def log_workflow_completion(self, completion_info: Dict[str, Any]):
        """记录工作流完成"""
        status = "成功" if completion_info.get("success", False) else "失败"
        print(f"🏁 工作流完成: {status}")
    
    def log_agent_start(self, agent_name: str, context: Dict[str, Any] = None):
        """记录智能体开始工作"""
        self.start_agent(agent_name, context.get("action", "") if context else "")
    
    def log_agent_complete(self, agent_name: str, result: Any = None, context: Dict[str, Any] = None):
        """记录智能体完成工作"""
        result_str = str(result) if result else ""
        success = context.get("success", True) if context else True
        self.complete_agent(agent_name, result_str, success)
    
    def log_llm_call(self, agent_name: str, prompt_preview: str, context: Dict[str, Any] = None):
        """记录LLM调用"""
        self.add_agent_action(agent_name, "LLM调用")
    
    def log_error(self, agent_name: str, error: str, context: Dict[str, Any] = None):
        """记录错误"""
        self.add_error(error, agent_name)
    
    def get_session_summary(self) -> Dict[str, Any]:
        """获取会话摘要"""
        return {"session_id": self.session_id}