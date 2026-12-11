# -*- coding: utf-8 -*-
"""监控台前端（HTTP 客户端版）冒烟测试。

起一个真实 uvicorn 子进程（端口 8765），AppTest 指向它运行整页，
验证前端经 HTTP 取到服务状态、会话列表、流水线数据。
不触发分析执行，零 LLM 费用。
"""
import os
import signal
import subprocess
import sys
import time

import httpx
import streamlit.testing.v1 as st_testing

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API_PORT = 8765
API_BASE = f"http://127.0.0.1:{API_PORT}"


def wait_api(timeout=30):
    for _ in range(timeout * 2):
        try:
            if httpx.get(f"{API_BASE}/healthz", timeout=2).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def main():
    env = dict(os.environ)
    env["TA_API_BASE"] = API_BASE
    env["PYTHONIOENCODING"] = "utf-8"
    # 冒烟测试不覆盖登录流程；关闭认证以复用存量会话
    env["AUTH_ENABLED"] = "false"
    os.environ["AUTH_ENABLED"] = "false"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "src.presentation.api.main:app",
         "--port", str(API_PORT)],
        cwd=PROJECT_ROOT, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        assert wait_api(), "测试 API 未在超时内启动"

        os.environ["TA_API_BASE"] = API_BASE
        os.chdir(PROJECT_ROOT)
        at = st_testing.AppTest.from_file(
            os.path.join(PROJECT_ROOT, "src", "presentation", "web", "app_simple.py"),
            default_timeout=120,
        )
        at.run()
        if at.exception:
            for ex in at.exception:
                print("EXCEPTION:", ex.value)
            sys.exit(1)

        assert len(at.radio) == 1 and len(at.radio[0].options) == 7, "阶段导航应 7 项"
        assert len(at.dataframe) >= 1, "应有状态表格"
        assert len(at.toggle) == 1, "应有自动刷新开关（toggle）"
        md_all = " ".join(m.value for m in at.markdown)
        sh_all = " ".join(s.value for s in at.subheader)
        for key in ("MCP 总开关", "MCP 连接 / 工具", "LLM 模型", "会话存储"):
            assert key in md_all, f"缺少区块: {key}"
        assert "最终决策" in sh_all, "缺少最终决策区块"
        assert len(at.selectbox) == 1
        opts = at.selectbox[0].options
        assert opts[0] == "最新会话" and len(opts) >= 2, "历史会话下拉应有真实数据"
        print("SESSION_LABELS:", opts[1:4])

        # 按钮可用性: 输入查询后「开始分析」应可用（经 session_state 设置，同真实输入）
        assert at.button[0].disabled is True, "未输入查询时按钮应禁用"
        at.session_state["q"] = "测试查询"
        at.run()
        assert at.button[0].disabled is False, "输入查询后按钮应可用"
        print("APP_SIMPLE_HTTP_SMOKE_OK")
    finally:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()
