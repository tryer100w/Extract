"""统一日志模块 - 封装 Python 标准库 logging，提供统一的日志配置和获取工具.

功能:
    - 提供 get_logger 工厂函数获取统一配置的 Logger 实例
    - 同时输出到控制台（StreamHandler）和日志文件（FileHandler）
    - 日志文件按天轮转（SafeTimedRotatingFileHandler），保留 30 天
    - 通过环境变量 LOG_LEVEL 控制日志级别（默认 INFO）
    - 自动创建日志文件目录
    - Windows 下文件轮转失败时自动恢复，不影响业务流程
"""

from __future__ import annotations

import logging
import os
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path


# 日志格式配置
_LOG_FORMAT = "%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

# 日志文件路径
_LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
_LOG_FILE = _LOG_DIR / "app.log"

# 日志文件保留天数
_BACKUP_DAYS = 30


class SafeTimedRotatingFileHandler(TimedRotatingFileHandler):
    """Windows 安全的按天轮转文件处理器.

    在 Windows 上，日志文件可能被其他进程占用导致轮转（重命名）失败。
    本处理器在轮转失败时自动恢复流，确保后续日志写入不受影响。
    """

    def doRollover(self) -> None:
        """执行日志轮转，失败时尝试恢复流."""
        try:
            super().doRollover()
        except (OSError, PermissionError):
            # Windows 文件轮转可能因文件被占用而失败
            # 尝试关闭旧流并重新打开，以恢复正常日志写入
            try:
                if self.stream:
                    try:
                        self.stream.close()
                    except Exception:
                        pass
                self.stream = self._open()
            except Exception:
                pass

    def emit(self, record: logging.LogRecord) -> None:
        """写入日志记录，失败时尝试重开后重写一次."""
        try:
            if self.shouldRollover(record):
                self.doRollover()
            logging.FileHandler.emit(self, record)
        except Exception:
            # 写入失败，可能是流已关闭，尝试重新打开后再写一次
            try:
                if self.stream:
                    try:
                        self.stream.close()
                    except Exception:
                        pass
                self.stream = self._open()
                logging.FileHandler.emit(self, record)
            except Exception:
                self.handleError(record)


def _get_log_level() -> str:
    """从环境变量获取日志级别，默认返回 INFO.

    返回:
        日志级别名称（大写字符串），如 "DEBUG"、"INFO"、"WARNING" 等.

    行为约定:
        - APP_ENV=production 时禁止 DEBUG,即便显式设置了 LOG_LEVEL=DEBUG
          也会降级为 INFO 并写 warning 日志,避免在生产泄露敏感信息.
        - 其他环境按 LOG_LEVEL 或默认 INFO 处理.
    """
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    app_env = os.getenv("APP_ENV", "development").lower()
    if app_env == "production" and level == "DEBUG":
        # 延迟导入 logging,避免循环
        logging.getLogger(__name__).warning(
            "APP_ENV=production 时禁止 LOG_LEVEL=DEBUG,已自动降级为 INFO"
        )
        return "INFO"
    return level


def _ensure_log_dir() -> None:
    """确保日志文件目录存在，如果不存在则自动创建."""
    _LOG_DIR.mkdir(parents=True, exist_ok=True)


def _create_formatter() -> logging.Formatter:
    """创建统一的日志格式化器.

    返回:
        配置好的 Formatter 实例.
    """
    return logging.Formatter(_LOG_FORMAT, _TIME_FORMAT)


def _setup_root_logger() -> None:
    """配置根 Logger，添加控制台处理器和文件轮转处理器.

    该函数在模块首次导入时执行一次，确保全局只配置一次.
    """
    logger = logging.getLogger()
    # 避免重复配置
    if logger.handlers:
        return

    level = _get_log_level()
    logger.setLevel(level)

    formatter = _create_formatter()

    # 控制台输出处理器
    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # 文件按天轮转处理器（Windows 安全版）
    _ensure_log_dir()
    file_handler = SafeTimedRotatingFileHandler(
        filename=str(_LOG_FILE),
        when="midnight",
        interval=1,
        backupCount=_BACKUP_DAYS,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    # 在轮转时添加 .yyyy-MM-dd 后缀
    file_handler.suffix = "%Y-%m-%d"
    logger.addHandler(file_handler)

    # 屏蔽高频噪声路径：Vite LB / 浏览器 1s 探针每条都打 INFO 会刷屏，
    # 默认过滤掉 /api/health 这条路径，其它访问日志正常输出。
    class _AccessPathFilter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            try:
                msg = record.getMessage() or ""
            except Exception:
                return True
            if "/api/health" in msg:
                return False
            return True

    for _h in (console_handler, file_handler):
        _h.addFilter(_AccessPathFilter())

    # uvicorn.access 也走自己的 logger，不经过 root handler 转发；
    # 显式装上过滤器 + 提高到 INFO 级别，确保只过滤 /api/health、保留其它访问日志。
    access_logger = logging.getLogger("uvicorn.access")
    if access_logger.level == logging.NOTSET or access_logger.level > logging.INFO:
        access_logger.setLevel(logging.INFO)
    access_logger.addFilter(_AccessPathFilter())


# 模块导入时自动配置根 Logger
_setup_root_logger()


def get_logger(name: str) -> logging.Logger:
    """获取指定名称的统一配置 Logger.

    参数:
        name: Logger 名称，通常传入 __name__.

    返回:
        配置好的 Logger 实例.
    """
    return logging.getLogger(name)
