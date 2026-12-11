"""仓储接口: 分析会话的查询与持久化抽象。

领域层只定义接口与只读数据结构，实现在 infrastructure/persistence。
当前 JSON 实现的存储格式与原项目 data/dump/*.json 保持字段级兼容。

阶段说明:
- 阶段 2: 读取路径（list/find/load/delete）先行；分析过程的写入仍走
  原 ProgressTracker（转发期）。
- 阶段 4: 写入路径迁入本接口（save）。

返回值说明: 当前以 dict 承载会话原始记录（读模型），避免过早绑定
尚未成型的聚合；阶段 4 领域聚合就位后，find_by_id 将返回聚合对象。
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class SessionSummary:
    """会话摘要（值对象）: 列表/进度展示所需的只读信息。

    derived_status 是面向展示的推断状态（completed/cancelled/running/原始值），
    推断规则属查询逻辑，实现在基础设施层，规则与原 Web 前端保持一致。
    """

    path: str                          # 会话文件路径（JSON 后端为文件路径，MySQL 后端为 mysql:// 路径）
    session_id: str
    user_query: str
    status: str                        # 文件中的原始状态
    derived_status: str                # 推断状态: completed/cancelled/running/其他
    completed_agents: int
    total_agents: int
    progress: float                    # 0-100
    created_at: Optional[datetime]     # 解析失败时为 None
    mtime: float                       # 文件修改时间戳

    def to_dict(self) -> Dict[str, Any]:
        """序列化（缓存用）。"""
        return {
            "path": self.path, "session_id": self.session_id,
            "user_query": self.user_query, "status": self.status,
            "derived_status": self.derived_status,
            "completed_agents": self.completed_agents,
            "total_agents": self.total_agents,
            "progress": self.progress,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "mtime": self.mtime,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SessionSummary":
        """反序列化（缓存命中时重建）。"""
        created = None
        if d.get("created_at"):
            try:
                created = datetime.fromisoformat(d["created_at"])
            except (TypeError, ValueError):
                created = None
        return cls(
            path=d["path"], session_id=d["session_id"],
            user_query=d.get("user_query", ""), status=d.get("status", ""),
            derived_status=d.get("derived_status", ""),
            completed_agents=int(d.get("completed_agents", 0)),
            total_agents=int(d.get("total_agents", 0)),
            progress=float(d.get("progress", 0)),
            created_at=created, mtime=float(d.get("mtime", 0)),
        )


class SessionRepository(ABC):
    """分析会话仓储接口。"""

    @abstractmethod
    def list_sessions(self, user_id: Optional[str] = None) -> List[SessionSummary]:
        """列出会话摘要，按修改时间降序。

        user_id 非空时只返回该用户的会话；None 表示不筛选（内部/匿名模式）。
        """

    @abstractmethod
    def load_session(self, path: str) -> Optional[Dict[str, Any]]:
        """按路径加载完整会话记录；文件不存在或解析失败返回 None。"""

    @abstractmethod
    def save_session(self, data: Dict[str, Any]) -> str:
        """保存完整会话记录，返回文件路径。（阶段 4 接管写入路径）"""

    @abstractmethod
    def delete_session(self, path: str) -> bool:
        """删除会话文件，返回是否删除成功。"""
