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

cur.execute("SELECT job_id, status FROM cabinet_extra.jobs WHERE status = 'annotating'")
annotating_jobs = cur.fetchall()
print(f"Found {len(annotating_jobs)} annotating jobs:")
for job in annotating_jobs:
    print(f"  {job['job_id']}")

# Update status to waiting_slot_review
cur.execute("UPDATE cabinet_extra.jobs SET status = 'waiting_slot_review' WHERE status = 'annotating'")
conn.commit()
print(f"\nUpdated {cur.rowcount} jobs to waiting_slot_review")

conn.close()
