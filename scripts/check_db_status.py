import psycopg2

conn = psycopg2.connect(
    host='10.231.52.140',
    port='15432',
    dbname='FSLSystem_dev',
    user='FSL_user',
    password='RyxFxkZYQmaC'
)
cur = conn.cursor()
cur.execute('SELECT job_id, status, updated_at FROM cabinet_extra.jobs ORDER BY created_at DESC LIMIT 5')
rows = cur.fetchall()
for r in rows:
    print(f'{r[0]} - {r[1]} - {r[2]}')
conn.close()