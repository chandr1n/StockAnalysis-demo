#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TradingAgents-MCPmode Web 前端入口（已切换至 DDD 重构版 · 流程监控台）。

本文件现为薄启动器，实际实现位于 src/presentation/web/app_simple.py
——极简监控台：执行流程流水线 + 服务状态面板 + 分析控制。


原实现已被替代：重构于 2026-10-19 完成，行为对等经 AppTest 控件断言、
黄金样本结构对比与真实运行验证（见 src/README.md）。
行为基准已物化于 src/tests/golden/。

启动:
    streamlit run web_app.py
    浏览器访问 http://localhost:8501
"""

import os
import sys

# 项目根目录加入 Python 路径
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from src.presentation.web import app_simple

if __name__ == "__main__":
    app_simple.main()
