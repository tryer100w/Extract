"""One-time migration: fix wrong-path jobs.
Moves files from backend/data/runtime_data/... to data/runtime_data/...
and updates the source_pdf_path in the database.
"""
import os
import shutil
import psycopg2

WRONG_PREFIX = r'C:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\backend\data\runtime_data'
RIGHT_PREFIX = r'C:\Users\sesa849613\Desktop\上传\ui-extract-roi-3\data\runtime_data'

conn = psycopg2.connect(host='10.231.52.140', port=15432, dbname='FSLSystem_dev',
                        user='FSL_user', password='RyxFxkZYQmaC', sslmode='disable')
cur = conn.cursor()

# Find jobs with wrong path
cur.execute('''
    SELECT job_id, source_pdf_path
    FROM cabinet_extra.jobs
    WHERE source_pdf_path LIKE %s
''', ('%backend%data%runtime_data%',))

jobs = cur.fetchall()
print(f'Found {len(jobs)} jobs to fix')

moved = 0
updated = 0
missing = 0

for jid, old_path in jobs:
    # Compute new path
    new_path = old_path.replace(WRONG_PREFIX, RIGHT_PREFIX)

    # If file exists at old path, move it
    if os.path.exists(old_path):
        os.makedirs(os.path.dirname(new_path), exist_ok=True)
        if not os.path.exists(new_path):
            shutil.move(old_path, new_path)
            moved += 1
            print(f'  [move] {jid}: {os.path.basename(old_path)}')

        # Also move any sibling files in the same job_dir (manifests, results, etc.)
        old_dir = os.path.dirname(old_path)
        new_dir = os.path.dirname(new_path)
        if os.path.isdir(old_dir):
            for f in os.listdir(old_dir):
                src = os.path.join(old_dir, f)
                dst = os.path.join(new_dir, f)
                if os.path.isfile(src) and not os.path.exists(dst):
                    shutil.move(src, dst)
                    print(f'  [move] {jid}/{f}')
    else:
        # File not found at either location
        if not os.path.exists(new_path):
            missing += 1
            print(f'  [MISSING] {jid}: {old_path}')

    # Update database
    cur.execute('UPDATE cabinet_extra.jobs SET source_pdf_path = %s WHERE job_id = %s',
                (new_path, jid))
    updated += 1

conn.commit()
print(f'\nMigration complete:')
print(f'  Files moved: {moved}')
print(f'  DB records updated: {updated}')
print(f'  Files missing on disk: {missing}')

# Clean up empty directories
import os
for root, dirs, files in os.walk('backend/data/runtime_data', topdown=False):
    for d in dirs:
        full = os.path.join(root, d)
        try:
            if not os.listdir(full):
                os.rmdir(full)
                print(f'  [rmdir] {full}')
        except OSError:
            pass
    if not os.listdir(root) and root != 'backend/data/runtime_data':
        try:
            os.rmdir(root)
        except OSError:
            pass

conn.close()
