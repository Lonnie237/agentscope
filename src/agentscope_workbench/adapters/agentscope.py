# -*- coding: utf-8 -*-
"""上游 AgentScope 适配边界（仅用于读取上游基线版本等元信息）。

Workbench 业务代码尽量通过该模块访问上游元数据，把上游包结构变化
隔离在稳定契约之外；知识库运行时适配见 ``rag/agentscope_provider.py``。
"""


def upstream_version() -> str:
    """返回当前安装的 AgentScope 上游基线版本号。"""
    from agentscope._version import __version__

    return __version__
