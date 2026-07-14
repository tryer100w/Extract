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

cur.execute("UPDATE cabinet_extra.jobs SET status = 'waiting_slot_review', error_message = NULL WHERE job_id = %s", ("job_20260708_104904_00c36270",))
conn.commit()
print("Updated job status to waiting_slot_review")

conn.close()
