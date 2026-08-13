"""MQ consumer 进程入口(aio-pika 异步版本).

启动方式:
    cd backend
    python -m app.consumer_main

行为:
- 与主 HTTP 服务共享 config.yaml 与 .env
- 构造 AppContext(不启动 FastAPI),连接 DB,连接 MQ,启动消费循环
- 注册 SIGTERM/SIGINT 优雅停机
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import yaml

# Windows 平台 Intel MKL DLL 兼容(与 main.py 一致)
if sys.platform == "win32":
    _base_dir = Path(__file__).resolve().parent.parent
    _mkl_bin = _base_dir / ".venv" / "Library" / "bin"
    if _mkl_bin.is_dir():
        _mkl_bin_str = str(_mkl_bin)
        _cur_path = os.environ.get("PATH", "")
        if _mkl_bin_str not in _cur_path.split(os.pathsep):
            os.environ["PATH"] = _mkl_bin_str + os.pathsep + _cur_path

# .env 加载
try:
    from dotenv import load_dotenv

    base_dir = Path(__file__).resolve().parent.parent.parent
    env_path = base_dir / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path)
        print(f"[consumer_main] Loaded .env from: {env_path}", flush=True)
    else:
        print(f"[consumer_main] .env not found at: {env_path}", flush=True)
except ImportError:
    pass

from app.core.context import AppContext
from app.core.logger import get_logger
from app.services.mq_consumer import ComponentDetectConsumer

logger = get_logger(__name__)


def _load_config(config_path: Path) -> dict:
    if not config_path.exists():
        raise FileNotFoundError(f"配置文件未找到: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def build_app_context() -> AppContext:
    """构造 AppContext(复用 main.py 的初始化逻辑的子集)."""
    # consumer_main 位于 backend/app/consumer_main.py
    # 项目根 = backend 的父目录;config 在项目根/config/config.yaml
    base_dir = Path(__file__).resolve().parent.parent.parent
    config_path = base_dir / "config" / "config.yaml"
    config = _load_config(config_path)

    config_storage_root = config.get("storage", {}).get("root_dir")
    default_storage_root = Path(
        os.environ.get("USERPROFILE", "C:\\Users\\sesa849613")
    ) / "ui_extract_roi_data"
    env_storage_root = os.getenv("STORAGE_ROOT_DIR")
    raw_storage_root = env_storage_root or config_storage_root or str(default_storage_root)
    storage_root = Path(raw_storage_root)
    if not storage_root.is_absolute():
        storage_root = base_dir / raw_storage_root
    storage_root = storage_root.resolve()
    storage_root.mkdir(parents=True, exist_ok=True)

    db_config = {
        "host": os.getenv("DB_HOST"),
        "port": os.getenv("DB_PORT"),
        "dbname": os.getenv("DB_NAME"),
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
        "sslmode": os.getenv("DB_SSLMODE", "disable"),
        # SQLAlchemy connection pool sizing (see app/main.py for rationale).
        "pool_size": int(os.getenv("DB_POOL_SIZE", "3")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "2")),
        "pool_timeout": int(os.getenv("DB_POOL_TIMEOUT", "10")),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "1800")),
    }
    mq_config = {
        "enabled": str(os.getenv("MQ_ENABLED", "false")).lower() in {"1", "true", "yes", "on"},
        "host": os.getenv("MQ_HOST", "127.0.0.1"),
        "port": int(os.getenv("MQ_PORT", "5672")),
        "user": os.getenv("MQ_USER", "guest"),
        "password": os.getenv("MQ_PASSWORD", "guest") or None,
        "vhost": os.getenv("MQ_VHOST", "/"),
        "queue_component_detect": os.getenv("MQ_QUEUE_COMPONENT_DETECT", "component.detect.queue"),
        "prefetch_count": int(os.getenv("MQ_PREFETCH_COUNT", "4")),
        "reconnect_max_attempts": int(os.getenv("MQ_RECONNECT_MAX_ATTEMPTS", "5")),
        "reconnect_interval_sec": int(os.getenv("MQ_RECONNECT_INTERVAL_SEC", "5")),
    }
    ctx = AppContext(
        base_dir=base_dir,
        config_path=config_path,
        config=config,
        storage_root=storage_root,
        db_config=db_config,
        mq_config=mq_config,
        preview_dpi=int(
            os.getenv("PREVIEW_DPI", config.get("app", {}).get("preview_dpi", 120))
        ),
        export_dpi=int(
            os.getenv("EXPORT_DPI", config.get("app", {}).get("export_dpi", 450))
        ),
        pipeline_mode=os.getenv(
            "PIPELINE_MODE", config.get("app", {}).get("pipeline_mode", "real")
        ),
        poll_interval_ms=int(
            os.getenv(
                "POLL_INTERVAL_MS",
                config.get("app", {}).get("job_poll_interval_ms", 1000),
            )
        ),
    )
    ctx.ensure_runtime_dirs()
    return ctx


async def amain() -> None:
    """异步入口:构造 MQ 客户端后启动 consumer。"""
    ctx = build_app_context()
    logger.info(
        "[consumer_main] 启动 consumer mq_enabled=%s queue=%s",
        ctx.mq_config["enabled"],
        ctx.mq_config["queue_component_detect"],
    )
    if not ctx.mq_config["enabled"]:
        logger.error(
            "[consumer_main] MQ_ENABLED=false,consumer 不会连接 MQ,请在 .env 中开启"
        )
        return

    from app.core.mq_client import create_mq_client

    mq = await create_mq_client(ctx.mq_config)
    if mq is None:
        logger.error("[consumer_main] MQ 连接失败,consumer 退出")
        return
    # DLX 声明(失败不影响 consumer 启动,留有兼容)
    # ensure_dlx 返回 (queue_name, channel),consumer.start() 自己负责关闭
    from app.core.mq_dlx import DLXPreconditionFailed, ensure_dlx
    try:
        await ensure_dlx(mq.connection)
    except DLXPreconditionFailed as exc:
        # 队列参数不匹配:打印恢复指引后**直接退出**(不再继续启动注定失败的 consumer)
        logger.error("[consumer_main] DLX 声明失败,consumer 退出。\n%s", exc.recovery_hint)
        try:
            await mq.close()
        except Exception:
            pass
        return
    except Exception as exc:
        logger.warning("[consumer_main] DLX 声明失败(%s),将按旧版无 DLX 启动", exc)
    # 注入到 ctx.mq(覆盖懒加载结果)
    ctx._mq = mq
    ctx._mq_initialized = True

    consumer = ComponentDetectConsumer(ctx)
    try:
        await consumer.start()
    finally:
        await mq.close()
    logger.info("[consumer_main] 已退出")


def main() -> None:
    asyncio.run(amain())


if __name__ == "__main__":
    main()