# -*- coding: utf-8 -*-
"""M3：GaussDB/达梦 URL 归一化、方言预检与离线迁移 SQL 校验。

离线 SQL 断言与 SQLite 迁移断言均需覆盖 Workbench 全部自有表（含 RAG 归属映射表）。
"""
import contextlib
import io
import os
import tempfile
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from alembic import command

from agentscope_workbench.config import get_agentscope_database_url, get_database_url
from agentscope_workbench.db.dialects import database_profile, preflight_error_hint
from agentscope_workbench.db.migrate import alembic_config, upgrade_head_async
from agentscope_workbench.db_url import normalize_database_url


class WorkbenchM3DialectCompatTest(IsolatedAsyncioTestCase):
    def test_url_normalization_for_gauss_and_dm(self) -> None:
        with patch.dict(
            os.environ,
            {"WORKBENCH_GAUSS_DRIVER": "", "WORKBENCH_DM_DRIVER": "", "WORKBENCH_DB_VENDOR": ""},
        ):
            self.assertEqual(
                normalize_database_url("gauss://u:p@h:8000/app?sslmode=require"),
                "postgresql+gauss_psycopg://u:p@h:8000/app?sslmode=require",
            )
            self.assertEqual(
                normalize_database_url("opengauss://u:p@h:5432/app"),
                "postgresql+gauss_psycopg://u:p@h:5432/app",
            )
            self.assertEqual(
                normalize_database_url("gauss+asyncpg://u:p@h:5432/app"),
                "postgresql+asyncpg://u:p@h:5432/app",
            )
            self.assertEqual(
                normalize_database_url("dm://SYSDBA:pass@127.0.0.1:5236/APP"),
                "dm+dmAsync://SYSDBA:pass@127.0.0.1:5236/APP",
            )
            self.assertEqual(
                normalize_database_url("dameng://SYSDBA:pass@127.0.0.1:5236/APP"),
                "dm+dmAsync://SYSDBA:pass@127.0.0.1:5236/APP",
            )
            # Standard SQLAlchemy URLs stay untouched.
            self.assertEqual(
                normalize_database_url("postgresql+gauss_psycopg://u:p@h/app"),
                "postgresql+gauss_psycopg://u:p@h/app",
            )
            sqlite_url = "sqlite+aiosqlite:///./x.db"
            self.assertEqual(normalize_database_url(sqlite_url), sqlite_url)

        with patch.dict(
            os.environ,
            {"WORKBENCH_DB_VENDOR": "gauss", "WORKBENCH_GAUSS_DRIVER": "asyncpg"},
        ):
            self.assertEqual(
                normalize_database_url("postgresql://u:p@h/app"),
                "postgresql+asyncpg://u:p@h/app",
            )

    def test_config_normalizes_vendor_urls(self) -> None:
        with patch.dict(
            os.environ,
            {
                "WORKBENCH_DATABASE_URL": "gauss://u:p@h/app",
                "AGENTSCOPE_DATABASE_URL": "dm://u:p@h/app",
                "WORKBENCH_GAUSS_DRIVER": "",
                "WORKBENCH_DM_DRIVER": "",
            },
        ):
            self.assertEqual(
                get_database_url(),
                "postgresql+gauss_psycopg://u:p@h/app",
            )
            self.assertEqual(
                get_agentscope_database_url(),
                "dm+dmAsync://u:p@h/app",
            )

    def test_dialect_profile_and_preflight(self) -> None:
        sqlite_profile = database_profile("sqlite+aiosqlite:///:memory:")
        self.assertEqual(sqlite_profile["vendor"], "sqlite")
        self.assertEqual(sqlite_profile["status"], "ok")
        self.assertTrue(sqlite_profile["is_async"])

        gauss_profile = database_profile("gauss://u:p@h/app")
        self.assertEqual(gauss_profile["vendor"], "gauss")
        self.assertEqual(gauss_profile["drivername"], "postgresql+gauss_psycopg")
        self.assertIn(gauss_profile["status"], {"ok", "missing_driver"})
        if gauss_profile["status"] != "ok":
            self.assertIn("psycopg", preflight_error_hint(gauss_profile))

        dm_profile = database_profile("dm://u:p@h/app")
        self.assertEqual(dm_profile["vendor"], "dm")
        self.assertEqual(dm_profile["drivername"], "dm+dmAsync")
        self.assertIn(
            dm_profile["status"],
            {"ok", "missing_dialect", "missing_driver", "sync_dialect_only"},
        )
        if dm_profile["status"] != "ok":
            self.assertTrue(preflight_error_hint(dm_profile))

    async def test_offline_alembic_sql_compiles_for_pg_and_mysql_dialects(self) -> None:
        for url in (
            "postgresql+psycopg://u:p@localhost/app",
            "mysql+pymysql://u:p@localhost/app",
        ):
            with self.subTest(url=url):
                cfg = alembic_config(url)
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    command.upgrade(cfg, "head", sql=True)
                sql = buf.getvalue()
                self.assertIn("CREATE TABLE wb_user_preferences", sql)
                self.assertIn("CREATE TABLE wb_memory_entries", sql)
                self.assertIn("CREATE TABLE wb_file_records", sql)
                self.assertIn("CREATE TABLE wb_knowledge_bases", sql)
                self.assertIn("CREATE TABLE wb_rag_documents", sql)
                self.assertIn("CREATE TABLE wb_knowledge_base_shares", sql)

    async def test_sqlite_migration_still_works_after_version_table_change(self) -> None:
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        db_path = Path(tmp) / "m3.db"
        url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
        await upgrade_head_async(url)
        import sqlite3

        with sqlite3.connect(db_path) as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "select name from sqlite_master where type='table'",
                )
            }
        self.assertIn("workbench_alembic_version", tables)
        self.assertIn("wb_memory_entries", tables)
        self.assertIn("wb_knowledge_bases", tables)
        self.assertIn("wb_rag_documents", tables)
        self.assertIn("wb_knowledge_base_shares", tables)
