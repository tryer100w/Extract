"""数据库连接管理模块。

集中管理 PostgreSQL 数据库连接的创建、配置和生命周期，
提供统一的连接接口供业务层使用。
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any, Optional

import psycopg2
from psycopg2.extras import RealDictCursor
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from app.core.logger import get_logger

logger = get_logger(__name__)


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
        """将 SQLite 的 ? 占位符替换为 PostgreSQL 的 %s。"""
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


class DatabaseManager:
    """数据库管理器，集中管理数据库连接配置。"""

    def __init__(self, db_config: dict[str, Any]):
        self._config = db_config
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
            # 多后端实例(uvicorn x3)并发时,SQLAlchemy 必须使用有界连接池,
            # 否则 pool_size 默认 5 + max_overflow 10 = 15 连接 / 进程,
            # 3 个进程就可能开出 45 个连接,迅速撞上 PG 默认 max_connections=100。
            # 这里显式收紧,加上 pool_recycle 让空闲连接定期回收,
            # pool_pre_ping 在 PG 主动断开后自动重建连接,避免 'server closed' 异常。
            self._engine = create_engine(
                url,
                pool_size=int(self._config.get("pool_size", 5)),
                max_overflow=int(self._config.get("max_overflow", 3)),
                pool_timeout=int(self._config.get("pool_timeout", 10)),
                pool_recycle=int(self._config.get("pool_recycle", 1800)),
                pool_pre_ping=True,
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
            connect_timeout=self._config.get("connect_timeout", 10),
        )
        return PgConnectionWrapper(conn)

    def get_connection_params(self) -> dict[str, Any]:
        """获取连接参数字典（用于日志或调试）。"""
        safe_config = {k: v for k, v in self._config.items() if k != "password"}
        return safe_config
