"""持久化实现: 会话 JSON 仓储。

对应原项目: src/core/data_persistence.py 的读取部分 + 原 web_app.py 中
散落的会话文件扫描/状态推断逻辑（get_all_sessions_progress 等）。

兼容性承诺: 可无损读取原项目 ProgressTracker 写出的 data/dump/session_*.json；
本类 save_session 写出的文件同样能被原项目 Web 前端读取。
"""

import json
import os
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from src.domain.repository.session_repository import (
    SessionRepository,
    SessionSummary,
)

# 状态推断规则与原 web_app.get_all_sessions_progress 逐字一致
_COMPLETED = "completed"
_CANCELLED = "cancelled"
_RUNNING = "running"


class JsonSessionRepository(SessionRepository):
    """以 JSON 文件为存储的会话仓储。"""

    def __init__(self, dump_dir: str = "data/dump"):
        self.dump_dir = dump_dir

    # ----- 查询 -----

    def list_sessions(self, user_id: Optional[str] = None) -> List[SessionSummary]:
        """扫描 dump 目录全部 session_*.json，按修改时间降序返回摘要。"""
        summaries: List[SessionSummary] = []
        try:
            if not os.path.isdir(self.dump_dir):
                return []
            for name in os.listdir(self.dump_dir):
                if not (name.startswith("session_") and name.endswith(".json")):
                    continue
                path = os.path.join(self.dump_dir, name)
                try:
                    data = self._read_json(path)
                    if data is None:
                        continue
                    if user_id is not None and data.get("user_id") != user_id:
                        continue
                    summaries.append(self._to_summary(path, data))
                except Exception:
                    continue
        except Exception:
            return []

        summaries.sort(key=lambda s: s.mtime, reverse=True)
        return summaries

    def load_session(self, path: str) -> Optional[Dict[str, Any]]:
        """按路径加载完整会话记录。"""
        return self._read_json(path)

    # ----- 写入 / 删除 -----

    def save_session(self, data: Dict[str, Any]) -> str:
        """保存会话记录（原子覆盖写）。文件名取自 session_id 字段。

        Windows 下目标文件可能正被前端读取，os.replace 会短暂报
        PermissionError；重试后仍失败则退化为直接覆盖，保证进度不丢。
        """
        session_id = str(data.get("session_id") or datetime.now().strftime("%Y%m%d_%H%M%S"))
        path = os.path.join(self.dump_dir, f"session_{session_id}.json")
        os.makedirs(self.dump_dir, exist_ok=True)
        tmp_path = f"{path}.{uuid.uuid4().hex}.tmp"

        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            return path

        for i in range(6):  # 约 1.5 秒内重试
            try:
                os.replace(tmp_path, path)
                return path
            except PermissionError:
                time.sleep(0.25 * (i + 1))
            except Exception:
                break

        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        finally:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
        return path

    def delete_session(self, path: str) -> bool:
        """删除会话文件。"""
        try:
            os.remove(path)
            return True
        except OSError:
            return False

    # ----- 内部工具 -----

    @staticmethod
    def _read_json(path: str) -> Optional[Dict[str, Any]]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def _to_summary(self, path: str, data: Dict[str, Any]) -> SessionSummary:
        """文件记录 → 摘要。进度与状态推断规则与原 web_app 逐字一致。"""
        agents = data.get("agents", [])
        total_agents = len(data.get("active_agents", [])) or 15
        completed_agents = len([a for a in agents if a.get("status") == "completed"])
        progress = (completed_agents / total_agents) * 100 if total_agents > 0 else 0

        raw_status = (data.get("status") or "").lower()
        if raw_status == _COMPLETED or completed_agents >= total_agents:
            derived = _COMPLETED
        elif raw_status == _CANCELLED:
            derived = _CANCELLED
        else:
            if any((a.get("status") or "").lower() == _RUNNING for a in agents):
                derived = _RUNNING
            elif agents and completed_agents < total_agents:
                derived = _RUNNING
            else:
                derived = raw_status or "unknown"

        created_at_raw = data.get("created_at", "")
        created_at: Optional[datetime]
        try:
            created_at = (
                datetime.fromisoformat(created_at_raw.replace("Z", "+00:00"))
                if created_at_raw
                else datetime.fromtimestamp(os.path.getmtime(path))
            )
        except Exception:
            created_at = datetime.fromtimestamp(os.path.getmtime(path))

        return SessionSummary(
            path=path,
            session_id=data.get("session_id", os.path.splitext(os.path.basename(path))[0]),
            user_query=(data.get("user_query") or "").strip(),
            status=raw_status,
            derived_status=derived,
            completed_agents=completed_agents,
            total_agents=total_agents,
            progress=progress,
            created_at=created_at,
            mtime=os.path.getmtime(path),
        )
