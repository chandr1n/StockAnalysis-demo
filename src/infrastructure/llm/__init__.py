"""LLM 客户端封装: ChatOpenAI 的构建、调用与响应解析。

对应原项目: base_agent.py 中直接创建 ChatOpenAI 及调用 LLM 的部分。
智能体定义（domain）只声明"用什么模型、什么提示词、什么工具"，
实际调用在这里完成。
"""
