"""基础设施层: 技术实现，实现 domain 层定义的接口。

允许依赖: langchain、langgraph、mcp、python-dotenv 等一切技术库，
但方向必须是被 application 层调用 / 实现 domain 层接口，
不得反向被 domain 层 import。
"""
