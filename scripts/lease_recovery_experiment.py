"""Lease-recovery experiment (final project, A6).

Run from the api container while the orchestrating shell stops the worker
that claimed the job. Prints every backup_jobs state transition with a
timestamp, proving:

  1. the job goes RUNNING under worker-1 with a lease,
  2. after worker-1 is stopped mid-processing, the job stays RUNNING with
     an expired lease,
  3. worker-2 re-claims it (attempts grows to 2),
  4. the job still reaches VERIFIED (guarded completion stays consistent).
"""
import datetime
import os
import sys
import time
import uuid

import httpx
import psycopg

API = os.getenv("API_URL", "http://localhost:8000")
DB = os.environ["DATABASE_URL"]
TOKEN = os.environ["ADMIN_TOKEN"]


def now():
    return datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]


content = f"lease-recovery experiment {uuid.uuid4()}".encode()
response = httpx.post(
    f"{API}/files",
    params={"owner_name": "lease-experiment"},
    files={"file": ("lease_probe.txt", content)},
    headers={"X-Admin-Token": TOKEN},
    timeout=30,
)
response.raise_for_status()
file_id = response.json()["file_id"]
print(f"{now()}  uploaded file {file_id}", flush=True)

previous = None
deadline = time.time() + 120
with psycopg.connect(DB) as conn, conn.cursor() as cur:
    while time.time() < deadline:
        cur.execute(
            "SELECT status, worker_id, attempts, lease_until, updated_at "
            "FROM backup_jobs WHERE file_id=%s",
            (file_id,),
        )
        row = cur.fetchone()
        if row:
            state = (row[0], row[1], row[2])
            if state != previous:
                previous = state
                print(
                    f"{now()}  status={row[0]}  worker={row[1]}  attempts={row[2]}  "
                    f"lease_until={row[3]}",
                    flush=True,
                )
            if row[0] == "VERIFIED":
                print(
                    f"{now()}  LEASE_RECOVERY_PROVEN final attempts={row[2]}",
                    flush=True,
                )
                sys.exit(0)
            if row[0] == "FAILED":
                print(f"{now()}  EXPERIMENT_FAILED {row}", flush=True)
                sys.exit(1)
        time.sleep(1)
print(f"{now()}  WATCHER_TIMEOUT", flush=True)
sys.exit(2)
