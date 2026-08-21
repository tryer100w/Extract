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
import signal
import sys
import threading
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
from app.services.mq import ComponentDetectConsumer

logger = get_logger(__name__)


async def amain(stop_event: threading.Event) -> None:
    """异步入口:构造 MQ 客户端后启动 consumer。

    Args:
        stop_event: 由主线程的信号处理器 set,用于通知协程退出。
    """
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

    # 监听主线程的 stop_event:触发后调用 consumer.request_stop()
    # 用 loop.call_soon_threadsafe 跨线程安全地切到事件循环里。
    def _on_stop_event_set() -> None:
        logger.info("[consumer_main] 收到停机事件,通知 consumer 退出...")
        consumer.request_stop()

    # threading.Event 没有"set 回调",这里用一个简易 watcher:
    # 主线程 set() 后 watcher 协程会立刻退出等待并回调 consumer.request_stop()
    async def _stop_watcher() -> None:
        while not stop_event.is_set():
            # 每 200ms 轮询一次,延迟可忽略,停机时效性足够
            await asyncio.sleep(0.2)
        _on_stop_event_set()

    watcher = asyncio.create_task(_stop_watcher())
    try:
        await consumer.start()
    finally:
        watcher.cancel()
        try:
            await mq.close()
        except Exception:
            pass
    logger.info("[consumer_main] 已退出")


def main() -> int:
    """进程入口:启动 amain 协程 + 注册信号处理。

    设计要点(参照 consumer.py 的实现风格):
    - asyncio.run() 在 Windows 下默认安装自己的 SIGINT handler 把
      KeyboardInterrupt 注入运行中的协程。但若协程卡在阻塞的 pika /
      aio-pika 同步调用里,KeyboardInterrupt 不会被及时投递,窗口关闭
      (taskkill /F) 是唯一可靠手段。改为"信号处理器 set Event + 主
      线程 wait Event + 协程内部 watcher 调 consumer.request_stop()"
      后,SIGINT / SIGTERM / 关闭窗口都能在 ~0.2s 内触发优雅停机。
    - 信号注册必须在事件循环启动**之前**完成,否则 Windows 下
      asyncio 启动期间按 Ctrl+C 会丢失。
    """
    stop_event = threading.Event()
    _loop_holder: dict[str, asyncio.AbstractEventLoop] = {}

    def _signal_handler(signum: int, _frame) -> None:
        """信号处理器:仅 set Event,真正的清理交给协程去做。"""
        try:
            logger.info("[consumer_main] 收到信号 %s,准备停机...", signum)
        except Exception:
            pass
        stop_event.set()
        # 兜底:在某些平台(Windows + ProactorEventLoop)Ctrl+C 会把 KeyboardInterrupt
        # 注入到事件循环线程,导致 amain 抛异常退出。主动 wakeup 一下事件循环,
        # 让 watcher 协程被调度,从而调用 consumer.request_stop()。
        loop = _loop_holder.get("loop")
        if loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(lambda: None)
            except Exception:
                pass

    # 与 consumer.py 一致:主线程注册信号;Linux/macOS 才有 SIGTERM,Windows
    # 关闭控制台窗口会发送 SIGBREAK(SIGINT 同样会被 cmd 转发)。
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _signal_handler)
    signal.signal(signal.SIGINT, _signal_handler)
    try:
        # Windows: Ctrl+Break 也会向 console 进程发 SIGBREAK
        signal.signal(signal.SIGBREAK, _signal_handler)  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

    async def _amain_wrapper() -> None:
        loop = asyncio.get_running_loop()
        _loop_holder["loop"] = loop
        await amain(stop_event)

    try:
        asyncio.run(_amain_wrapper())
    except KeyboardInterrupt:
        # Windows 下 asyncio.run 自身会在 SIGINT 时抛 KeyboardInterrupt 到
        # 调用栈顶层;此处吞掉,避免打印 traceback 后再以非 0 退出。
        logger.info("[consumer_main] KeyboardInterrupt, 已退出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
