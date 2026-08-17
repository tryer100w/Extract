"""应用配置加载与 AppContext 构造的共享逻辑.

集中存放以下职责,供 main.py(FastAPI 入口)与 consumer_main.py(MQ consumer 入口)复用:

- 从 config.yaml 加载配置
- 解析 storage 根目录(env > yaml > 默认值,带空目录回退保护)
- 从环境变量构建 DB / Redis / RabbitMQ 配置
- 构建 AppContext 实例

设计原则:
- YAML 存放非敏感、可静态确定的配置(模型路径、阈值、目录名等)
- 环境变量存放敏感凭据与多环境差异(DB/MQ 主机/密码等)
- 业务运行时不再各自重复解析逻辑
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from app.core.context import (
    ENV_DEVELOPMENT,
    ENV_PRODUCTION,
    VALID_ENVS,
    AppContext,
)
from app.core.db import build_db_config_from_env


# ---------------------------------------------------------------------------
# 路径与 YAML
# ---------------------------------------------------------------------------

def project_root(start_file: Path) -> Path:
    """根据当前入口文件计算项目根目录(backend 的父目录).

    适用于 main.py / consumer_main.py 等位于 backend/app/ 下的入口。
    """
    return start_file.resolve().parent.parent.parent


def default_config_path(base_dir: Path) -> Path:
    """默认配置文件路径: <项目根>/config/config.yaml."""
    return base_dir / "config" / "config.yaml"


def load_yaml_config(config_path: Path) -> dict[str, Any]:
    """读取 YAML 配置文件. 不存在则抛 FileNotFoundError."""
    if not config_path.exists():
        raise FileNotFoundError(f"配置文件未找到: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------------------
# 布尔值解析
# ---------------------------------------------------------------------------

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "off", "no"}


def _is_truthy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in _TRUTHY


def _is_falsy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in _FALSY


def _env_bool(name: str, default: bool) -> bool:
    """读取布尔环境变量. 默认值由调用方决定,接受 true/1/yes/on 与 0/false/off/no."""
    raw = os.getenv(name)
    if raw is None:
        return default
    lowered = raw.strip().lower()
    if lowered in _TRUTHY:
        return True
    if lowered in _FALSY:
        return False
    return default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# ---------------------------------------------------------------------------
# Storage 根目录
# ---------------------------------------------------------------------------

def _default_storage_root() -> Path:
    """缺省 storage 根目录: <USERPROFILE>/ui_extract_roi_data."""
    return Path(os.environ.get("USERPROFILE", "C:\\Users\\sesa849613")) / "ui_extract_roi_data"


def resolve_storage_root(base_dir: Path, config: dict[str, Any]) -> Path:
    """解析 storage 根目录.

    优先级: STORAGE_ROOT_DIR 环境变量 > config.storage.root_dir > <USERPROFILE>/ui_extract_roi_data

    当解析后的目录为空时,自动回退到 backend/data/runtime_data(若存在且非空),
    防止"配置指向错误目录"导致历史任务列表正常但检测结果为空。
    """
    config_storage_root = config.get("storage", {}).get("root_dir")
    env_storage_root = os.getenv("STORAGE_ROOT_DIR")
    raw_storage_root = env_storage_root or config_storage_root or str(_default_storage_root())

    storage_root = Path(raw_storage_root)
    if not storage_root.is_absolute():
        storage_root = base_dir / raw_storage_root
    storage_root = storage_root.resolve()
    storage_root.mkdir(parents=True, exist_ok=True)

    # 空目录保护: 若目录下没有任何子目录,回退到历史数据位置
    if not any(storage_root.iterdir()):
        legacy_root = base_dir / "backend" / "data" / "runtime_data"
        if legacy_root.exists() and any(legacy_root.iterdir()):
            storage_root = legacy_root.resolve()
            storage_root.mkdir(parents=True, exist_ok=True)

    return storage_root


# ---------------------------------------------------------------------------
# DB / Redis / MQ 配置
# ---------------------------------------------------------------------------

def build_db_config() -> dict[str, Any]:
    """构造数据库配置(委托给 db.py 的权威实现).

    真正的字段定义与默认值集中在 app.core.db.build_db_config_from_env,
    本函数仅作为别名保留,避免历史调用点引用断链。
    """
    return build_db_config_from_env()


def build_redis_config() -> dict[str, Any]:
    """构造 Redis 配置. 默认启用,可通过 REDIS_ENABLED=false 关闭."""
    return {
        "enabled": _is_truthy(os.getenv("REDIS_ENABLED", "true")),
        "host": os.getenv("REDIS_HOST", "127.0.0.1"),
        "port": _env_int("REDIS_PORT", 6379),
        "db": _env_int("REDIS_DB", 0),
        "password": os.getenv("REDIS_PASSWORD") or None,
    }


def build_mq_config() -> dict[str, Any]:
    """构造 RabbitMQ 配置. 默认关闭,可通过 MQ_ENABLED=true 开启."""
    return {
        "enabled": _env_bool("MQ_ENABLED", False),
        "host": os.getenv("MQ_HOST", "127.0.0.1"),
        "port": _env_int("MQ_PORT", 5672),
        "user": os.getenv("MQ_USER", "guest"),
        "password": os.getenv("MQ_PASSWORD", "guest") or None,
        "vhost": os.getenv("MQ_VHOST", "/"),
        "queue_component_detect": os.getenv(
            "MQ_QUEUE_COMPONENT_DETECT", "component.detect.queue"
        ),
        "prefetch_count": _env_int("MQ_PREFETCH_COUNT", 4),
        "reconnect_max_attempts": _env_int("MQ_RECONNECT_MAX_ATTEMPTS", 5),
        "reconnect_interval_sec": _env_int("MQ_RECONNECT_INTERVAL_SEC", 5),
    }


# ---------------------------------------------------------------------------
# 运行环境与 CORS
# ---------------------------------------------------------------------------

def resolve_app_env() -> str:
    """解析 APP_ENV 环境变量,无效值回落为 development 并打印 warning."""
    raw = os.getenv("APP_ENV", ENV_DEVELOPMENT).strip().lower()
    if raw not in VALID_ENVS:
        print(
            f"[startup][WARN] APP_ENV={raw!r} 无效,回落为 'development'."
            f" 有效值: {sorted(VALID_ENVS)}",
            flush=True,
        )
        return ENV_DEVELOPMENT
    return raw


def resolve_cors_origins(is_production: bool) -> list[str]:
    """根据环境返回 CORS 白名单.

    - development: ["*"]
    - production: 从 CORS_ALLOWED_ORIGINS 读取(逗号分隔),空时回落 ["*"] 并 warning
    """
    if not is_production:
        return ["*"]
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "").strip()
    if not raw:
        print(
            "[startup][WARN] APP_ENV=production 但 CORS_ALLOWED_ORIGINS 未配置,"
            " 回落为 ['*'](不推荐生产使用)",
            flush=True,
        )
        return ["*"]
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins or ["*"]


# ---------------------------------------------------------------------------
# AppContext 构造
# ---------------------------------------------------------------------------

def build_app_context(
    start_file: Path,
    *,
    app_env: str | None = None,
    cors_allowed_origins: list[str] | None = None,
) -> AppContext:
    """根据入口文件构造 AppContext.

    Args:
        start_file: 入口文件路径(通常是 __file__),用于推导项目根目录
        app_env: 运行环境. None 表示按 APP_ENV 环境变量解析
        cors_allowed_origins: CORS 白名单. None 表示按环境自动解析

    Note:
        main.py 会在 FastAPI 模块加载阶段先解析 app_env 用于决定 Swagger/CORS,
        这里允许显式传入以保持一致。consumer_main.py 不传即可。
    """
    base_dir = project_root(start_file)
    config_path = default_config_path(base_dir)
    config = load_yaml_config(config_path)

    storage_root = resolve_storage_root(base_dir, config)
    db_config = build_db_config()
    redis_config = build_redis_config()
    mq_config = build_mq_config()

    resolved_app_env = app_env if app_env is not None else resolve_app_env()
    is_production = resolved_app_env == ENV_PRODUCTION
    resolved_cors = (
        cors_allowed_origins
        if cors_allowed_origins is not None
        else resolve_cors_origins(is_production)
    )

    ctx = AppContext(
        base_dir=base_dir,
        config_path=config_path,
        config=config,
        storage_root=storage_root,
        db_config=db_config,
        redis_config=redis_config,
        mq_config=mq_config,
        preview_dpi=_env_int(
            "PREVIEW_DPI", int(config.get("app", {}).get("preview_dpi", 120))
        ),
        export_dpi=_env_int(
            "EXPORT_DPI", int(config.get("app", {}).get("export_dpi", 450))
        ),
        poll_interval_ms=_env_int(
            "POLL_INTERVAL_MS",
            int(config.get("app", {}).get("job_poll_interval_ms", 1000)),
        ),
        app_env=resolved_app_env,
        cors_allowed_origins=resolved_cors,
    )
    ctx.ensure_runtime_dirs()
    return ctx


# ---------------------------------------------------------------------------
# 启动摘要日志(供 main.py 复用)
# ---------------------------------------------------------------------------

def _mask(value: Any) -> str:
    if value is None or value == "":
        return "<unset>"
    return "***"


def log_startup_summary(
    logger: Any,
    *,
    app_env: str,
    storage_root: Path,
    db_config: dict[str, Any],
    redis_config: dict[str, Any],
    mq_config: dict[str, Any],
    cors_origins: list[str],
    swagger_enabled: bool,
    config: dict[str, Any],
    show_model_paths: bool,
) -> None:
    """打印启动摘要. 生产环境不打印敏感字段."""
    is_production = app_env == ENV_PRODUCTION
    env_label = f"[{'PRODUCTION' if is_production else 'DEVELOPMENT'}]"
    logger.info(f"{env_label} startup Storage root: {storage_root}")
    logger.info(
        f"{env_label} DB host={db_config.get('host')}:{db_config.get('port')} "
        f"db={db_config.get('dbname')} user={db_config.get('user')} "
        f"password={_mask(db_config.get('password'))}"
    )
    logger.info(
        f"{env_label} Redis enabled={redis_config['enabled']} "
        f"host={redis_config['host']}:{redis_config['port']} "
        f"db={redis_config['db']} password={_mask(redis_config.get('password'))}"
    )
    logger.info(
        f"{env_label} MQ enabled={mq_config['enabled']} "
        f"host={mq_config['host']}:{mq_config['port']} "
        f"vhost={mq_config['vhost']} user={mq_config['user']} "
        f"password={_mask(mq_config.get('password'))} "
        f"queue={mq_config['queue_component_detect']}"
    )
    logger.info(
        f"{env_label} CORS allowed_origins={cors_origins} "
        f"swagger_enabled={swagger_enabled}"
    )
    if show_model_paths and not is_production:
        logger.info(
            f"{env_label} startup OCR det model: "
            f"{config.get('models', {}).get('ocr_det_model', 'N/A')}"
        )
        logger.info(
            f"{env_label} startup OCR rec model: "
            f"{config.get('models', {}).get('ocr_rec_model', 'N/A')}"
        )


__all__ = [
    "project_root",
    "default_config_path",
    "load_yaml_config",
    "resolve_storage_root",
    "build_db_config",
    "build_redis_config",
    "build_mq_config",
    "resolve_app_env",
    "resolve_cors_origins",
    "build_app_context",
    "log_startup_summary",
]
