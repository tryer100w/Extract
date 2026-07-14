"""Verify migration result."""
import os
import psycopg2

conn = psycopg2.connect(host='10.231.52.140', port=15432, dbname='FSLSystem_dev',
                        user='FSL_user', password='RyxFxkZYQmaC', sslmode='disable')
cur = conn.cursor()

# Check for any remaining wrong paths
cur.execute('SELECT COUNT(*) FROM cabinet_extra.jobs WHERE source_pdf_path LIKE %s', ('%backend%data%',))
print(f'Remaining wrong-path jobs: {cur.fetchone()[0]}')

# Total jobs and their status
cur.execute('SELECT status, COUNT(*) FROM cabinet_extra.jobs GROUP BY status ORDER BY status')
print('\nJob status counts:')
for status, count in cur.fetchall():
    print(f'  {status}: {count}')

# Check path correctness of recent uploads
cur.execute('SELECT job_id, source_pdf_path FROM cabinet_extra.jobs ORDER BY created_at DESC LIMIT 5')
print('\nMost recent jobs:')
for r in cur.fetchall():
    exists = os.path.exists(r[1])
    status_str = 'EXISTS' if exists else 'MISSING'
    print(f'  {r[0]}: {status_str}')
    print(f'    {r[1]}')

conn.close()
