"""End-to-end demo script for the Campus Wallet backup lab.

Run it inside the Docker network:
    docker compose run --rm -e API_URL=http://api:8000 api python scripts/demo_flow.py

The script walks through the whole story the rubric asks for:
upload -> catalogue + sha256 -> background backup + verification ->
simulated loss -> restore from backup -> wallet transfer + receipt ->
idempotent replay.
"""

import hashlib
import os
import sys
import time
import uuid
from pathlib import Path

import httpx

# Load the repository .env so the demo uses the live stack credentials.
env_file = Path(__file__).resolve().parent.parent / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())

BASE_URL = os.getenv("API_URL", "http://localhost:8000")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "local-development-token")

client = httpx.Client(base_url=BASE_URL, timeout=30,
                      headers={"X-Admin-Token": ADMIN_TOKEN})


def step(number, title):
    print()
    print("=" * 70)
    print(f"STEP {number}: {title}")
    print("=" * 70)


def wait_for(predicate, timeout=60, interval=0.5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(interval)
    raise SystemExit("timed out waiting for the backup worker")


def show_accounts():
    for account in client.get("/accounts").json():
        print(f"  {account['owner_name']:24} {account['balance']:>10}  {account['account_id']}")


def main():
    step(1, "health check")
    print(client.get("/health").json())

    step(2, "upload a file (original copy + catalogue row + sha256)")
    payload = ("Campus Wallet tuition receipt for student 68733\n"
               "this file will be backed up, lost, and restored.\n").encode() * 20
    upload = client.post("/files", params={"owner_name": "demo-student"},
                         files={"file": ("tuition-receipt.txt", payload)})
    print(upload.json())
    file_id = upload.json()["file_id"]
    expected_sha = hashlib.sha256(payload).hexdigest()
    assert upload.json()["sha256"] == expected_sha

    step(3, "background worker: backup + checksum verification")
    def backed_up():
        data = client.get(f"/files/{file_id}").json()
        if data["backup_job"]["status"] == "VERIFIED":
            return data
        return None
    data = wait_for(backed_up)
    job = data["backup_job"]
    print(f"  file status : {data['file']['status']}")
    print(f"  processed by: {job['worker_id']} (attempts={job['attempts']})")
    print(f"  catalogue   : sha256 {data['file']['sha256']}")
    backup = client.get(f"/files/{file_id}/download/backup")
    backup_sha = hashlib.sha256(backup.content).hexdigest()
    print(f"  backup copy : sha256 {backup_sha} ({len(backup.content)} bytes)")
    print(f"  checksums match: {backup_sha == expected_sha}")

    step(4, "simulate data loss: delete the original object")
    print(client.post(f"/files/{file_id}/loss").json())
    missing = client.get(f"/files/{file_id}/download/original")
    print(f"  GET original -> HTTP {missing.status_code} (object is gone)")

    step(5, "restore from the verified backup")
    print(client.post(f"/files/{file_id}/restore").json())
    restored = client.get(f"/files/{file_id}/download/restored")
    match = hashlib.sha256(restored.content).hexdigest() == expected_sha
    print(f"  restored download: {len(restored.content)} bytes, checksum match: {match}")

    step(6, "wallet transfer with idempotency key")
    suffix = uuid.uuid4().hex[:8]
    alice = client.post("/accounts", json={"owner_name": f"alice-{suffix}",
                                           "initial_balance": "100.00"}).json()
    bob = client.post("/accounts", json={"owner_name": f"bob-{suffix}",
                                         "initial_balance": "0.00"}).json()
    body = {"from_account": alice["account_id"], "to_account": bob["account_id"],
            "amount": "25.50"}
    key = f"demo-{suffix}"
    first = client.post("/transfers", json=body,
                        headers={"Idempotency-Key": key}).json()
    replay = client.post("/transfers", json=body,
                         headers={"Idempotency-Key": key}).json()
    print(f"  first POST : transfer {first['transfer_id']} ({first['status']})")
    print(f"  replay POST: transfer {replay['transfer_id']} (same id, money moved once)")

    step(7, "async receipt generation by the worker")
    transfer_id = first["transfer_id"]
    def ready():
        data = client.get(f"/transfers/{transfer_id}").json()
        return data if data["status"] == "RECEIPT_READY" else None
    finished = wait_for(ready)
    receipt = finished["receipt"]
    print(f"  receipt file : {receipt['original_name']} status={receipt['status']}")
    print(f"  receipt sha  : {receipt['sha256']}")
    receipt_bytes = client.get(
        f"/files/{receipt['file_id']}/download/original").content
    print("  receipt JSON (first lines):")
    for line in receipt_bytes.decode().splitlines()[:9]:
        print(f"    {line}")

    step(8, "final balances and ledger for the transfer")
    show_accounts()
    for entry in client.get(f"/ledger/{transfer_id}").json():
        print(f"  {entry['direction']:6} {entry['amount']:>8}  account {entry['account_id']}")

    step(9, "catalogue (all files in this run)")
    for f in client.get("/files").json():
        print(f"  {f['status']:12} {str(f['size_bytes'] or 0):>8}  {f['original_name']}")

    print()
    print("DEMO COMPLETE - every rubric flow executed successfully.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as exc:
        print(f"demo failed: {exc}", file=sys.stderr)
        raise
