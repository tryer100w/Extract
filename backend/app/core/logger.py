"""统一日志模块 - 封装 Python 标准库 logging，提供统一的日志配置和获取工具.

功能:
    - 提供 get_logger 工厂函数获取统一配置的 Logger 实例
    - 同时输出到控制台（StreamHandler）和日志文件（FileHandler）
    - 日志文件按天轮转（TimedRotatingFileHandler），保留 30 天
    - 通过环境变量 LOG_LEVEL 控制日志级别（默认 INFO）
    - 自动创建日志文件目录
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


def _get_log_level() -> str:
    """从环境变量获取日志级别，默认返回 INFO.

    返回:
        日志级别名称（大写字符串），如 "DEBUG"、"INFO"、"WARNING" 等.
    """
    return os.getenv("LOG_LEVEL", "INFO").upper()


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

    # 文件按天轮转处理器
    _ensure_log_dir()
    file_handler = TimedRotatingFileHandler(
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
