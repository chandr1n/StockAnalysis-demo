"""表现层：用户界面与入口，仅依赖 application 层。

不包含业务规则；不在 UI 状态（如 st.session_state）中直接操作领域对象，
只通过应用层服务交换不可变 DTO。
"""
