"""领域层: 业务规则所在，是整个系统的核心。

硬性约束: 本层不 import langchain、langgraph、streamlit、openai 等
任何框架与基础设施库。仓储只定义接口，实现放 infrastructure。
"""
