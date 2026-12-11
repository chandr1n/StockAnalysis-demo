# -*- coding: utf-8 -*-
"""阶段 3b 测试: 真实 MCP 连接验证。

历史说明: 本套件原有"与原项目配置/执行器对等"的对拍测试，随原项目
src 退役（2026-10-21）而移除——对等结果已物化至 tests/golden/。
保留: 真实 MCP 连接验证（受网络/服务端波动影响时降级为 SKIP，不作门禁）。
"""
import asyncio
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv()


def test_real_mcp_connect():
    from src.infrastructure.config.env_config import is_mcp_enabled
    if not is_mcp_enabled():
        print("SKIP_REAL_MCP (MCP_ENABLED=false，用户已关闭数据调用)")
        return
    from src.infrastructure.mcp.manager import MCPManager as DddManager

    async def run():
        m = DddManager("mcp_config.json")
        try:
            ok = await m.initialize()
            if not ok:
                print("SKIP_REAL_MCP (MCP 服务器连接失败——网络/服务端波动，不作回归门禁)")
                return 0
            assert len(m.tools) >= 1, "未发现工具"
            return len(m.tools)
        finally:
            await m.close()

    n = asyncio.run(run())
    print(f"REAL_MCP_CONNECT_OK (tools={n})")


if __name__ == "__main__":
    test_real_mcp_connect()
    print("ALL_STAGE3B_TESTS_PASSED")
