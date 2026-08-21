"""数据库连接管理模块.

本模块是项目内 PostgreSQL 配置的**唯一权威来源**:
- build_db_config_from_env() 从环境变量构造 DB 配置字典
- DatabaseManager 基于该配置构造 SQLAlchemy 引擎与 psycopg2 连接

注意:
- 不要再在其它文件(如 core/config.py)里硬编码 DB 连接默认值;
- 需要扩展字段时,先在 build_db_config_from_env() 中加入默认值与环境变量映射,
  再让 DatabaseManager.engine / connect 读取 self._config 中的对应键。
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

import psycopg2
from psycopg2.extras import RealDictCursor
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from app.core.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# DB 配置(env 解析,作为整个项目的单一权威来源)
# ---------------------------------------------------------------------------

# 注意:此处是所有 DB 默认值的唯一真值源。
# 其它模块如果需要新增 pool/timeout 等参数,先在这里加默认值与 env 映射,
# 然后让 DatabaseManager.engine / connect 读取 self._config 中的对应键,
# 避免"两份代码各自维护默认值"导致的静默漂移。
_DB_CONFIG_DEFAULTS: dict[str, Any] = {
    # 凭据 / 连接
    "host": None,
    "port": None,
    "dbname": None,
    "user": None,
    "password": None,
    "sslmode": "prefer",
    "connect_timeout": 10,
    # SQLAlchemy 连接池:多 worker 共享 PG 时必须收紧,避免耗尽 max_connections
    # 单机 3 后端时建议 pool_size=3, max_overflow=2 -> 每进程最多 5 个连接,
    # 3 进程 = 15,远低于 PG 默认 100。
    "pool_size": 3,
    "max_overflow": 2,
    "pool_timeout": 10,
    "pool_recycle": 1800,
    "pool_pre_ping": True,
}

# 环境变量名 -> 配置键 的映射
_DB_ENV_MAP: dict[str, str] = {
    "DB_HOST": "host",
    "DB_PORT": "port",
    "DB_NAME": "dbname",
    "DB_USER": "user",
    "DB_PASSWORD": "password",
    "DB_SSLMODE": "sslmode",
    "DB_CONNECT_TIMEOUT": "connect_timeout",
    "DB_POOL_SIZE": "pool_size",
    "DB_MAX_OVERFLOW": "max_overflow",
    "DB_POOL_TIMEOUT": "pool_timeout",
    "DB_POOL_RECYCLE": "pool_recycle",
    # pool_pre_ping 目前没有 env 开关,固定为 True
}

_INT_CONFIG_KEYS = {
    "port",
    "connect_timeout",
    "pool_size",
    "max_overflow",
    "pool_timeout",
    "pool_recycle",
}


def build_db_config_from_env() -> dict[str, Any]:
    """从环境变量构造 PostgreSQL 配置字典.

    返回值包含所有 DB 相关字段(凭据 + 连接参数 + 池参数),作为整个项目的
    单一权威来源。pool_pre_ping 当前固定为 True,无需 env 开关。
    """
    config: dict[str, Any] = dict(_DB_CONFIG_DEFAULTS)
    for env_name, key in _DB_ENV_MAP.items():
        raw = os.getenv(env_name)
        if raw is None or raw == "":
            continue
        config[key] = int(raw) if key in _INT_CONFIG_KEYS else raw
    return config


# ---------------------------------------------------------------------------
# 连接包装器
# ---------------------------------------------------------------------------

class PgConnectionWrapper:
    """PostgreSQL 连接包装器，提供上下文管理器支持的数据库连接。

    在进入上下文时创建连接，退出时自动提交或回滚事务并关闭连接。
    """

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def __enter__(self) -> "PgConnectionWrapper":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type is None:
            self._conn.commit()
        else:
            self._conn.rollback()
        self._conn.close()

    def _prepare_query(self, query: str) -> str:
        """将 psycopg2 风格的 ? 占位符替换为 PostgreSQL 的 %s。"""
        return query.replace("?", "%s")

    def execute(self, query: str, params: Any = None) -> Any:
        """执行查询并返回游标。"""
        query = self._prepare_query(query)
        cur = self._conn.cursor(cursor_factory=RealDictCursor)
        if params is not None:
            cur.execute(query, params)
        else:
            cur.execute(query)
        return cur

    def executemany(self, query: str, params_list: list[Any]) -> Any:
        """批量执行查询。"""
        query = self._prepare_query(query)
        cur = self._conn.cursor(cursor_factory=RealDictCursor)
        cur.executemany(query, params_list)
        return cur

    def cursor(self) -> Any:
        """返回 RealDictCursor 游标。"""
        return self._conn.cursor(cursor_factory=RealDictCursor)

    def commit(self) -> None:
        """提交事务。"""
        self._conn.commit()

    def rollback(self) -> None:
        """回滚事务。"""
        self._conn.rollback()


# ---------------------------------------------------------------------------
# DatabaseManager
# ---------------------------------------------------------------------------

class DatabaseManager:
    """数据库管理器，集中管理数据库连接配置。

    默认按 build_db_config_from_env() 构造配置;如需注入测试替身,可显式
    传入 db_config。所有连接参数(凭据 / sslmode / pool_* / pool_pre_ping /
    connect_timeout)均从 self._config 读取,不在此模块内硬编码默认值。
    """

    def __init__(self, db_config: dict[str, Any] | None = None) -> None:
        # 调用方未传则用 env 默认值;允许完整覆盖
        self._config: dict[str, Any] = (
            db_config if db_config is not None else build_db_config_from_env()
        )
        self._engine = None
        self._session_factory = None

    @property
    def config(self) -> dict[str, Any]:
        """获取数据库配置。"""
        return self._config

    @property
    def engine(self):
        """获取 SQLAlchemy 引擎."""
        if self._engine is None:
            url = (
                f"postgresql://{self._config.get('user')}:"
                f"{self._config.get('password', '')}@"
                f"{self._config.get('host')}:"
                f"{self._config.get('port')}/"
                f"{self._config.get('dbname')}"
            )
            self._engine = create_engine(
                url,
                pool_size=int(self._config.get("pool_size", 3)),
                max_overflow=int(self._config.get("max_overflow", 2)),
                pool_timeout=int(self._config.get("pool_timeout", 10)),
                pool_recycle=int(self._config.get("pool_recycle", 1800)),
                pool_pre_ping=bool(self._config.get("pool_pre_ping", True)),
                future=True,
            )
        return self._engine

    @property
    def session_factory(self):
        """获取 Session 工厂."""
        if self._session_factory is None:
            self._session_factory = sessionmaker(
                bind=self.engine,
                expire_on_commit=False,
                future=True,
            )
        return self._session_factory

    def get_session(self) -> Session:
        """获取新的 SQLAlchemy Session."""
        return self.session_factory()

    def connect(self) -> PgConnectionWrapper:
        """创建新的 psycopg2 数据库连接（保持向后兼容）。"""
        conn = psycopg2.connect(
            host=self._config.get("host"),
            port=self._config.get("port"),
            dbname=self._config.get("dbname"),
            user=self._config.get("user"),
            password=self._config.get("password"),
            sslmode=self._config.get("sslmode", "prefer"),
            connect_timeout=int(self._config.get("connect_timeout", 10)),
        )
        return PgConnectionWrapper(conn)

    def get_connection_params(self) -> dict[str, Any]:
        """获取连接参数字典（用于日志或调试）。"""
        safe_config = {k: v for k, v in self._config.items() if k != "password"}
        return safe_config


__all__ = [
    "build_db_config_from_env",
    "PgConnectionWrapper",
    "DatabaseManager",
]
