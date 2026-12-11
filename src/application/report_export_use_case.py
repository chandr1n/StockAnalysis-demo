"""用例: 将分析会话导出为 MD / PDF / DOCX 报告。

对应原项目: web_app.py 中直接构造 dumptools 转换器的三个 export 函数。
编排: 会话路径 → reports/converter 转换器（报告上下文）→ 输出文件路径。

转换器当前仍直接读会话 JSON 文件（逐字迁移保证行为零漂移）；
防腐层模型见 reports/acl，渲染重构记入 BACKLOG。
"""

import json
import os
import tempfile
from typing import Optional


class ReportExportUseCase:
    """报告导出用例。"""

    def __init__(self, dump_dir: str = "data/dump", output_dir: str = "markdown_reports"):
        self._dump_dir = dump_dir
        self._output_dir = output_dir

    def _resolve_to_file(self, session_path: str) -> str:
        """把会话定位为转换器可读的 JSON 文件。

        - JSON 后端: session_path 就是文件路径，原样返回
        - MySQL 后端: 路径形如 mysql://db/sessions/{id}，
          经仓储取出数据写入临时文件（转换器完成后由调用方删除）
        """
        if not session_path.startswith("mysql://"):
            return session_path
        from src.application.session_query_service import get_session_query_service
        data = get_session_query_service().load_session(session_path)
        if data is None:
            raise FileNotFoundError(f"会话不存在: {session_path}")
        fd = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False,
                                         encoding="utf-8")
        json.dump(data, fd, ensure_ascii=False)
        fd.close()
        return fd.name

    def export_markdown(self, session_path: str, key_agents_only: bool = False) -> Optional[str]:
        """导出 Markdown，返回文件路径（失败返回 None）。"""
        from src.reports.converter.json_to_markdown import JSONToMarkdownConverter
        src = self._resolve_to_file(session_path)
        try:
            converter = JSONToMarkdownConverter(self._dump_dir, key_agents_only=key_agents_only)
            return converter.convert_json_to_markdown(src)
        finally:
            if src != session_path and os.path.exists(src):
                os.remove(src)

    def export_pdf(self, session_path: str, key_agents_only: bool = False) -> Optional[str]:
        """导出 PDF，返回文件路径（失败返回 None）。"""
        from src.reports.converter.md2pdf import MarkdownToPDFConverter
        src = self._resolve_to_file(session_path)
        try:
            converter = MarkdownToPDFConverter(self._dump_dir, include_toc=True,
                                               key_agents_only=key_agents_only)
            return converter.convert_json_to_pdf_via_markdown(src)
        finally:
            if src != session_path and os.path.exists(src):
                os.remove(src)

    def export_docx(self, session_path: str, key_agents_only: bool = False) -> Optional[str]:
        """导出 DOCX，返回文件路径（失败返回 None）。"""
        from src.reports.converter.md2docx import MarkdownToDocxConverter
        src = self._resolve_to_file(session_path)
        try:
            converter = MarkdownToDocxConverter(self._dump_dir, key_agents_only=key_agents_only)
            return converter.convert_json_to_docx_via_markdown(src)
        finally:
            if src != session_path and os.path.exists(src):
                os.remove(src)


# 模块级单例（表现层进程内共享）
_default_use_case: Optional[ReportExportUseCase] = None


def get_report_export_use_case() -> ReportExportUseCase:
    global _default_use_case
    if _default_use_case is None:
        _default_use_case = ReportExportUseCase()
    return _default_use_case
