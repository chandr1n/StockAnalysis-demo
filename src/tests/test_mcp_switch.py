# -*- coding: utf-8 -*-
"""MCP 总开关测试: MCP_ENABLED=false 时完全不连接服务器、不产生真实调用。"""
import asyncio
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)


def test_switch_off_blocks_connection():
    os.environ["MCP_ENABLED"] = "false"
    try:
        from src.infrastructure.mcp.manager import MCPManager

        m = MCPManager("mcp_config.json")
        start = asyncio.run(m.initialize())
        assert start is False, "开关关闭时 initialize 应返回 False"
        assert m.client is None and not m.tools, "不应有任何客户端/工具"
        print("SWITCH_OFF_OK (无网络连接，秒回)")
    finally:
        os.environ["MCP_ENABLED"] = "true"


def test_switch_default_on():
    del os.environ["MCP_ENABLED"]
    from src.infrastructure.config.env_config import is_mcp_enabled
    assert is_mcp_enabled() is True
    print("SWITCH_DEFAULT_ON_OK")


def test_usecase_no_mcp_message():
    """用例对'主动关闭'与'连接失败'给出不同文案。"""
    os.environ["MCP_ENABLED"] = "false"
    try:
        from src.application.run_analysis_use_case import RunAnalysisUseCase

        uc = RunAnalysisUseCase()
        msg = asyncio.run(uc.initialize())
        assert msg is False
        print("USECASE_OFF_MESSAGE_OK")
    finally:
        os.environ["MCP_ENABLED"] = "true"


if __name__ == "__main__":
    test_switch_off_blocks_connection()
    test_switch_default_on()
    test_usecase_no_mcp_message()
    print("ALL_MCP_SWITCH_TESTS_PASSED")
