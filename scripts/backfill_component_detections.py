# -*- coding: utf-8 -*-
"""回填 component_detections 表.

用途:
- 修复 detection_id 跨 job 冲突导致的数据"消失"问题：
  历史上 build_detection_id(slot_id, idx) 生成的 detection_id 不含 job_id,
  导致不同 job 处理同一 slot_id 时 ON CONFLICT (detection_id) DO UPDATE
  把前一个 job 的行覆盖为后一个 job 的（job_id 也被改写）。
- 该脚本从 corrected_component_summary.json 读取真实数据,
  按新格式 {job_id}_{slot_id}_det_{idx:03d} 重建 detection_id,
  bulk_upsert 回 DB（与正常路径行为一致，自动 join 跳过已存在的 job_id）。

用法:
    # 预演（不写入,只统计）
    python scripts/backfill_component_detections.py --dry-run

    # 实际回填(默认回填诊断中识别出的全部损坏 job)
    python scripts/backfill_component_detections.py --apply

    # 指定某个 job 回填
    python scripts/backfill_component_detections.py --apply --job-ids job_xxx,job_yyy

    # 写入前备份现有 component_detections 到 CSV
    python scripts/backfill_component_detections.py --apply --backup

原理:
- 默认从 <job_root>/component_yolo/corrected_component_summary.json 读;
  缺失则降级到 component_summary.json
- 按 (slot_id, idx) 顺序生成 detection_id = f"{job_id}_{slot_id}_det_{idx:03d}"
- 调用 repository.bulk_upsert,与正常路径相同的 ON CONFLICT (detection_id) 幂等机制
- 历史已被覆盖的旧 detection_id 行不会被清理（数量极小,不阻塞业务）。
  如确需清理,另写脚本按旧格式前缀匹配删除。

注意:
- 不会触碰 JSON / Excel 等产物,只回填 DB.
- 不会触碰 jobs.status(维持现状,completed 仍 completed)
- 多次执行幂等(bulk_upsert)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Iterable

# 允许脚本独立运行(无需安装后端依赖) — 直接走 psycopg2
import psycopg2
from psycopg2.extras import RealDictCursor, execute_values

# --- 路径与配置 ---
ROOT = Path(r"C:\Users\sesa849613\Desktop\上传\ui-extract-roi-3")
RUNTIME_DATA = ROOT / "backend" / "data" / "runtime_data"

DB_DSN = dict(
    host="10.231.52.140",
    port=15432,
    dbname="FSLSystem_dev",
    user="FSL_user",
    password="RyxFxkZYQmaC",
    sslmode="disable",
    connect_timeout=10,
)

# 诊断中识别出的所有"DB/JSON 元件数严重不一致"的 job
DEFAULT_BACKFILL_JOB_IDS = [
    "job_20260812_113314_b5bfb9",
    "job_20260812_102609_62ee8c",
    "job_20260812_104303_095bb7",
    "job_20260812_101313_ac5078",
    "job_20260812_090339_dad0af",
    "job_20260811_163713_86039c",
    "job_20260811_153332_60df99",
    "job_20260811_133836_bc376d",
    "job_20260807_092759_70a351",
]

# DB 列与 JSON detection 字段映射
_DB_COLUMNS = (
    "job_id", "slot_id", "detection_id", "score",
    "id_text", "specification",
    "line1", "line2", "line3", "line4",
    "top_left_corner", "top_right_corner",
    "review_reason", "style",
)
_COL_MAX = {
    "detection_id": 64, "id_text": 64, "specification": 64,
    "line1": 64, "line2": 64, "line3": 64, "line4": 64,
    "top_left_corner": 32, "top_right_corner": 32, "review_reason": 64,
}
_VALID_STYLES = ("白底红字", "白底黑字", "红底白字", "黑底白字")
_DEFAULT_STYLE = "白底黑字"


def _trunc(s, n):
    if s is None:
        return ""
    s = str(s)
    return s[:n] if len(s) > n else s


def _norm_style(v):
    s = str(v or "").strip()
    return s if s in _VALID_STYLES else _DEFAULT_STYLE


def _norm_score(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def find_job_dir(job_id: str) -> Path | None:
    """按 employee/date/job_id 结构在 runtime_data 找 job 目录."""
    for d in RUNTIME_DATA.glob(f"*/[0-9][0-9][0-9][0-9]-*/{job_id}"):
        if d.is_dir():
            return d
    # 兜底: 任意 employee + 任意日期 + job_id(防止日期格式不匹配)
    for d in RUNTIME_DATA.glob(f"*/*/{job_id}"):
        if d.is_dir():
            return d
    return None


def load_component_summary(job_dir: Path) -> tuple[dict, str]:
    """读 corrected 优先,缺失则降级 raw."""
    for fname, label in [
        ("component_yolo/corrected_component_summary.json", "corrected"),
        ("component_yolo/component_summary.json", "raw"),
    ]:
        p = job_dir / fname
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8")), label
            except Exception as e:
                print(f"  [WARN] {p} 解析失败: {e}")
    return {}, "missing"


def collect_rows(job_id: str) -> tuple[list[dict], dict]:
    """从 JSON 收集 (job_id, slot_id, detection_id, ...)."""
    job_dir = find_job_dir(job_id)
    if job_dir is None:
        return [], {"error": "job_dir_not_found"}

    data, src = load_component_summary(job_dir)
    if not data.get("roi_results"):
        return [], {"error": "no_roi_results", "src": src, "job_dir": str(job_dir)}

    rows: list[dict] = []
    n_slots = 0
    n_dets = 0
    for roi in data.get("roi_results", []) or []:
        for slot in roi.get("slot_results", []) or []:
            slot_id = str(slot.get("slot_id", "") or "").strip()
            slot_idx = slot.get("slot_index", 0)
            if not slot_id:
                continue
            n_slots += 1
            for idx, det in enumerate(slot.get("detections", []) or []):
                n_dets += 1
                rows.append({
                    "job_id": job_id,
                    "slot_id": slot_id,
                    # 新格式: {job_id}_{slot_id}_det_{idx:03d}
                    "detection_id": f"{job_id}_{slot_id}_det_{idx:03d}",
                    "score": _norm_score(det.get("score")),
                    "id_text": _trunc(det.get("id_text"), _COL_MAX["id_text"]),
                    "specification": _trunc(det.get("specification"), _COL_MAX["specification"]),
                    "line1": _trunc(det.get("line1"), _COL_MAX["line1"]),
                    "line2": _trunc(det.get("line2"), _COL_MAX["line2"]),
                    "line3": _trunc(det.get("line3"), _COL_MAX["line3"]),
                    "line4": _trunc(det.get("line4"), _COL_MAX["line4"]),
                    "top_left_corner": _trunc(det.get("top_left_corner"), _COL_MAX["top_left_corner"]),
                    "top_right_corner": _trunc(det.get("top_right_corner"), _COL_MAX["top_right_corner"]),
                    "review_reason": _trunc(det.get("review_reason"), _COL_MAX["review_reason"]),
                    "style": _norm_style(det.get("style")),
                })
    return rows, {"src": src, "job_dir": str(job_dir), "slots": n_slots, "dets": n_dets}


def backup_existing(conn, job_id: str, out_dir: Path) -> Path:
    """把某 job 现有 component_detections 导出为 CSV,便于回滚时人工核对."""
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{job_id}_before_backfill.csv"
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT id, job_id, slot_id, detection_id, score, id_text, specification,
                   line1, line2, line3, line4, top_left_corner, top_right_corner,
                   review_reason, style, created_at, updated_at
            FROM cabinet_extra.component_detections WHERE job_id = %s ORDER BY id
        """, (job_id,))
        rows = cur.fetchall()
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        if not rows:
            f.write("(empty)\n")
            return p
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return p


