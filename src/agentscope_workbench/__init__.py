# -*- coding: utf-8 -*-
"""Workbench BFF package (fork-owned API layer).

All workbench-facing APIs live here, isolated from the upstream
``agentscope`` package so upstream upgrades only touch the adapter layer.
"""
__all__ = ["workbench_router"]


def __getattr__(name: str):
    if name == "workbench_router":
        from .api import workbench_router

        return workbench_router
    raise AttributeError(name)
