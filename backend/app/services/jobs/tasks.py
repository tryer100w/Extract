"""MQ 任务编排（元件检测）.

2026-08 重构：从 ``app.services.job_service`` 抽离出来。
承载:
- ``_is_mq_enabled``：判断当前 ctx 是否启用 MQ。
- ``_check_job_exists``：任务存在性校验（私有）。
- ``enqueue_component_detect_single``：单仓位元件检测入队。
- ``enqueue_component_detect_batch``：批量仓位元件检测入队。
- ``get_component_detect_task``：按 task_id 查询任务状态。
- ``cancel_component_detect_task``：取消 pending 任务。
- 异步包装（*_async）。

依赖：app.core.context / app.core.exceptions；
     app.repositories.component_detection_task_repository / app.repositories.get_job；
     mq.producer.publish_component_detect。
"""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.context import AppContext
from app.core.exceptions import NotFoundError
from app.core.logger import get_logger
from app.repositories import get_job

logger = get_logger(__name__)


def _is_mq_enabled(ctx: AppContext) -> bool:
    """判断是否启用 MQ 路径(同时检查 enabled 配置与连接可用).

    同步属性 ctx.mq 在 MQ_ENABLED=false 时直接返回 None;
    在 MQ_ENABLED=true 时若 ensure_mq() 尚未执行也返回 None。
    """
    cfg = getattr(ctx, "mq_config", None) or {}
    if not cfg.get("enabled", False):
        return False
    return ctx.mq is not None


def _check_job_exists(ctx: AppContext, job_id: str) -> None:
    """检查任务是否存在,不存在抛 NotFoundError."""
    with ctx.session() as session:
        job_row = get_job(session, job_id)
    if job_row is None:
        raise NotFoundError(message=f"任务不存在: {job_id}")


async def enqueue_component_detect_single(
    ctx: AppContext,
    job_id: str,
    roi_index: int,
    slot_index: int,
) -> dict[str, Any]:
    """异步入队单个仓位元件检测. MQ 不可用时抛 RuntimeError(由调用方回退到同步路径).

    返回结构: {"mode": "queued", "task_id": "...", "job_id": "...", "roi_index": int, "slot_index": int}
    """
    from app.services.mq import publish_component_detect

    _check_job_exists(ctx, job_id)
    task_id = await publish_component_detect(
        ctx,
        job_id=job_id,
        roi_index=roi_index,
        slot_index=slot_index,
    )
    return {
        "mode": "queued",
        "task_id": task_id,
        "job_id": job_id,
        "roi_index": int(roi_index),
        "slot_index": int(slot_index),
    }


async def enqueue_component_detect_batch(
    ctx: AppContext,
    job_id: str,
    slots: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """异步批量入队. slots 元素形如 {"roi_index": int, "slot_index": int}.

    返回 task_id 列表(顺序与 slots 一致).
    """
    from app.services.mq import publish_component_detect

    _check_job_exists(ctx, job_id)
    results: list[dict[str, Any]] = []
    for item in slots:
        roi_index = int(item.get("roi_index", 0))
        slot_index = int(item.get("slot_index", 0))
        task_id = await publish_component_detect(
            ctx,
            job_id=job_id,
            roi_index=roi_index,
            slot_index=slot_index,
        )
        results.append(
            {
                "mode": "queued",
                "task_id": task_id,
                "job_id": job_id,
                "roi_index": roi_index,
                "slot_index": slot_index,
            }
        )
    return results


def get_component_detect_task(
    ctx: AppContext, job_id: str, task_id: str
) -> dict[str, Any]:
    """按 task_id 查询检测任务状态. 不存在抛 NotFoundError."""
    from app.repositories.component_detection_task_repository import get_by_task_id

    with ctx.session() as session:
        row = get_by_task_id(session, task_id)
    if row is None or row.get("job_id") != job_id:
        raise NotFoundError(message=f"检测任务不存在: task_id={task_id}")
    # 统计 detection 数量(若 status=succeeded)
    if row.get("status") == "succeeded" and row.get("result_summary"):
        result_summary = row["result_summary"]
        if isinstance(result_summary, dict):
            row["detection_count"] = result_summary.get("detection_count", 0)
            row["elapsed_sec"] = result_summary.get("elapsed_sec")
    return row


def cancel_component_detect_task(
    ctx: AppContext, job_id: str, task_id: str
) -> dict[str, Any]:
    """标记任务为 cancelled(可选能力). 任务已进入 running 时不允许取消."""
    from app.repositories.component_detection_task_repository import (
        get_by_task_id,
        mark_cancelled,
    )

    with ctx.session() as session:
        row = get_by_task_id(session, task_id)
        if row is None or row.get("job_id") != job_id:
            raise NotFoundError(message=f"检测任务不存在: task_id={task_id}")
        if row.get("status") in {"succeeded", "failed", "cancelled"}:
            return row
        mark_cancelled(session, task_id)
        session.commit()
        row = get_by_task_id(session, task_id)
    return row or {}


# ---------------------------------------------------------------------------
# 异步包装层
# ---------------------------------------------------------------------------

async def get_component_detect_task_async(ctx: AppContext, job_id: str, task_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(get_component_detect_task, ctx, job_id, task_id)


async def cancel_component_detect_task_async(ctx: AppContext, job_id: str, task_id: str) -> dict[str, Any]:
    return await asyncio.to_thread(cancel_component_detect_task, ctx, job_id, task_id)