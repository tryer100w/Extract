"""JobLog 写入 service - 阶段级日志统一入口.

为什么需要 service 层包装:
1. 业务调用点(pipeline_service / mq_consumer / slot_detection / component_review)
   分布在多个线程 / 协程上下文,需要统一的 ctx.session + try/except 降级逻辑,
   避免每个调用点重复样板代码。
2. 失败降级策略由用户决策:写入失败只打 warning,绝不阻塞主流程。
3. 同一 job 同一 step 频繁调用时,不抛 DB 异常中断 pipeline。

不暴露 HTTP API:
按用户决策本次只恢复"写库"能力,不新增 GET /api/jobs/{job_id}/logs 接口;
运维可直接用 SQL 查询 cabinet_extra.job_logs。
"""
from __future__ import annotations

from typing import Any, Optional

from app.core.context import AppContext
from app.core.logger import get_logger
from app.repositories.job_log_repository import insert_log

logger = get_logger(__name__)


# step_name 白名单(阶段级粒度),避免下游调用点拼写漂移
class Step:
    """JobLog step_name 枚举常量.

    新增 step 时在这里集中登记,所有调用点用 Step.SLOT_YOLO 等常量,
    避免拼字符串导致的查询困难。
    """

    # pipeline_service
    PIPELINE_START = "pipeline_start"
    PIPELINE_SLOT_YOLO_START = "slot_yolo_start"
    PIPELINE_SLOT_YOLO_DONE = "slot_yolo_done"
    PIPELINE_SLOT_YOLO_FAILED = "slot_yolo_failed"
    PIPELINE_WAITING_SLOT_REVIEW = "waiting_slot_review"
    PIPELINE_COMPONENT_YOLO_START = "component_yolo_start"
    PIPELINE_COMPONENT_YOLO_DONE = "component_yolo_done"
    PIPELINE_EXCEL_START = "excel_start"
    PIPELINE_COMPLETED = "pipeline_completed"
    PIPELINE_FAILED = "pipeline_failed"
    PIPELINE_SKIPPED_INFLIGHT = "pipeline_skipped_inflight"

    # mq_consumer
    MQ_TASK_RECEIVED = "mq_task_received"
    MQ_TASK_RAN = "mq_task_running"
    MQ_TASK_DONE = "mq_task_done"
    MQ_TASK_FAILED = "mq_task_failed"
    MQ_TASK_CANCELLED = "mq_task_cancelled"
    MQ_TASK_SHORT_CIRCUIT = "mq_task_short_circuit"

    # slot_detection 单仓检测
    DETECT_SLOT_START = "detect_slot_start"
    DETECT_SLOT_DONE = "detect_slot_done"
    DETECT_SLOT_FAILED = "detect_slot_failed"

    # component_review 保存
    REVIEW_SAVE_START = "review_save_start"
    REVIEW_SAVE_DONE = "review_save_done"
    REVIEW_SAVE_FAILED = "review_save_failed"

    # slot_review 保存
    SLOT_REVIEW_SAVE_START = "slot_review_save_start"
    SLOT_REVIEW_SAVE_DONE = "slot_review_save_done"
    SLOT_REVIEW_SAVE_FAILED = "slot_review_save_failed"


# log_level 白名单(为减少 import,直接复用字符串字面量)
LEVEL_INFO = "INFO"
LEVEL_WARNING = "WARNING"
LEVEL_ERROR = "ERROR"


def add_job_log(
    ctx: AppContext,
    job_id: Optional[str],
    step_name: str,
    message: Any,
    *,
    log_level: str = LEVEL_INFO,
) -> None:
    """写入一条 JobLog. 失败降级为 warning,绝不抛错,不阻塞调用方主流程.

    Args:
        ctx: AppContext,用于 ctx.session() 取 Session
        job_id: 任务 ID;若为 None / 空,直接 return(不报错)
        step_name: 阶段名,推荐用 Step.* 常量,字符串会被截断到 128 字符
        message: 日志内容(任意类型,内部 str() 化),超过 4000 字符会被截断
        log_level: 日志级别,默认 INFO;非法值在 repository 内部归一为 INFO
    """
    if not job_id:
        # 早期 job 创建前的日志,无 job_id 关联,跳过即可
        return
    if not step_name:
        step_name = "unknown"

    try:
        with ctx.session() as session:
            insert_log(
                session,
                job_id=job_id,
                log_level=log_level,
                step_name=step_name,
                message=message,
            )
            session.commit()
    except Exception as exc:
        # 写入失败降级:只打 warning,不抛错,绝不阻塞主流程
        logger.warning(
            "[job_log] 写入失败(已降级,不影响主流程): job_id=%s step=%s level=%s err=%s",
            job_id, step_name, log_level, exc,
        )