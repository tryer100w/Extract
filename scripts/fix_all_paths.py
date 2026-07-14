"""One-time migration: fix all wrong-path jobs.

Migrates data from 3 source locations to the canonical target:
  - C:/Users/sesa849613/ui_extract_roi_data/...  (old default)
  - C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/backend/data/runtime_data/...  (recent wrong)
to:
  - C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/data/runtime_data/...  (canonical)

Updates ALL 6 path fields in the database.
"""
import os
import shutil
import psycopg2

# Canonical target (matches config/config.yaml storage.root_dir)
RIGHT_PREFIX = r'C:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\data\runtime_data'

# Wrong source prefixes that need to be replaced
WRONG_PREFIXES = [
    r'C:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\backend\data\runtime_data',
    r'C:\Users\sesa849613\ui_extract_roi_data',
    r'C:/Users/sesa849613/Desktop/上传/ui-extract-roi-3/backend/data/runtime_data',
    r'C:/Users/sesa849613/ui_extract_roi_data',
]

# Source directories to scan for files to move
SOURCE_DIRS = [
    r'C:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\backend\data\runtime_data',
    r'C:\Users\sesa849613\ui_extract_roi_data',
]

PATH_COLUMNS = [
    'source_pdf_path',
    'manifest_path',
    'slot_summary_path',
    'component_summary_path',
    'ocr_summary_path',
    'excel_path',
]

conn = psycopg2.connect(host='10.231.52.140', port=15432, dbname='FSLSystem_dev',
                        user='FSL_user', password='RyxFxkZYQmaC', sslmode='disable')
cur = conn.cursor()

# Step 1: Move files from source directories to target
moved = 0
print('=== Step 1: Moving files from source directories ===')
for source_dir in SOURCE_DIRS:
    if not os.path.isdir(source_dir):
        print(f'  Source dir not found: {source_dir}')
        continue

    for emp_id in os.listdir(source_dir):
        emp_path = os.path.join(source_dir, emp_id)
        if not os.path.isdir(emp_path):
            continue

        for date in os.listdir(emp_path):
            date_path = os.path.join(emp_path, date)
            if not os.path.isdir(date_path):
                continue

            for job_id in os.listdir(date_path):
                src_job_dir = os.path.join(date_path, job_id)
                dst_job_dir = os.path.join(RIGHT_PREFIX, emp_id, date, job_id)
                if not os.path.isdir(src_job_dir):
                    continue

                # Skip if already at target
                if os.path.normpath(src_job_dir) == os.path.normpath(dst_job_dir):
                    continue

                # If target doesn't exist, move whole directory
                if not os.path.exists(dst_job_dir):
                    os.makedirs(os.path.dirname(dst_job_dir), exist_ok=True)
                    shutil.move(src_job_dir, dst_job_dir)
                    moved += 1
                    print(f'  [move dir] {emp_id}/{date}/{job_id}')
                else:
                    # Target exists, merge files
                    for item in os.listdir(src_job_dir):
                        src = os.path.join(src_job_dir, item)
                        dst = os.path.join(dst_job_dir, item)
                        if os.path.isdir(src):
                            if not os.path.exists(dst):
                                shutil.move(src, dst)
                                moved += 1
                                print(f'  [move dir] {emp_id}/{date}/{job_id}/{item}')
                        elif os.path.isfile(src):
                            if not os.path.exists(dst):
                                shutil.move(src, dst)
                                moved += 1
                                print(f'  [move] {emp_id}/{date}/{job_id}/{item}')

print(f'  Total items moved: {moved}')

# Step 2: Update database path columns
print('\n=== Step 2: Updating database path columns ===')
total_updated = 0
for col in PATH_COLUMNS:
    col_updated = 0
    for wrong_prefix in WRONG_PREFIXES:
        # Also try the relative form
        for prefix_variant in [wrong_prefix, wrong_prefix.replace('\\', '/')]:
            cur.execute(f'''
                UPDATE cabinet_extra.jobs
                SET {col} = REPLACE({col}, %s, %s)
                WHERE {col} LIKE %s
            ''', (prefix_variant, RIGHT_PREFIX, f'%{prefix_variant}%'))
            col_updated += cur.rowcount
    if col_updated > 0:
        print(f'  {col}: updated {col_updated} records')
    total_updated += col_updated

# Also handle relative paths like "data\runtime_data\..."
print('\n=== Step 3: Converting relative paths to absolute ===')
for col in PATH_COLUMNS:
    cur.execute(f'''
        SELECT job_id, employee_id, {col}, created_at
        FROM cabinet_extra.jobs
        WHERE {col} IS NOT NULL
          AND {col} NOT LIKE 'C:%%'
          AND {col} NOT LIKE '/%%'
    ''')
    relative_paths = cur.fetchall()
    col_updated = 0
    for jid, emp_id, rel_path, created_at in relative_paths:
        # Construct absolute path under RIGHT_PREFIX
        date_part = created_at[:10] if created_at else '1970-01-01'
        # rel_path should be like "data\runtime_data\<emp_id>\<date>\<job_id>\..."
        # We want to convert it to RIGHT_PREFIX + remainder
        norm_rel = rel_path.replace('\\', '/')
        # Find "runtime_data" or "data" position
        markers = ['runtime_data/', 'data/runtime_data/']
        remainder = None
        for marker in markers:
            idx = norm_rel.find(marker)
            if idx >= 0:
                remainder = norm_rel[idx + len(marker):]
                break
        if remainder:
            new_abs_path = os.path.join(RIGHT_PREFIX, remainder).replace('\\', '/')
            cur.execute(f'UPDATE cabinet_extra.jobs SET {col} = %s WHERE job_id = %s',
                        (new_abs_path, jid))
            col_updated += 1
    if col_updated > 0:
        print(f'  {col}: converted {col_updated} relative paths to absolute')
    total_updated += col_updated

conn.commit()
print(f'\n=== Total DB records updated: {total_updated} ===')

# Step 4: Clean up empty source directories
print('\n=== Step 4: Cleaning up empty source directories ===')
removed = 0
for source_dir in SOURCE_DIRS:
    if not os.path.isdir(source_dir):
        continue
    for root, dirs, files in os.walk(source_dir, topdown=False):
        for d in dirs:
            full = os.path.join(root, d)
            try:
                if not os.listdir(full):
                    os.rmdir(full)
                    removed += 1
            except OSError:
                pass
        if root != source_dir:
            try:
                if not os.listdir(root):
                    os.rmdir(root)
                    removed += 1
            except OSError:
                pass

print(f'  Removed {removed} empty directories')

conn.close()
print('\nMigration done!')
