"""完整验证: 检测路径是否写 (det_db_id, mapping_id) 到 Redis."""
from dotenv import load_dotenv
load_dotenv('../.env', override=True)
from app.main import init_app_context
from sqlalchemy import text as sql_text
import json
from pathlib import Path

ctx = init_app_context()
PREFIX = "cabinet_extra:component_detection_to_mapping:v1:"
r = ctx.redis

# 1) 看所有近期 job 及其 detection 数
with ctx.session() as s:
    rows = s.execute(sql_text(
        "SELECT job_id, COUNT(*) AS n "
        "FROM cabinet_extra.component_detections "
        "GROUP BY job_id ORDER BY MAX(id) DESC LIMIT 10"
    )).mappings().all()
print('recent jobs detections counts:')
for row in rows:
    print(' ', dict(row))

# 2) Redis 键总数
keys = sorted(list(r.scan_iter(match=f"{PREFIX}*")))
print(f'\nRedis detection→mapping keys: {len(keys)}')
# 3) 取最近一个有检测的 job，看其 detections + redis 状态
JOB = rows[0]['job_id'] if rows else None
print(f'\nusing JOB={JOB}')

with ctx.session() as s:
    detections = s.execute(sql_text(
        "SELECT id, slot_id, detection_id, line1, line2, line3, id_text "
        "FROM cabinet_extra.component_detections "
        "WHERE job_id = :jid ORDER BY id LIMIT 20"
    ), {"jid": JOB}).mappings().all()

with_hits = 0
without_hits = 0
for d in detections:
    v = r.get(f"{PREFIX}{int(d['id'])}")
    if v:
        with_hits += 1
    else:
        without_hits += 1
print(f'first 20 detections of JOB={JOB}: with redis={with_hits} without={without_hits}')
for d in detections[:10]:
    v = r.get(f"{PREFIX}{int(d['id'])}")
    print(f"  det_id={int(d['id'])} redis={v} line1={d['line1']!r} line2={d['line2']!r}")
