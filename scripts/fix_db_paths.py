import os
os.environ['DB_HOST']='10.231.52.140'
os.environ['DB_PORT']='15432'
os.environ['DB_NAME']='FSLSystem_dev'
os.environ['DB_USER']='FSL_user'
os.environ['DB_PASSWORD']='RyxFxkZYQmaC'
import psycopg2
from psycopg2.extras import RealDictCursor

conn = psycopg2.connect(host=os.environ['DB_HOST'], port=os.environ['DB_PORT'], dbname=os.environ['DB_NAME'], user=os.environ['DB_USER'], password=os.environ['DB_PASSWORD'])
cur = conn.cursor(cursor_factory=RealDictCursor)

path_columns = [
    'source_pdf_path',
    'manifest_path', 
    'slot_summary_path',
    'component_summary_path',
    'ocr_summary_path',
    'excel_path'
]

prefixes_to_remove = [
    'data/runtime_data/',
    'data\\runtime_data\\',
    'data/runtime_data',
    'data\\runtime_data',
]

total_fixed = 0

for col in path_columns:
    cur.execute(f"SELECT job_id, {col} FROM cabinet_extra.jobs WHERE {col} IS NOT NULL AND {col} != ''")
    rows = cur.fetchall()
    for row in rows:
        job_id = row['job_id']
        original = row[col]
        fixed = original
        
        for prefix in prefixes_to_remove:
            if fixed.startswith(prefix):
                fixed = fixed[len(prefix):]
                break
        
        if fixed != original:
            cur.execute(f"UPDATE cabinet_extra.jobs SET {col} = %s WHERE job_id = %s", (fixed, job_id))
            total_fixed += 1
            print(f"Fixed {col} for {job_id}: '{original}' -> '{fixed}'")

conn.commit()
print(f"\nTotal fixed: {total_fixed}")
conn.close()
