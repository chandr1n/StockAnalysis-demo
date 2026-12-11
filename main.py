#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TradingAgents-MCPmode CLI 入口（已切换至 DDD 重构版）。

本文件现为薄启动器，实际实现位于 src/presentation/cli/main.py
（应用层用例 → 领域聚合 + LangGraph 引擎 + MCP/LLM/存储基础设施）。

原实现已被替代：重构于 2026-10-19 完成，行为对等经 9 个测试套件与
黄金样本对比验证（见 src/README.md）。行为基准已物化于 src/tests/golden/，测试对基准文件断言。

用法:
    python main.py                                    # 交互模式
    python main.py -c "分析苹果公司股票"                # 单次分析
"""

import os
import sys

# 项目根目录加入 Python 路径
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from src.presentation.cli.main import main

if __name__ == "__main__":
    main()
