# -*- coding: utf-8 -*-
"""Workbench 配置与数据目录布局。

- 所有本地数据默认落在 ``WORKBENCH_DATA_DIR``（缺省 ``05_agentscope/var/workbench``）；
- 数据库 URL 支持 ``WORKBENCH_DATABASE_URL`` / ``AGENTSCOPE_DATABASE_URL``，
  并统一经过厂商别名归一化（gauss/dm 兼容）；
- RAG 域的持久化位置与 provider 开关见 ``RagSettings``。
"""
from dataclasses import dataclass
import os
from pathlib import Path

from .db_url import normalize_database_url

SERVICE_NAME = "agentscope-workbench"
API_VERSION = "v1"
API_PREFIX = f"/wb/{API_VERSION}"

# 默认数据根目录：源码仓库上级的 var/workbench（本地开发用）
_DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "var" / "workbench"


@dataclass(frozen=True)
class WorkbenchPaths:
    """由 ``WORKBENCH_DATA_DIR`` 派生的各类存储根目录。"""

    root: Path

    @property
    def files(self) -> Path:
        """工作台自有文件（文件模块）根目录。"""
        return self.root / "files"

    @property
    def exports(self) -> Path:
        """导出产物目录。"""
        return self.root / "exports"

    @property
    def agentscope_workspaces(self) -> Path:
        """AgentScope 工作区目录。"""
        return self.root / "agentscope" / "workspaces"

    @property
    def tmp(self) -> Path:
        """临时文件目录。"""
        return self.root / "tmp"

    @property
    def rag(self) -> Path:
        """RAG 域根目录（向量与原文 blob 的默认父目录）。"""
        return self.root / "rag"

    @property
    def rag_qdrant(self) -> Path:
        """本地 Qdrant 持久化目录。"""
        return self.rag / "qdrant"

    @property
    def rag_blobs(self) -> Path:
        """知识库上传原文 blob 存放目录。"""
        return self.rag / "blobs"

    def ensure(self) -> "WorkbenchPaths":
        """创建全部目录（幂等），返回自身便于链式调用。"""
        for path in (
            self.root,
            self.files,
            self.exports,
            self.agentscope_workspaces,
            self.tmp,
            self.rag,
            self.rag_qdrant,
            self.rag_blobs,
        ):
            path.mkdir(parents=True, exist_ok=True)
        return self


def get_workbench_paths(data_dir: str | os.PathLike[str] | None = None) -> WorkbenchPaths:
    """解析工作台数据根目录：显式参数 > ``WORKBENCH_DATA_DIR`` > 默认目录。"""
    configured = data_dir or os.getenv("WORKBENCH_DATA_DIR")
    root = Path(configured).expanduser() if configured else _DEFAULT_DATA_DIR
    return WorkbenchPaths(root=root.resolve())


def get_database_url(data_dir: str | os.PathLike[str] | None = None) -> str:
    """解析 Workbench SQL 数据库 URL。

    ``WORKBENCH_DATABASE_URL`` 优先；否则使用数据根目录下的本地 SQLite
    （``var/workbench/workbench.db``），并自动创建目录。
    """
    configured = os.getenv("WORKBENCH_DATABASE_URL", "").strip()
    if configured:
        return normalize_database_url(configured)
    paths = get_workbench_paths(data_dir).ensure()
    return f"sqlite+aiosqlite:///{paths.root.as_posix()}/workbench.db"


def get_cache_url() -> str:
    """解析缓存/锁后端 URL（Redis 只作缓存/总线，不是业务真相库）。"""
    return os.getenv("WORKBENCH_CACHE_URL", "redis://localhost:6379/0")


def get_agentscope_database_url() -> str:
    """解析 AgentScope 核心存储的 SQL URL。

    默认复用 Workbench 同一数据库；Workbench 使用独立版本表
    ``workbench_alembic_version``，因此两套迁移历史可在同一物理库共存。
    """
    configured = os.getenv("AGENTSCOPE_DATABASE_URL", "").strip()
    if configured:
        return normalize_database_url(configured)
    return get_database_url()


def _env_bool(name: str, default: bool) -> bool:
    """解析布尔型环境变量：0/false/no/off 视为 False，空值回退默认值。"""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class RagSettings:
    """Workbench RAG 知识库域的运行时配置快照。"""

    #: 是否启用 RAG 域（WORKBENCH_RAG_ENABLED）
    enabled: bool
    #: 当前 provider 名称（WORKBENCH_RAG_PROVIDER，默认 agentscope）
    provider: str
    #: 向量库模式：local（本地磁盘）/ remote（远程 Qdrant）/ memory（仅内存）
    vector_mode: str
    #: 本地 Qdrant 路径；remote/memory 模式下为 None
    qdrant_path: Path | None
    #: 远程 Qdrant 地址；local/memory 模式下为 None
    qdrant_url: str | None
    #: 远程 Qdrant API Key（仅服务端使用，不在状态接口返回）
    qdrant_api_key: str | None
    #: 知识库原文 blob 目录
    blob_dir: Path
    #: 是否在 API 进程内启动索引 worker（关闭时需另起独立 worker）
    index_worker: bool


def get_rag_settings(data_dir: str | os.PathLike[str] | None = None) -> RagSettings:
    """解析 RAG provider、向量库与 blob 持久化配置。

    优先级：
    - 向量库：``WORKBENCH_RAG_QDRANT_URL``（远程）> ``WORKBENCH_RAG_QDRANT_PATH``
      （本地路径或 ``:memory:``）> 默认 ``${WORKBENCH_DATA_DIR}/rag/qdrant``；
    - blob 目录：``WORKBENCH_RAG_BLOB_DIR`` > 默认 ``${WORKBENCH_DATA_DIR}/rag/blobs``；
    - provider：``WORKBENCH_RAG_PROVIDER`` 默认 ``agentscope``。
    """
    paths = get_workbench_paths(data_dir)
    provider = os.getenv("WORKBENCH_RAG_PROVIDER", "agentscope").strip() or "agentscope"
    qdrant_url = os.getenv("WORKBENCH_RAG_QDRANT_URL", "").strip() or None
    qdrant_api_key = os.getenv("WORKBENCH_RAG_QDRANT_API_KEY", "").strip() or None
    if qdrant_url:
        # 配置远程地址时不再使用本地磁盘，适合多实例共享向量库
        vector_mode = "remote"
        qdrant_path = None
    else:
        raw_path = os.getenv("WORKBENCH_RAG_QDRANT_PATH", "").strip()
        if raw_path == ":memory:":
            vector_mode = "memory"
            qdrant_path = None
        elif raw_path:
            vector_mode = "local"
            qdrant_path = Path(raw_path).expanduser().resolve()
        else:
            # 默认本地持久化，避免进程重启后向量数据丢失
            vector_mode = "local"
            qdrant_path = paths.rag_qdrant.resolve()
    raw_blob_dir = os.getenv("WORKBENCH_RAG_BLOB_DIR", "").strip()
    blob_dir = (
        Path(raw_blob_dir).expanduser().resolve()
        if raw_blob_dir
        else paths.rag_blobs.resolve()
    )
    return RagSettings(
        enabled=_env_bool("WORKBENCH_RAG_ENABLED", True),
        provider=provider,
        vector_mode=vector_mode,
        qdrant_path=qdrant_path,
        qdrant_url=qdrant_url,
        qdrant_api_key=qdrant_api_key,
        blob_dir=blob_dir,
        # 开发/单进程默认内置 worker，开启后上传文档才会自动完成索引
        index_worker=_env_bool("WORKBENCH_RAG_INDEX_WORKER", True),
    )
