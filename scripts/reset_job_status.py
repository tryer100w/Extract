import psycopg2
from datetime import datetime

conn = psycopg2.connect(
    host='10.231.52.140',
    port='15432',
    dbname='FSLSystem_dev',
    user='FSL_user',
    password='RyxFxkZYQmaC'
)
cur = conn.cursor()

cur.execute("""
    UPDATE cabinet_extra.jobs 
    SET status = 'uploaded', error_message = NULL, updated_at = %s
    WHERE status = 'processing_ocr'
""", (datetime.now().isoformat(),))
conn.commit()

print(f"Updated {cur.rowcount} jobs")
conn.close()