def bulk_upsert(conn, rows: list[dict]) -> int:
    """执行 INSERT ... ON CONFLICT (detection_id) DO UPDATE 批量回填."""
    if not rows:
        return 0
    # execute_values 需要按列顺序的元组
    values = [tuple(r[c] for c in _DB_COLUMNS) for r in rows]
    placeholders = "(" + ",".join(["%s"] * len(_DB_COLUMNS)) + ")"
    sql = f"""
        INSERT INTO cabinet_extra.component_detections ({", ".join(_DB_COLUMNS)})
        VALUES %s
        ON CONFLICT (detection_id) DO UPDATE
        SET job_id = EXCLUDED.job_id,
            slot_id = EXCLUDED.slot_id,
            score = EXCLUDED.score,
            id_text = EXCLUDED.id_text,
            specification = EXCLUDED.specification,
            line1 = EXCLUDED.line1, line2 = EXCLUDED.line2,
            line3 = EXCLUDED.line3, line4 = EXCLUDED.line4,
            top_left_corner = EXCLUDED.top_left_corner,
            top_right_corner = EXCLUDED.top_right_corner,
            review_reason = EXCLUDED.review_reason,
            style = EXCLUDED.style,
            updated_at = CURRENT_TIMESTAMP
    """
    with conn.cursor() as cur:
        execute_values(cur, sql, values, template=placeholders, page_size=500)
        affected = cur.rowcount
    conn.commit()
    return affected or 0


