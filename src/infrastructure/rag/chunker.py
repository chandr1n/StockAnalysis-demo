# -*- coding: utf-8 -*-
"""会话报告分块: 会话 dict → 可向量化的文本块（含检索元数据）。

规则:
- 只取 status=completed 且有结果的智能体报告
- 去掉报告头尾（"=== xxx 分析报告 ===" / "=== 报告结束 ==="）
- 按段落聚合到 ~chunk_size 字，重叠 chunk_overlap 字
- 块文本前加一行来源标注（角色/日期），提升检索语义
- ticker 优先从公司概述/查询中提取；无法识别时为空（检索退化为纯语义）
"""

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

AGENT_DISPLAY = {
    "company_overview_analyst": "公司概述分析师", "market_analyst": "市场分析师",
    "sentiment_analyst": "情绪分析师", "news_analyst": "新闻分析师",
    "fundamentals_analyst": "基本面分析师", "shareholder_analyst": "股东分析师",
    "product_analyst": "产品分析师", "bull_researcher": "看涨研究员",
    "bear_researcher": "看跌研究员", "research_manager": "研究经理",
    "trader": "交易员", "aggressive_risk_analyst": "激进风险分析师",
    "safe_risk_analyst": "保守风险分析师", "neutral_risk_analyst": "中性风险分析师",
    "risk_manager": "风险经理",
}

# 股票代码识别（按可信度排序）
_TICKER_PATTERNS = [
    re.compile(r"(\d{6})\.(?:SH|SZ|BJ)", re.IGNORECASE),
    re.compile(r"(\d{4,5})\.HK", re.IGNORECASE),
    re.compile(r"(?:NASDAQ|NYSE|AMEX)\s*[:：]\s*([A-Z]{1,5})"),
    re.compile(r"(?:股票代码|证券代码|代码)\s*[:：]\s*(\d{6}|[A-Z]{1,5})"),
    re.compile(r"[（(](\d{6})[）)]"),
]

# MCP 工具参数中的代码字段（比正文猜测可信：行情/财务工具直接按代码查询）
_CODE_ARG_KEYS = ("stockcode", "stockcodes", "ts_code", "tscodes",
                  "symbol", "symbols", "ticker", "tickers", "code", "secu_code")

# 正文中未加后缀/标签的 A 股代码（仅在明显占优时采用，避免误伤产业链个股）
_PLAIN_A_SHARE_RE = re.compile(
    r"(?<!\d)((?:60|68|00|30|43|83|87|92)\d{4})(?!\d)")

_HEADER_RE = re.compile(r"^===.+?===\s*$")
_FOOTER_RE = re.compile(r"^=== 报告结束 ===\s*$")


def extract_ticker(session: Dict[str, Any]) -> Optional[str]:
    """从会话中提取股票代码（返回归一化形式：600519 / 00700 / AAPL）。

    优先级（可信度从高到低）:
    1. MCP 工具调用参数（行情/财务工具按代码查询，最可信）
    2. 正文中带后缀/标签的代码（600519.SH、股票代码：600519）
    3. 正文中裸 A 股代码（仅当明显占优时采用，避免产业链个股误判）
    """
    ticker = _ticker_from_mcp_args(session)
    if ticker:
        return ticker

    # 数据源优先级: 公司概述结果 > company_details > 用户查询 > 各报告
    candidates: List[str] = []
    agents = {a.get("agent_name"): a for a in session.get("agents", [])}
    overview = agents.get("company_overview_analyst") or {}
    candidates.append(str(overview.get("result") or "")[:4000])
    candidates.append(str(session.get("company_details") or "")[:4000])
    candidates.append(str(session.get("user_query") or ""))
    for a in session.get("agents", [])[:3]:
        candidates.append(str(a.get("result") or "")[:2000])

    for text in candidates:
        if not text:
            continue
        for pattern in _TICKER_PATTERNS:
            m = pattern.search(text)
            if not m:
                continue
            raw = m.group(1).upper()
            if raw.isdigit():
                if len(raw) == 4:      # 港股 0700 -> 00700
                    return raw.zfill(5)
                return raw
            return raw                  # 美股代码

    return _ticker_from_plain_codes(session)


def normalize_ticker(raw: Any) -> Optional[str]:
    """对外归一化代码: 600519.SH → 600519，0700.HK → 00700，aapl → AAPL。"""
    return _normalize_code(raw)


def _ticker_from_mcp_args(session: Dict[str, Any]) -> Optional[str]:
    """从 MCP 调用参数中提取代码（取出现次数最多且不并列者）。"""
    counts: Dict[str, int] = {}
    for call in session.get("mcp_calls") or []:
        args = call.get("tool_args") if isinstance(call, dict) else None
        if not isinstance(args, dict):
            continue
        for key, value in _walk_args(args):
            if key not in _CODE_ARG_KEYS:
                continue
            values = value if isinstance(value, list) else [value]
            for item in values:
                code = _normalize_code(item)
                if code:
                    counts[code] = counts.get(code, 0) + 1
    if not counts:
        return None
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None     # 并列视为不确定（多标的会话）
    return ranked[0][0]


