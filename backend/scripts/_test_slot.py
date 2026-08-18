"""复现: 仓位审核页接口是否正常返回."""
from app.core.config import build_app_context
from pathlib import Path
from app.services.jobs.service import get_slot_review_view, get_review_status

ctx = build_app_context(Path('app/main.py'))
job_id = 'job_20260817_091229_2d831d'
try:
    r = get_slot_review_view(ctx, job_id)
    print('get_slot_review_view OK: keys=', list(r.keys()) if isinstance(r, dict) else type(r))
    if isinstance(r, dict):
        payload = r.get('data', r)
        if 'rois' in payload:
            print(f'  rois={len(payload["rois"])}')
            for roi in payload['rois'][:1]:
                print(f'    {roi.get("roi_id")}: slots={len(roi.get("slots", []))}')
except Exception as e:
    import traceback
    traceback.print_exc()

try:
    rs = get_review_status(ctx, job_id)
    print('get_review_status OK:', list(rs.keys()) if isinstance(rs, dict) else type(rs))
except Exception as e:
    import traceback
    traceback.print_exc()