# -*- coding: utf-8 -*-
"""Workbench BFF 包（fork 自有 API 层）。

所有工作台接口集中在 ``agentscope_workbench`` 包内，与上游 ``agentscope``
尽量解耦，上游升级只需核对 ``adapters/`` 与触碰点清单。
"""
__all__ = ["workbench_router"]


def __getattr__(name: str):
    """惰性导出 ``workbench_router``，避免导入包时立即加载所有路由依赖。"""
    if name == "workbench_router":
        from .api import workbench_router

        return workbench_router
    raise AttributeError(name)
