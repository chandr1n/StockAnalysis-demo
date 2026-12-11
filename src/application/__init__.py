"""应用层: 用例编排，定义系统对外提供的操作。

职责: 事务边界、依赖注入（把 infrastructure 实现注入 domain 接口）、DTO 转换。
不包含业务规则——规则在 domain；不含技术细节——实现在 infrastructure。
"""
