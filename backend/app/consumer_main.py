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

from app.core.config import build_app_context
from app.core.context import AppContext
from app.core.logger import get_logger
from app.services.mq_consumer import ComponentDetectConsumer

logger = get_logger(__name__)


async def amain() -> None:
    """异步入口:构造 MQ 客户端后启动 consumer。"""
    ctx = build_app_context(Path(__file__))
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
