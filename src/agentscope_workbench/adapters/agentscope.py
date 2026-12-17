# -*- coding: utf-8 -*-
"""Upstream AgentScope adapter boundary.

Only this module should import upstream packages from workbench services,
keeping upstream API changes isolated from the stable workbench contracts.
"""


def upstream_version() -> str:
    """Return the installed AgentScope baseline version."""
    from agentscope._version import __version__

    return __version__
