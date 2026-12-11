#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""极简监控台前端: 清晰展示执行流程与各服务状态（HTTP 客户端版）。

本前端不接触任何业务代码——全部数据经 FastAPI 接口获取:
    API 地址: 环境变量 TA_API_BASE（默认 http://127.0.0.1:8000）
    启动 API: uvicorn src.presentation.api.main:app --port 8000
    启动本页: streamlit run src/presentation/web/app_simple.py --server.port 8502

页面结构:
- 🩺 服务状态（6 个状态块 + 权限明细）
- 🎛️ 控制（提交任务 → 轮询状态 → 取消）
- 🎯 最终决策（独立置顶）
- 🧭 执行流程（左侧阶段导航 + 右侧详情）
"""

import os
from typing import Any, Dict, List, Optional, Tuple

import httpx
import streamlit as st

API_BASE = os.getenv("TA_API_BASE", "http://127.0.0.1:8000")
_TIMEOUT = 10.0

st.set_page_config(page_title="流程监控台 - TradingAgents DDD", page_icon="🛰️", layout="wide")

# ===== 执行流水线的固定顺序（与 domain/service/workflow_policy 一致） =====
PIPELINE = [
    ("第0阶段 公司概述", ["company_overview_analyst"]),
    ("第1阶段 分析师并行", ["market_analyst", "sentiment_analyst", "news_analyst",
                    "fundamentals_analyst", "shareholder_analyst", "product_analyst"]),
    ("第2阶段 投资辩论", ["bull_researcher", "bear_researcher"]),
    ("第3阶段 管理层", ["research_manager", "trader"]),
    ("第4阶段 风险辩论", ["aggressive_risk_analyst", "safe_risk_analyst", "neutral_risk_analyst"]),
    ("第5阶段 最终决策", ["risk_manager"]),
]

DISPLAY = {
    "company_overview_analyst": "公司概述分析师", "market_analyst": "市场分析师",
    "sentiment_analyst": "情绪分析师", "news_analyst": "新闻分析师",
    "fundamentals_analyst": "基本面分析师", "shareholder_analyst": "股东分析师",
    "product_analyst": "产品分析师", "bull_researcher": "看涨研究员",
    "bear_researcher": "看跌研究员", "research_manager": "研究经理",
    "trader": "交易员", "aggressive_risk_analyst": "激进风险分析师",
    "safe_risk_analyst": "保守风险分析师", "neutral_risk_analyst": "中性风险分析师",
    "risk_manager": "风险经理",
}

STATUS_ICON = {"completed": "✅", "running": "🔄", "failed": "❌"}
PENDING_ICON = "⏳"


# ===== API 客户端 =====
def _token() -> str:
    return st.session_state.get("token") or os.getenv("TA_API_TOKEN", "")


def _headers() -> Dict[str, str]:
    token = _token()
    return {"Authorization": f"Bearer {token}"} if token else {}


def _get(path: str) -> Optional[Any]:
    try:
        r = httpx.get(f"{API_BASE}{path}", timeout=_TIMEOUT, headers=_headers())
        return r.json() if r.status_code == 200 else None
    except httpx.HTTPError:
        return None


def _post(path: str, body: Optional[Dict] = None) -> Tuple[Optional[Any], int]:
    try:
        r = httpx.post(f"{API_BASE}{path}", json=body or {}, timeout=_TIMEOUT,
                       headers=_headers())
        return (r.json() if r.status_code != 204 else None), r.status_code
    except httpx.HTTPError:
        return None, 0


def _login_form():
    """登录/注册表单（仅在 API 开启认证且未登录时显示）。"""
    st.subheader("🔐 登录")
    mode = st.radio("账号", ["登录", "注册"], horizontal=True)
    with st.form("auth_form"):
        username = st.text_input("用户名", placeholder="3~32 位字母/数字/下划线/中文")
        password = st.text_input("密码", type="password", placeholder="至少 8 位")
        submitted = st.form_submit_button("提交")
    if submitted:
        path = "/api/auth/register" if mode == "注册" else "/api/auth/login"
        data, code = _post(path, {"username": username.strip(), "password": password})
        if code == 200 and data and data.get("token"):
            st.session_state["token"] = data["token"]
            st.rerun()
        else:
            st.error((data or {}).get("detail") or "登录失败")


def api_alive() -> bool:
    return _get("/healthz") is not None


# ===== 会话状态 =====
for key, default in {"task_id": None, "last_error": None}.items():
    if key not in st.session_state:
        st.session_state[key] = default


# ============================================================
# 1. 服务状态面板
# ============================================================
def _status_block(col, title: str, value: str, detail: str = "", icon: str = ""):
    """带边框的状态块: 标题一行、大字状态一行、灰色详情一行，文本不截断。"""
    with col.container(border=True):
        st.markdown(f"**{icon} {title}**")
        st.markdown(f"### {value}")
        if detail:
            st.caption(detail)


def render_services(status: Dict[str, Any]):
    st.subheader("🩺 服务状态")

    row1 = st.columns(3)
    _status_block(row1[0], "MCP 总开关",
                  "🟢 开启" if status.get("mcp_enabled") else "⛔ 关闭（省钱模式）",
                  "MCP_ENABLED=false 时不连接数据服务器" if not status.get("mcp_enabled") else "数据调用正常发起",
                  "🛰️")
    _status_block(row1[1], "MCP 连接 / 工具",
                  "✅ 已连接" if status.get("mcp_total_tools", 0) > 0 else "❌ 未连接",
                  f"发现 {status.get('mcp_total_tools', 0)} 个工具（call_tool / search_tool）",
                  "🔌")
    _status_block(row1[2], "LLM 模型",
                  status.get("llm_model") or "未配置",
                  status.get("llm_base_url") or "",
                  "🧠")

    row2 = st.columns(3)
    _status_block(row2[0], "辩论轮次（默认）",
                  f"投资 {status.get('max_debate_rounds')} 轮",
                  f"风险辩论 {status.get('max_risk_debate_rounds')} 轮",
                  "🌀")
    _status_block(row2[1], "会话存储",
                  f"{status.get('session_count', 0)} 个会话",
                  "目录: data/dump/（数据库版 M3 后替换）",
                  "💾")
    perms: Dict[str, bool] = status.get("agent_permissions", {})
    on_agents = sum(1 for v in perms.values() if v)
    _status_block(row2[2], "智能体 MCP 权限",
                  f"{on_agents} / {len(perms)} 开启",
                  "运行任务并发上限: " + str(status.get("max_concurrent", "?")),
                  "🔑")

    with st.expander("智能体 MCP 权限明细", expanded=False):
        st.dataframe(
            [{"智能体": DISPLAY[k], "MCP 权限": "✅ 开" if perms.get(k) else "· 关"}
             for k in DISPLAY if k in perms] or [{"智能体": "-", "MCP 权限": "-"}],
            width="stretch", hide_index=True,
        )


# ============================================================
# 2. 最终决策（独立置顶）
# ============================================================
def render_final_decision(data: Optional[Dict[str, Any]]):
    st.subheader("🎯 最终决策")
    fr = (data or {}).get("final_results", {}).get("final_state", {})
    decision = fr.get("final_trade_decision") if fr else None
    if not decision:
        st.info("尚无最终决策。完成一次完整分析后显示于此。")
        return
    with st.container(border=True):
        st.caption(f"会话状态: {(data or {}).get('status', '')}　|　"
                   f"更新时间: {str((data or {}).get('updated_at', ''))[:19]}")
        st.markdown(decision)


# ============================================================
# 3. 执行流程流水线
# ============================================================
def _agent_row(name: str, agent: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not agent:
        return {"智能体": DISPLAY[name], "状态": "⏳ 待执行", "开始": "", "结束": "", "结果字数": 0}
    status = agent.get("status", "")
    icon = STATUS_ICON.get(status, "⏳")
    return {
        "智能体": DISPLAY[name],
        "状态": f"{icon} {status or '未知'}",
        "开始": str(agent.get("start_time") or "")[11:19],
        "结束": str(agent.get("end_time") or "")[11:19],
        "结果字数": len(agent.get("result") or ""),
    }


def _agent_status_line(agent: Optional[Dict[str, Any]]) -> str:
    if not agent:
        return f"{PENDING_ICON} 待执行"
    status = agent.get("status", "")
    icon = STATUS_ICON.get(status, "⏳")
    line = f"{icon} {status or '未知'}"
    if agent.get("start_time"):
        t = str(agent["start_time"])[11:19]
        line += f"（{t}"
        if agent.get("end_time"):
            line += f" → {str(agent['end_time'])[11:19]}"
        line += "）"
    if status == "completed" and agent.get("result"):
        line += f"　结果 {len(agent['result'])} 字"
    return line


def _agent_detail(name: str, agent: Optional[Dict[str, Any]]):
    with st.container(border=True):
        c1, c2 = st.columns([2, 3])
        c1.markdown(f"**{DISPLAY[name]}**")
        c2.markdown(_agent_status_line(agent))
        result = (agent or {}).get("result") or ""
        if result and (agent or {}).get("status") == "completed":
            with st.expander("查看结果", expanded=False):
                st.markdown(result)


def _stage_progress(names: list, agents: Dict[str, Any]) -> str:
    done = sum(1 for n in names if (agents.get(n) or {}).get("status") == "completed")
    running = any((agents.get(n) or {}).get("status") == "running" for n in names)
    failed = any((agents.get(n) or {}).get("status") == "failed" for n in names)
    if running:
        return f"🔄 {done}/{len(names)}"
    if failed:
        return f"❌ {done}/{len(names)}"
    if done == len(names):
        return f"✅ {done}/{len(names)}"
    if done > 0:
        return f"⏳ {done}/{len(names)}"
    return f"· 0/{len(names)}"


def render_pipeline(data: Optional[Dict[str, Any]]):
    st.subheader("🧭 执行流程")
    if not data:
        st.info("尚无会话。输入查询并点击「开始分析」后，此处实时显示 15 个智能体的执行状态。")
        return

    agents = {a.get("agent_name"): a for a in data.get("agents", []) if a.get("agent_name")}
    completed = sum(1 for a in agents.values() if a.get("status") == "completed")
    total = len(data.get("active_agents", [])) or 15
    st.progress(min(completed / total, 1.0), text=f"完成 {completed}/{total}")

    nav, detail = st.columns([3, 9])

    with nav:
        options = ["📊 总览"] + [
            f"{name}\n{_stage_progress(names, agents)}" for name, names in PIPELINE
        ]
        choice = st.radio("执行阶段", options, label_visibility="collapsed")
        idx = options.index(choice)

    with detail:
        if idx == 0:
            rows = []
            for _, names in PIPELINE:
                for name in names:
                    rows.append(_agent_row(name, agents.get(name)))
            st.dataframe(rows, width="stretch", hide_index=True)

            fr = data.get("final_results", {}).get("final_state", {})
            if fr:
                inv = fr.get("investment_debate_state", {})
                risk = fr.get("risk_debate_state", {})
                m1, m2, m3 = st.columns(3)
                m1.metric("投资辩论发言", inv.get("count", 0))
                m2.metric("风险辩论发言", risk.get("count", 0))
                m3.metric("MCP 工具调用", len(fr.get("mcp_tool_calls", [])))
        else:
            stage_name, names = PIPELINE[idx - 1]
            st.markdown(f"**{stage_name}**　{_stage_progress(names, agents)}")
            for name in names:
                _agent_detail(name, agents.get(name))


# ============================================================
# 4. 控制区（提交/取消——不自动刷新，交互不被打断）
# ============================================================
def render_control():
    st.subheader("🎛️ 控制")

    query = st.text_input("分析查询", placeholder="例如：分析苹果公司股票", key="q")
    c1, c2 = st.columns(2)
    inv = c1.slider("投资辩论轮次", 0, 10, int(os.getenv("MAX_DEBATE_ROUNDS", "1")))
    risk = c2.slider("风险辩论轮次", 0, 9, int(os.getenv("MAX_RISK_DEBATE_ROUNDS", "1")))

    running = bool(st.session_state.get("task_running"))
    b1, b2, b3 = st.columns(3)
    if b1.button("🚀 开始分析", use_container_width=True,
                 disabled=running or not query.strip(), type="primary"):
        body, code = _post("/api/analysis", {"query": query.strip(),
                                             "invest_rounds": inv, "risk_rounds": risk})
        if code == 200:
            st.session_state.task_id = body["task_id"]
            st.session_state.task_running = True
            st.session_state.last_error = None
        elif code == 429:
            st.session_state.last_error = body.get("detail", "并发已达上限")
        else:
            st.session_state.last_error = body.get("detail", f"提交失败（HTTP {code}）")
        st.rerun()
    if b1.button("⏹️ 停止分析", use_container_width=True, disabled=not running):
        _post(f"/api/analysis/{st.session_state.task_id}/cancel")
        st.rerun()

    if not query.strip() and not running:
        b3.caption("输入查询后按钮可用")
    if st.session_state.last_error:
        st.error(st.session_state.last_error)
        st.session_state.last_error = None


# ============================================================
# 5. 实时区（fragment 局部自动刷新，不影响页面其他交互）
# ============================================================
def _render_live_zone(task_id: Optional[str], session_id: Optional[str]):
    """任务状态条 + 最终决策 + 执行流程。每次 fragment 重跑重新拉 API。"""
    # 任务状态条
    if task_id:
        task = _get(f"/api/analysis/{task_id}")
        if task is None:
            st.warning("任务信息不可用（API 可能已重启）")
        else:
            status = task.get("status")
            if status in ("queued", "running"):
                st.session_state.task_running = True
                st.info(f"🔄 任务 {status}：{task.get('progress') or '进行中…'}")
            else:
                st.session_state.task_running = False
                if status == "completed":
                    st.success("✅ 分析完成")
                elif status == "cancelled":
                    st.warning("⏹️ 分析已取消")
                elif status == "failed":
                    st.error(f"❌ 分析失败：{task.get('error') or '未知错误'}")

    # 展示数据: 指定会话 或 最新会话（每次重跑取最新 → 运行中实时更新）
    data = None
    if session_id:
        data = _get(f"/api/sessions/{session_id}")
    else:
        sessions = _get("/api/sessions?limit=1") or []
        if sessions:
            data = _get(f"/api/sessions/{sessions[0]['session_id']}")

    render_final_decision(data)
    render_pipeline(data)


def main():
    st.title("🛰️ TradingAgents 流程监控台（DDD 版）")

    if not api_alive():
        st.error(f"无法连接 API 服务（{API_BASE}）。请先启动:\n\n"
                 f"    uvicorn src.presentation.api.main:app --port 8000")
        return

    me = _get("/api/auth/me")
    if me is None:
        if _token():
            st.session_state.pop("token", None)
            st.warning("登录已过期，请重新登录")
        _login_form()
        return

    with st.sidebar:
        st.caption(f"👤 {me.get('username', '')}")
        if st.button("退出登录"):
            st.session_state.pop("token", None)
            st.rerun()

    status = _get("/api/status") or {}
    render_services(status)
    st.divider()
    render_control()
    st.divider()

    # 历史会话选择（fragment 外的交互，选择不被自动刷新打断）
    sessions = _get("/api/sessions?limit=20") or []

    def _label(s: Dict[str, Any]) -> str:
        q = (s.get("query") or "（无查询）").strip()
        if len(q) > 30:
            q = q[:30] + "…"
        t = str(s.get("created_at") or "")[5:16].replace("T", " ")
        return f"{q} · {t}"

    options = ["最新会话"] + [_label(s) for s in sessions]
    selected = st.selectbox("查看会话（默认=最新）", options)
    idx = options.index(selected)
    session_id = None if idx == 0 else sessions[idx - 1]["session_id"]

    auto = st.toggle("自动刷新（5 秒，仅刷新下方流程区）", value=True)

    # fragment: 只重跑这个区域，页面其余部分（导航/选择/控制）不虚化、交互不受影响
    if auto:
        @st.fragment(run_every="5s")
        def live_zone():
            _render_live_zone(st.session_state.task_id, session_id)
    else:
        @st.fragment
        def live_zone():
            _render_live_zone(st.session_state.task_id, session_id)

    live_zone()


if __name__ == "__main__":
    main()
