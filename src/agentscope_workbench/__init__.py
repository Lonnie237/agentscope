# -*- coding: utf-8 -*-
"""Workbench BFF package (fork-owned API layer).

All workbench-facing APIs live here, isolated from the upstream
``agentscope`` package so upstream upgrades only touch the adapter layer.
"""
from .api import workbench_router

__all__ = ["workbench_router"]
