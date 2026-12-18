# -*- coding: utf-8 -*-
"""dmSQLAlchemy 异步方言兼容补丁。

背景：dmSQLAlchemy 2.0.17 在异步适配类上定义了 ``_connection`` / ``_cursor``
类属性，遮蔽了 SQLAlchemy 父类 slot 描述符，导致连接/查询时报
``AttributeError: ... attribute '_connection' is read-only``。
这里删除遮蔽属性并给 Alembic 注册 ``dm`` 默认 DDL 实现（dmSQLAlchemy 未自带）。
"""
_DM_SHADOW_ATTRS = ("_connection", "_cursor")
_alembic_impl_registered = False


def register_dm_alembic_impl() -> None:
    """为 dialect ``dm`` 注册 Alembic 默认 DDL 实现（仅注册一次）。

    未安装 alembic 时安全跳过；DefaultImpl 足以处理 Workbench 的建表/索引迁移。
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
    """应用 dmSQLAlchemy 异步方言补丁；未安装 dmSQLAlchemy 时返回 False。"""
    register_dm_alembic_impl()
    try:
        import dmSQLAlchemy.dmasync as dmasync  # type: ignore[import-not-found]
    except Exception:
        return False
    # 删除被遮蔽的连接/游标属性，让 SQLAlchemy 父类 slot 正常工作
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
