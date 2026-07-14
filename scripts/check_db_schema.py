"""Check PostgreSQL schema."""
import psycopg2
conn = psycopg2.connect(
    host='10.231.52.140', port='15432', dbname='FSLSystem_dev',
    user='FSL_user', password='RyxFxkZYQmaC', connect_timeout=5
)
cur = conn.cursor()
cur.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name = 'cabinet_extra'")
if cur.fetchone():
    print('cabinet_extra schema OK')
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'cabinet_extra'")
    tables = [r[0] for r in cur.fetchall()]
    print('Tables:', tables)
    if 'jobs' in tables:
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'cabinet_extra' AND table_name = 'jobs'")
        cols = [r[0] for r in cur.fetchall()]
        print('jobs columns:', cols)
else:
    print('cabinet_extra schema NOT FOUND')
conn.close()