def _walk_args(args: Dict[str, Any]):
    """递归遍历参数 dict，产出 (小写键名, 值)。"""
    for key, value in args.items():
        yield str(key).lower(), value
        if isinstance(value, dict):
            yield from _walk_args(value)


def _normalize_code(raw: Any) -> Optional[str]:
    """把代码字段归一化为 600519 / 00700 / AAPL；无法识别返回 None。"""
    if not isinstance(raw, (str, int)):
        return None
    text = str(raw).strip().upper()
    if not text:
        return None
    m = re.fullmatch(r"(\d{6})(?:\.(?:SH|SZ|BJ))?", text)
    if m:
        return m.group(1)
    m = re.fullmatch(r"(\d{4,5})\.HK", text)
    if m:
        return m.group(1).zfill(5)
    if re.fullmatch(r"[A-Z]{1,5}", text):
        return text
    return None


def _ticker_from_plain_codes(session: Dict[str, Any]) -> Optional[str]:
    """裸代码兜底: 出现≥2次且至少是次高2倍时才采用。"""
    counter: Dict[str, int] = {}
    for agent in session.get("agents", []):
        for code in _PLAIN_A_SHARE_RE.findall(str(agent.get("result") or "")):
            counter[code] = counter.get(code, 0) + 1
    if not counter:
        return None
    ranked = sorted(counter.items(), key=lambda kv: kv[1], reverse=True)
    top, top_n = ranked[0]
    second_n = ranked[1][1] if len(ranked) > 1 else 0
    if top_n >= 2 and top_n >= 2 * max(second_n, 1):
        return top
    return None


def _clean_report(text: str) -> str:
    """去掉报告头尾格式化行。"""
    lines = []
    for line in str(text).splitlines():
        if _HEADER_RE.match(line.strip()) or _FOOTER_RE.match(line.strip()):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def split_text(text: str, chunk_size: int = 500, overlap: int = 100) -> List[str]:
    """按段落聚合切块；超长段落内部滑动切分。"""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    chunks: List[str] = []
    current = ""
    for para in paragraphs:
        # 超长段落: 先装满 current，再滑窗切分
        while len(para) > chunk_size:
            if current:
                chunks.append(current)
                current = ""
            start = 0
            while start < len(para):
                chunks.append(para[start:start + chunk_size])
                if start + chunk_size >= len(para):
                    break
                start += chunk_size - overlap
            para = ""

        if not para:
            continue
        if len(current) + len(para) + 1 <= chunk_size:
            current = f"{current}\n{para}" if current else para
        else:
            if current:
                chunks.append(current)
                # 重叠：保留尾部 overlap 字作为下一块开头
                tail = current[-overlap:] if overlap > 0 else ""
                current = f"{tail}\n{para}" if tail else para
            else:
                current = para
    if current:
        chunks.append(current)
    return chunks


def chunk_session(session: Dict[str, Any], chunk_size: int = 500,
                  overlap: int = 100) -> List[Dict[str, Any]]:
    """会话 → 待写入 Milvus 的块列表（不含 vector，由调用方补）。"""
    session_id = str(session.get("session_id") or "")
    if not session_id:
        return []
    ticker = extract_ticker(session) or ""
    created = str(session.get("created_at") or "")
    report_date = created[:10] if created else datetime.now().strftime("%Y-%m-%d")

    out: List[Dict[str, Any]] = []
    # 同一角色可能在一场会话里跑多次（重试/多轮），ID 必须区分，
    # 否则后一次的同序号块会覆盖前一次（实测曾丢失 69 块）
    seen: Dict[str, int] = {}
    for agent in session.get("agents", []):
        if agent.get("status") != "completed":
            continue
        name = agent.get("agent_name") or "unknown"
        content = _clean_report(agent.get("result") or "")
        if len(content) < 30:
            continue
        seen[name] = seen.get(name, 0) + 1
        run_suffix = "" if seen[name] == 1 else f"#{seen[name]}"
        display = AGENT_DISPLAY.get(name, name)
        for i, piece in enumerate(split_text(content, chunk_size, overlap)):
            text = f"【{report_date} {display}】\n{piece}"
            out.append({
                "id": f"{session_id}:{name}{run_suffix}:{i}",
                "text": text[:8000],
                "session_id": session_id,
                "ticker": ticker,
                "agent_name": name,
                "report_date": report_date,
                "chunk_index": i,
            })
    return out
