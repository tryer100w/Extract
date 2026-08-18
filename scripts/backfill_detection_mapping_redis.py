"""为历史 component_detections 回填 Redis 的 detection→mapping 键值对.

背景:
  "覆盖元件映射表"依赖 Redis 中预先写入的
      cabinet_extra:component_detection_to_mapping:v1:{component_detections.id}
          → str(component_mappings.id)
  该键值对在检测阶段(代码已改)会自动写入; 但对在改动前已检测完成的历史任务,
  检测时没有写 Redis, 需要本脚本一次性回填。

匹配规则:
  对每条 component_detections 行, 用 (line1, line2) 在 component_mappings 表中
  精确匹配一条记录(两者都与映射行 line1/line2 相等), 把 (detection_id, mapping_id)
  写入 Redis。匹配不到的行跳过。

用法:
  cd backend && python scripts/backfill_detection_mapping_redis.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import text as sql_text

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=True)
# app 包位于 backend/ 下
sys.path.insert(0, str(ROOT / "backend"))

from app.main import init_app_context  # noqa: E402

_PREFIX = "cabinet_extra:component_detection_to_mapping:v1:"
_TTL = 3600


def backfill(ctx, job_id: str | None = None) -> int:
    """回填全部(或指定 job)的 detection→mapping Redis 键值对. 返回写入数量."""
    redis_client = ctx.redis
    if redis_client is None:
        print("[backfill] Redis 不可用, 跳过")
        return 0

    params: dict = {}
    job_filter = ""
    if job_id:
        job_filter = "WHERE cd.job_id = :jid"
        params["jid"] = job_id

    with ctx.session() as session:
        rows = session.execute(sql_text(f"""
            SELECT cd.id, cd.line1, cd.line2
            FROM cabinet_extra.component_detections cd
            {job_filter}
            ORDER BY cd.id
        """), params).mappings().all()
        print(f"[backfill] 待处理 detections: {len(rows)}")

        written = 0
        skipped = 0
        # 每行都用 (line1, line2) 精确匹配 component_mappings
        for row in rows:
            l1 = (row["line1"] or "").strip()
            l2 = (row["line2"] or "").strip()
            m = session.execute(sql_text(
                "SELECT id FROM cabinet_extra.component_mappings "
                "WHERE line1 = :l1 AND line2 = :l2 "
                "ORDER BY id LIMIT 1"
            ), {"l1": l1, "l2": l2}).mappings().first()
            if not m:
                skipped += 1
                continue
            mapping_id = int(m["id"])
            redis_client.setex(
                f"{_PREFIX}{int(row['id'])}", _TTL, str(mapping_id)
            )
            written += 1
            if written <= 10 or written % 100 == 0:
                print(f"  det_id={int(row['id'])} -> mapping_id={mapping_id}")
        print(f"[backfill] 完成: 写入={written} 跳过(无匹配)={skipped}")
        return written


if __name__ == "__main__":
    ctx = init_app_context()
    target = sys.argv[1] if len(sys.argv) > 1 else None
    if target == "--job":
        job = sys.argv[2] if len(sys.argv) > 2 else None
        if not job:
            print("用法: python scripts/backfill_detection_mapping_redis.py --job <job_id>")
            sys.exit(1)
        backfill(ctx, job_id=job)
    else:
        backfill(ctx)