def get_count(conn, job_id: str) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM cabinet_extra.component_detections WHERE job_id = %s", (job_id,))
        return cur.fetchone()[0]


def main():
    ap = argparse.ArgumentParser(description="回填 component_detections 表(修复 detection_id 跨 job 冲突)")
    ap.add_argument("--apply", action="store_true", help="实际写入 DB(默认 dry-run)")
    ap.add_argument("--job-ids", default="", help="逗号分隔的 job_id 列表,缺省回填诊断识别出的所有 job")
    ap.add_argument("--backup", action="store_true", help="写入前把现有 DB 数据导出 CSV")
    ap.add_argument("--backup-dir", default="", help="备份目录,缺省 scripts/_backfill_backup/")
    args = ap.parse_args()

    job_ids = [s.strip() for s in args.job_ids.split(",") if s.strip()] or DEFAULT_BACKFILL_JOB_IDS
    backup_dir = Path(args.backup_dir) if args.backup_dir else ROOT / "scripts" / "_backfill_backup"
    mode = "APPLY" if args.apply else "DRY-RUN"

    print(f"=== 回填 component_detections [{mode}]  job 数: {len(job_ids)} ===")
    for jid in job_ids:
        print(f"  - {jid}")
    if not args.apply:
        print("  (未加 --apply, 仅打印, 不写入)")
    print()

    conn = psycopg2.connect(**DB_DSN)
    try:
        grand_total_dets = 0
        grand_total_affected = 0
        for jid in job_ids:
            print(f"--- {jid} ---")
            rows, info = collect_rows(jid)
            if "error" in info:
                print(f"  [SKIP] {info['error']}  {info.get('job_dir','')}")
                print()
                continue
            before = get_count(conn, jid)
            print(f"  src={info['src']}  slots={info['slots']}  dets={len(rows)}  DB_before={before}")

            if args.backup:
                bp = backup_existing(conn, jid, backup_dir)
                print(f"  backup -> {bp}")

            if not args.apply:
                print(f"  [DRY-RUN] would upsert {len(rows)} rows")
                grand_total_dets += len(rows)
                print()
                continue

            affected = bulk_upsert(conn, rows)
            after = get_count(conn, jid)
            print(f"  upsert affected={affected}  DB_after={after}  (delta={after - before:+d})")
            grand_total_dets += len(rows)
            grand_total_affected += affected
            print()

        print("=== 汇总 ===")
        print(f"  总回填行数: {grand_total_dets}")
        if args.apply:
            print(f"  总受影响行(insert+update): {grand_total_affected}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
