import requests
import time

# Test process API
r = requests.post(f'http://localhost:8018/api/jobs/job_20260708_104904_00c36270/process')
print(f"Process API: status code = {r.status_code}")
if r.ok:
    print(f"Response: {r.json()}")

# Poll job status
print("\n--- Polling status ---")
for i in range(20):
    r = requests.get(f'http://localhost:8018/api/jobs/job_20260708_104904_00c36270')
    if r.ok:
        data = r.json()
        print(f"Attempt {i+1}: status = {data.get('status')}")
        if data.get('status') == 'completed':
            print("SUCCESS!")
            break
        if data.get('status') == 'failed':
            print("FAILED!")
            break
    time.sleep(5)
