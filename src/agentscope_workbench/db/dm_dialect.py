# -*- coding: utf-8 -*-
"""Compatibility helpers for the dmSQLAlchemy async dialect.

dmSQLAlchemy 2.0.17 defines ``_connection`` / ``_cursor`` class attributes on
its async adapter classes that shadow SQLAlchemy's slot descriptors, causing
``AttributeError: ... attribute '_connection' is read-only`` on connect/query.
Removing those shadowing class attributes restores the parent slots.
"""
_DM_SHADOW_ATTRS = ("_connection", "_cursor")
_alembic_impl_registered = False


def register_dm_alembic_impl() -> None:
    """Register a default Alembic DDL implementation for dialect ``dm``.

    dmSQLAlchemy does not ship an Alembic DDL impl; ``DefaultImpl`` handles
    generic ``CREATE TABLE`` / indexes used by Workbench migrations.
    """
    global _alembic_impl_registered
    if _alembic_impl_registered:
        return
    try:
        from alembic.ddl import impl as alembic_impl
    except Exception:
        return
    if "dm" not in getattr(alembic_impl, "_impls", {}):
        class DMDefaultImpl(alembic_impl.DefaultImpl):
            __dialect__ = "dm"

        _ = DMDefaultImpl
    _alembic_impl_registered = True


def patch_dm_async_dialect() -> bool:
    """Apply the dmSQLAlchemy async shadow-attribute compatibility shim.

    Returns True when dmSQLAlchemy is installed and the shim ran.
    """
    register_dm_alembic_impl()
    try:
        import dmSQLAlchemy.dmasync as dmasync  # type: ignore[import-not-found]
    except Exception:
        return False
    for cls_name in (
        "AsyncAdapt_dmasync_connection",
        "AsyncAdapt_dmasync_cursor",
        "AsyncAdapt_dmasync_ss_cursor",
    ):
        cls = getattr(dmasync, cls_name, None)
        if cls is None:
            continue
        for attr in _DM_SHADOW_ATTRS:
            if attr in cls.__dict__:
                try:
                    delattr(cls, attr)
                except (AttributeError, TypeError):
                    pass
    return True
