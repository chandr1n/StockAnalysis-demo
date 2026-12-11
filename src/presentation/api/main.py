#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI 服务: 把应用层用例暴露为 HTTP 接口（M1）。

路由一览（交互文档: 启动后访问 /docs）:
    GET  /healthz                        健康检查
    GET  /api/status                     系统状态（MCP/LLM/轮次/会话数）
    GET  /api/rag/status                 RAG 状态（开关/模型/Milvus 块数）
    POST /api/analysis                   提交分析任务 → task_id
    GET  /api/analysis/{task_id}         任务状态与进度
    POST /api/analysis/{task_id}/cancel  请求取消
    GET  /api/sessions                   历史会话列表
    GET  /api/sessions/{session_id}      会话详情（完整 JSON）
    GET  /api/export/{session_id}?fmt=   导出报告（md/pdf/docx）

启动:
    uvicorn src.presentation.api.main:app --host 0.0.0.0 --port 8000
"""

import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

# Windows 控制台默认 GBK，业务打印含 emoji 会抛 UnicodeEncodeError 导致任务失败。
# 统一强制标准输出/错误为 UTF-8（无法转义的字符替换而非报错）。
for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream and getattr(_stream, "encoding", "utf-8").lower() not in ("utf-8", "utf8"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

load_dotenv()

from src.application.dto import AnalyzeStockCommand  # noqa: E402
from src.application.rag_service import get_rag_status  # noqa: E402
from src.application.report_export_use_case import ReportExportUseCase  # noqa: E402
from src.application.session_query_service import get_session_query_service  # noqa: E402
from src.application.system_status_service import get_system_status  # noqa: E402
from src.application.task_service import get_task_service  # noqa: E402
from src.presentation.api.auth import get_current_user, router as auth_router  # noqa: E402

app = FastAPI(
    title="TradingAgents-MCPmode API（DDD 版）",
    version="0.1.0",
    description="多智能体交易分析系统的 HTTP 接口（M1 骨架）",
)

# CORS: 允许 Vue 开发服务器（vite 默认 5173）跨域调用；上线收紧为实际域名
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_dump_dir = os.path.join(_PROJECT_ROOT, "data", "dump")

app.include_router(auth_router)


# ============================================================
# 健康检查
# ============================================================
@app.get("/healthz", tags=["system"])
def healthz():
    return {"status": "ok"}


# ============================================================
# 系统状态
# ============================================================
@app.get("/api/status", tags=["system"])
def api_status(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """系统状态: MCP 开关/连接、LLM 配置、辩论轮次、会话数、任务并发。"""
    return get_system_status(session_dir=_dump_dir).__dict__ | {
        "max_concurrent": int(os.getenv("MAX_CONCURRENT_ANALYSIS", "2")),
        "user": user,
    }


@app.get("/api/rag/status", tags=["system"])
def rag_status(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """RAG 状态: 开关、开放名单、embedding 模型、Milvus 块数/会话数。

    只读探测，不加载 embedding 模型（避免 API 进程占用 2.5GB 内存）。
    Milvus 不可达时返回 available=false 而非 5xx。
    """
    try:
        return get_rag_status()
    except Exception as e:  # noqa: BLE001
        return {"enabled": False, "error": str(e)}


# ============================================================
# 分析任务
# ============================================================
class AnalysisRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="分析查询，如：分析苹果公司股票")
    invest_rounds: Optional[int] = Field(default=None, ge=0, le=10, description="投资辩论轮次（默认取环境变量）")
    risk_rounds: Optional[int] = Field(default=None, ge=0, le=9, description="风险辩论轮次（默认取环境变量）")


@app.post("/api/analysis", tags=["analysis"])
def submit_analysis(req: AnalysisRequest,
                    user: Dict[str, Any] = Depends(get_current_user)):
    """提交分析任务，立即返回 task_id（异步执行，用 GET 轮询状态）。"""
    try:
        task = get_task_service().submit(
            req.query, invest_rounds=req.invest_rounds,
            risk_rounds=req.risk_rounds, user_id=user["user_id"])
    except RuntimeError as e:
        raise HTTPException(status_code=429, detail=str(e))
    return {"task_id": task["task_id"], "status": task["status"]}


@app.get("/api/analysis/{task_id}", tags=["analysis"])
def analysis_status(task_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    task = get_task_service().get(task_id, user_id=user["user_id"])
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@app.get("/api/tasks", tags=["analysis"])
def list_tasks(limit: int = Query(default=20, ge=1, le=100),
               user: Dict[str, Any] = Depends(get_current_user)):
    """最近的任务列表（只返回当前用户的任务）。"""
    return get_task_service().list(limit, user_id=user["user_id"])


@app.post("/api/analysis/{task_id}/cancel", tags=["analysis"])
def cancel_analysis(task_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    if not get_task_service().cancel(task_id, user_id=user["user_id"]):
        raise HTTPException(status_code=404, detail="任务不存在或已结束")
    return {"task_id": task_id, "status": "cancelling"}


# ============================================================
# 历史会话
# ============================================================
@app.get("/api/sessions", tags=["sessions"])
def list_sessions(limit: int = Query(default=20, ge=1, le=100),
                  user: Dict[str, Any] = Depends(get_current_user)):
    sessions = get_session_query_service().list_sessions(
        user_id=user["user_id"])[:limit]
    return [
        {
            "session_id": s.session_id,
            "query": s.user_query,
            "status": s.status,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "progress": s.progress,
            "completed_agents": s.completed_agents,
            "total_agents": s.total_agents,
        }
        for s in sessions
    ]


@app.get("/api/sessions/{session_id}", tags=["sessions"])
def get_session(session_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    svc = get_session_query_service()
    for s in svc.list_sessions(user_id=user["user_id"]):
        if s.session_id == session_id:
            data = svc.load_session(s.path)
            if data is None:
                break
            return data
    raise HTTPException(status_code=404, detail="会话不存在")


# ============================================================
# 报告导出
# ============================================================
_FMT_MEDIA = {
    "md": ("text/markdown", ".md"),
    "pdf": ("application/pdf", ".pdf"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
}


@app.get("/api/export/{session_id}", tags=["sessions"])
def export_report(session_id: str, fmt: str = Query(default="md", pattern="^(md|pdf|docx)$"),
                  key_agents_only: bool = False,
                  user: Dict[str, Any] = Depends(get_current_user)):
    """导出会话报告。注意 pdf/docx 转换较慢（数秒）。"""
    target = None
    for s in get_session_query_service().list_sessions(user_id=user["user_id"]):
        if s.session_id == session_id:
            target = s.path
            break
    if target is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    uc = ReportExportUseCase()
    if fmt == "md":
        out = uc.export_markdown(target, key_agents_only=key_agents_only)
    elif fmt == "pdf":
        out = uc.export_pdf(target, key_agents_only=key_agents_only)
    else:
        out = uc.export_docx(target, key_agents_only=key_agents_only)

    if not out or not os.path.exists(out):
        raise HTTPException(status_code=500, detail="导出失败")
    media, _ = _FMT_MEDIA[fmt]
    return FileResponse(out, media_type=media, filename=Path(out).name)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
else:
    # 若存在前端构建产物（src/presentation/frontend/dist），由本服务直接托管——
    # 上线单服务即可同时提供页面与 API。挂在所有 API 路由之后。
    _dist = os.path.join(_PROJECT_ROOT, "src", "presentation", "frontend", "dist")
    if os.path.isdir(_dist):
        app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
