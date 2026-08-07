"""MQ 补偿 Worker - 处理"DB 已 commit 但 publish 真丢"的卡住 queued 任务.

启动方式:
    cd backend
    python -m scripts.compensation_worker

行为:
- 周期性扫描 component_detection_tasks 中 status='queued' 且 queued_at 超过
  MQ_COMPENSATION_STUCK_AFTER_SEC 秒未消费的行
- 重新调 mq_producer.publish_with_replay(...) 重发
- replay_count >= 3 时改 status='failed' 并 error_message="replay exhausted"
- 与主 consumer 进程解耦,部署独立

环境变量:
- MQ_COMPENSATION_INTERVAL_SEC 扫描周期(默认 60)
- MQ_COMPENSATION_STUCK_AFTER_SEC 卡住阈值(默认 600 = 10 分钟)
- MQ_PUBLISH_RETRY_MAX / MQ_PUBLISH_RETRY_BASE_SEC 透传给 producer
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# Windows MKL DLL 兼容(与 consumer_main.py 一致)
if sys.platform == "win32":
    _base_dir = Path(__file__).resolve().parent.parent / "backend"
    _mkl_bin = _base_dir / ".venv" / "Library" / "bin"
    if _mkl_bin.is_dir():
        _mkl_bin_str = str(_mkl_bin)
        _cur_path = os.environ.get("PATH", "")
        if _mkl_bin_str not in _cur_path.split(os.pathsep):
            os.environ["PATH"] = _mkl_bin_str + os.pathsep + _cur_path

# 让 'scripts' 包可被找到
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import yaml
from sqlalchemy import text

from app.core.context import AppContext
from app.core.logger import get_logger
from app.services.mq_producer import _publish_with_retry

logger = get_logger(__name__)


def _load_config(config_path: Path) -> dict:
    if not config_path.exists():
        raise FileNotFoundError(f"配置文件未找到: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def build_app_context() -> AppContext:
    """复用 consumer_main.py 的构造逻辑."""
    base_dir = Path(__file__).resolve().parent.parent / "backend"
    config_path = base_dir.parent / "config" / "config.yaml"
    config = _load_config(config_path)
    
    default_storage_root = Path(os.environ.get("USERPROFILE", "C:\\Users\\sesa849613")) / "ui_extract_roi_data"
    raw_storage_root = os.getenv("STORAGE_ROOT_DIR") or config.get("storage", {}).get("root_dir") or str(default_storage_root)
    storage_root = Path(raw_storage_root)
    if not storage_root.is_absolute():
        storage_root = base_dir.parent / raw_storage_root
    storage_root = storage_root.resolve()
    storage_root.mkdir(parents=True, exist_ok=True)
    
    db_config = {
        "host": os.getenv("DB_HOST"),
        "port": os.getenv("DB_PORT"),
        "dbname": os.getenv("DB_NAME"),
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD"),
        "sslmode": os.getenv("DB_SSLMODE", "disable"),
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
        base_dir=base_dir.parent,
        config_path=config_path,
        config=config,
        storage_root=storage_root,
        db_config=db_config,
        mq_config=mq_config,
        preview_dpi=int(os.getenv("PREVIEW_DPI", config.get("app", {}).get("preview_dpi", 120))),
        export_dpi=int(os.getenv("EXPORT_DPI", config.get("app", {}).get("export_dpi", 450))),
        pipeline_mode=os.getenv("PIPELINE_MODE", config.get("app", {}).get("pipeline_mode", "real")),
        poll_interval_ms=int(os.getenv("POLL_INTERVAL_MS", config.get("app", {}).get("job_poll_interval_ms", 1000))),
    )
    ctx.ensure_runtime_dirs()
    return ctx


async def publish_with_replay(
    ctx: AppContext,
    *,
    task_id: str,
    job_id: str,
    roi_index: int,
    slot_index: int,
    payload: dict,
) -> None:
    """重发一条已存在的 task_id 对应的消息.
    
    与 publish_component_detect 不同:不再 insert_task(task_id 已存在,DB 仍走 ON CONFLICT DO NOTHING);
    只负责 publish 消息体到 v2 队列。
    """
    if ctx.mq is None:
        raise RuntimeError("MQ 未启用或不可用")
    
    import aio_pika
    import json
    from app.core.mq_dlx import get_queue_v2_name
    
    connection = ctx.mq.connection
    channel = await connection.channel(publisher_confirms=True)
    try:
        queue = get_queue_v2_name()
        await channel.declare_queue(queue, durable=True)
        await _publish_with_retry(
            channel.default_exchange,
            aio_pika.Message(
                body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=queue,
            max_retries=int(os.getenv("MQ_PUBLISH_RETRY_MAX", "3")),
            base_sec=float(os.getenv("MQ_PUBLISH_RETRY_BASE_SEC", "1")),
        )
        logger.info("[compensation] 重发成功 task_id=%s", task_id)
    finally:
        try:
            await channel.close()
        except Exception:
            pass


async def replay_one(ctx: AppContext, row: dict) -> str:
    """对一条卡住任务做一次重发.返回 'replayed' / 'exhausted' / 'skipped'."""
    import json
    
    task_id = row["task_id"]
    replay_count = int(row.get("replay_count", 0) or 0)
    
    if replay_count >= 3:
        # 重发次数耗尽,改 failed
        with ctx.session() as session:
            session.execute(
                text("""
                UPDATE cabinet_extra.component_detection_tasks
                SET status = 'failed',
                    error_message = COALESCE(error_message, '') || ' [replay exhausted]',
                    finished_at = CURRENT_TIMESTAMP
                WHERE task_id = :task_id
                """),
                {"task_id": task_id},
            )
            session.commit()
        logger.warning(
            "[compensation] task_id=%s replay_count=%d 已耗尽,改为 failed",
            task_id, replay_count,
        )
        return "exhausted"
    
    # payload 字段是 JSONB,直接转 dict
    payload = row.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = {}
    if not isinstance(payload, dict):
        payload = {}
    
    # 确保 payload 含 task_id(以防历史数据缺失)
    payload.setdefault("task_id", task_id)
    payload.setdefault("job_id", row["job_id"])
    payload.setdefault("roi_index", row["roi_index"])
    payload.setdefault("slot_index", row["slot_index"])
    
    try:
        await publish_with_replay(
            ctx,
            task_id=task_id,
            job_id=row["job_id"],
            roi_index=row["roi_index"],
            slot_index=row["slot_index"],
            payload=payload,
        )
        # 自增 replay_count
        with ctx.session() as session:
            session.execute(
                text("""
                UPDATE cabinet_extra.component_detection_tasks
                SET replay_count = COALESCE(replay_count, 0) + 1
                WHERE task_id = :task_id
                """),
                {"task_id": task_id},
            )
            session.commit()
        return "replayed"
    except Exception as exc:
        logger.warning(
            "[compensation] task_id=%s 重发失败: %s", task_id, exc,
        )
        # 自增 replay_count(失败也算一次)
        with ctx.session() as session:
            session.execute(
                text("""
                UPDATE cabinet_extra.component_detection_tasks
                SET replay_count = COALESCE(replay_count, 0) + 1,
                    error_message = COALESCE(error_message, '') || ' [replay failed: ' || :err || ']'
                WHERE task_id = :task_id
                """),
                {"task_id": task_id, "err": str(exc)[:200]},
            )
            session.commit()
        return "skipped"


async def scan_once(ctx: AppContext) -> dict:
    """扫描一次卡住任务,逐条 replay.返回统计 {scanned, replayed, exhausted, skipped}."""
    stuck_after_sec = int(os.getenv("MQ_COMPENSATION_STUCK_AFTER_SEC", "600"))
    
    with ctx.session() as session:
        rows = session.execute(
            text("""
            SELECT task_id, job_id, roi_index, slot_index, payload,
                   COALESCE(replay_count, 0) AS replay_count
            FROM cabinet_extra.component_detection_tasks
            WHERE status = 'queued'
              AND queued_at < NOW() - (:stuck_after_sec * INTERVAL '1 second')
            ORDER BY queued_at ASC
            LIMIT 100
            """),
            {"stuck_after_sec": stuck_after_sec},
        ).mappings().all()
    
    stats = {"scanned": len(rows), "replayed": 0, "exhausted": 0, "skipped": 0}
    for row in rows:
        outcome = await replay_one(ctx, dict(row))
        stats[outcome] += 1
    if stats["scanned"]:
        logger.info("[compensation] 本轮扫描结果: %s", stats)
    return stats


async def amain() -> None:
    ctx = build_app_context()
    if not ctx.mq_config["enabled"]:
        logger.error("[compensation] MQ_ENABLED=false,补偿 worker 不会启动")
        return
    
    # 确保 MQ 客户端已连接
    mq = await ctx.ensure_mq()
    if mq is None:
        logger.error("[compensation] MQ 连接失败,worker 退出")
        return
    ctx._mq = mq
    ctx._mq_initialized = True
    
    interval = int(os.getenv("MQ_COMPENSATION_INTERVAL_SEC", "60"))
    logger.info(
        "[compensation] 启动 interval=%ds stuck_after=%ds",
        interval,
        int(os.getenv("MQ_COMPENSATION_STUCK_AFTER_SEC", "600")),
    )
    
    stop_event = asyncio.Event()
    try:
        while not stop_event.is_set():
            try:
                await scan_once(ctx)
            except Exception as exc:
                logger.error("[compensation] 扫描异常: %s", exc, exc_info=True)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
    finally:
        try:
            await mq.close()
        except Exception:
            pass


def main() -> None:
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        logger.info("[compensation] 收到 KeyboardInterrupt,退出")


if __name__ == "__main__":
    main()