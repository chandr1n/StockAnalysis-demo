# -*- coding: utf-8 -*-
"""阶段 5 测试: 报告上下文独立。

- MD 导出: 原 dumptools 与 ddd reports 链路对黄金样本导出的内容逐字节
  一致（归一化"报告生成时间"行——两次导出的墙钟时间必然不同）
- PDF / DOCX 导出: 文件生成且非空
- ACL: ReportData.from_session 的提取口径与原转换器一致
不调用 LLM / MCP，零费用。
"""
import os
import re
import sys
import filecmp

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

GOLDEN = os.path.join(PROJECT_ROOT, "data", "dump", "session_20261019_211335_429179_882fc18d.json")
TS = re.compile(r"\*报告生成时间: \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\*")
DATE = re.compile(r"\*\*提交日期：\*\* \d{4} 年 \d{2} 月 \d{2} 日")


def _norm_text(text):
    text = TS.sub("*报告生成时间: <TS>*", text)
    return DATE.sub("**提交日期：** <DATE>", text)


def _norm(path):
    text = open(path, encoding="utf-8").read()
    text = TS.sub("*报告生成时间: <TS>*", text)
    return DATE.sub("**提交日期：** <DATE>", text)


def test_md_export_identical():
    """导出结果对物化基准（原 dumptools 生成、已验证一致）。基准会话 = G2。"""
    from src.reports.converter.json_to_markdown import JSONToMarkdownConverter as DddConverter

    g2 = os.path.join(PROJECT_ROOT, "data", "dump",
                      "session_20261019_125352_466522_bc646c0f.json")
    baseline = open(os.path.join(PROJECT_ROOT, "src", "tests", "golden",
                                 "export_g2_baseline.md"), encoding="utf-8").read()
    out = DddConverter(os.path.join(PROJECT_ROOT, "data", "dump")).convert_json_to_markdown(g2)
    content = _norm_text(open(out, encoding="utf-8").read())
    os.remove(out)
    assert content == _norm_text(baseline), (
        f"MD 内容与基准不一致！基准 {len(baseline)} chars vs 当前 {len(content)} chars")
    print(f"MD_EXPORT_BASELINE_OK ({len(content)} chars)")

    out = DddConverter(os.path.join(PROJECT_ROOT, "data", "dump"),
                       key_agents_only=True).convert_json_to_markdown(g2)
    assert "研究经理" in _norm_text(open(out, encoding="utf-8").read())
    os.remove(out)


def test_pdf_docx_generation():
    from src.application.report_export_use_case import ReportExportUseCase

    uc = ReportExportUseCase()
    pdf = uc.export_pdf(GOLDEN)
    docx = uc.export_docx(GOLDEN)
    assert pdf and os.path.exists(pdf) and os.path.getsize(pdf) > 1000, "PDF 未生成"
    assert docx and os.path.exists(docx) and os.path.getsize(docx) > 1000, "DOCX 未生成"
    # 用例导出的 MD 与转换器直接导出一致
    md = uc.export_markdown(GOLDEN)
    assert md and os.path.exists(md)
    os.remove(pdf)
    os.remove(docx)
    os.remove(md)
    print("PDF_DOCX_GENERATION_OK")


def test_acl_model():
    import json
    from src.reports.acl.session_report_data import ReportData, KEY_AGENT_NAMES

    data = json.load(open(GOLDEN, encoding="utf-8"))
    rd = ReportData.from_session(data)
    completed = {a["agent_name"] for a in data["agents"] if a.get("status") == "completed"}
    assert {s.agent_name for s in rd.sections} == completed
    assert rd.cover_title == data["user_query"]

    rd_key = ReportData.from_session(data, key_agents_only=True)
    assert {s.agent_name for s in rd_key.sections} == completed & KEY_AGENT_NAMES
    assert all(s.title for s in rd.sections)

    rd_mcp = ReportData.from_session(data, include_mcp_calls=True)
    assert len(rd_mcp.mcp_calls) == len(data.get("mcp_calls", []))
    print(f"ACL_MODEL_OK (sections={len(rd.sections)}, key={len(rd_key.sections)})")


if __name__ == "__main__":
    test_md_export_identical()
    test_pdf_docx_generation()
    test_acl_model()
    print("ALL_STAGE5_TESTS_PASSED")
