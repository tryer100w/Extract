"""查最新 job 的 component_summary.json, 看 detection 是否带 mapping_id."""
from dotenv import load_dotenv
load_dotenv('../.env', override=True)
from app.main import init_app_context
from pathlib import Path
import json

ctx = init_app_context()
JOB = "job_20260818_155633_b0a308"

# 查 jobs 表确认 storage_root 和 created_at
from sqlalchemy import text as sql_text
with ctx.session() as s:
    row = s.execute(sql_text(
        "SELECT job_id, employee_id, source_pdf_path, created_at FROM cabinet_extra.jobs WHERE job_id = :jid"
    ), {"jid": JOB}).mappings().first()
print('job row:', dict(row) if row else None)
if row:
    storage = ctx.config["storage"]["root"]
    # 复用 resolve_job_dir
    from app.services.component import resolve_job_dir
    job_dir = resolve_job_dir(Path(ctx.storage_root), dict(row))
    print('job_dir:', job_dir)
    cpath = job_dir / "component_yolo" / "component_summary.json"
    print('summary exists:', cpath.exists())
    if cpath.exists():
        data = json.loads(cpath.read_text(encoding="utf-8"))
        detections = [d for roi in data.get("roi_results", []) for s in roi.get("slot_results", []) for d in s.get("detections", [])]
        print('total detections in json:', len(detections))
        for d in detections[:3]:
            print(' ', {k: (d.get(k) if k != 'bbox_2d' and k != 'bbox_px' else '...') for k in ('detection_id','specification','line1','line2','line3','matched_mapping_key','mapping_id')})
