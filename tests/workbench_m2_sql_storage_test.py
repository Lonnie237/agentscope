# -*- coding: utf-8 -*-
"""M2: AgentScope SQL storage and Workbench migrations share one DB."""
import sqlite3
import tempfile
from pathlib import Path
from unittest import IsolatedAsyncioTestCase

from agentscope.agent import ContextConfig, ReActConfig
from agentscope.app.storage import AgentData, AgentRecord, AsyncSQLAlchemyStorage
from agentscope_workbench.config import get_agentscope_database_url
from agentscope_workbench.db.migrate import upgrade_head_async


class WorkbenchM2SqlStorageTest(IsolatedAsyncioTestCase):
    async def test_shared_database_migrations_coexist(self) -> None:
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        db_path = Path(tmp) / "shared.db"
        url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
        await upgrade_head_async(url)

        async with AsyncSQLAlchemyStorage(
            url,
            auto_migrate=True,
            create_tables=False,
        ) as storage:
            agent = AgentRecord(
                user_id="alice",
                data=AgentData(
                    name="SQL 员工",
                    system_prompt="你是 SQL 存储测试员工。",
                    context_config=ContextConfig(),
                    react_config=ReActConfig(),
                ),
            )
            agent_id = await storage.upsert_agent("alice", agent)
            fetched = await storage.get_agent("alice", agent_id)
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertEqual(fetched.data.name, "SQL 员工")

        with sqlite3.connect(db_path) as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "select name from sqlite_master where type='table'",
                )
            }
        self.assertTrue(
            {
                "wb_user_preferences",
                "wb_memory_entries",
                "wb_file_records",
                "workbench_alembic_version",
                "agents",
                "sessions",
                "alembic_version",
            }
            <= tables,
        )

    def test_agentscope_database_url_defaults_to_workbench_url(self) -> None:
        from unittest.mock import patch

        with patch.dict(
            "os.environ",
            {
                "WORKBENCH_DATABASE_URL": "sqlite+aiosqlite:///a.db",
                "AGENTSCOPE_DATABASE_URL": "",
            },
            clear=False,
        ):
            self.assertEqual(
                get_agentscope_database_url(),
                "sqlite+aiosqlite:///a.db",
            )
        with patch.dict(
            "os.environ",
            {"AGENTSCOPE_DATABASE_URL": "postgresql+psycopg://u:p@h/db"},
            clear=False,
        ):
            self.assertEqual(
                get_agentscope_database_url(),
                "postgresql+psycopg://u:p@h/db",
            )
