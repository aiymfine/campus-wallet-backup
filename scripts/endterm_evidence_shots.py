"""Prints the three evidence payloads required by the final submission
screenshots: an API response, a wallet receipt, and a file/backup result —
each showing RUN_ID. Runs inside the api container."""
import hashlib
import json
import os
import sys

import httpx
import psycopg

API = os.getenv("API_URL", "http://localhost:8000")
TOKEN = os.environ["ADMIN_TOKEN"]
DB = os.environ["DATABASE_URL"]
MODE = sys.argv[1] if len(sys.argv) > 1 else "health"
RUN = "CWFB-68733-RUN01"

if MODE == "health":
    response = httpx.get(f"{API}/health", timeout=15)
    print("GET /health ->", response.status_code)
    print(json.dumps(response.json(), indent=2))
elif MODE == "receipt":
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT file_id FROM files WHERE file_kind='RECEIPT' AND run_id=%s "
            "ORDER BY created_at DESC LIMIT 1",
            (RUN,),
        )
        file_id = cur.fetchone()[0]
    print(f"latest wallet receipt — GET /files/{file_id}/download/original:")
    print(httpx.get(f"{API}/files/{file_id}/download/original", timeout=15).text)
elif MODE == "backup":
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT file_id FROM files WHERE file_kind='UPLOAD' AND status='RESTORED' AND run_id=%s "
            "ORDER BY updated_at DESC LIMIT 1",
            (RUN,),
        )
        file_id = cur.fetchone()[0]
    details = httpx.get(f"{API}/files/{file_id}", timeout=15).json()
    file = details["file"]
    job = details.get("backup_job") or {}
    print(f"catalogue row — GET /files/{file_id}:")
    print(json.dumps({k: file.get(k) for k in (
        "file_id", "run_id", "original_name", "status", "sha256", "size_bytes",
        "backup_key", "restored_key")}, indent=2))
    print("backup_job:", json.dumps({k: job.get(k) for k in (
        "status", "worker_id", "attempts")}))
    print("hash comparison (recomputed now vs catalogue):")
    for kind in ("backup", "restored"):
        data = httpx.get(f"{API}/files/{file_id}/download/{kind}", timeout=15).content
        digest = hashlib.sha256(data).hexdigest()
        verdict = "MATCH" if digest == file["sha256"] else "MISMATCH"
        print(f"  {kind:9} sha256 = {digest}  {verdict}")
    print(f"  catalogue sha256 = {file['sha256']}")
elif MODE == "check":
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT run_id, file_kind, status, count(*) FROM files "
            "GROUP BY run_id, file_kind, status ORDER BY run_id, file_kind, status"
        )
        print("files inventory (run_id, kind, status, count):")
        for row in cur.fetchall():
            print("   ", row)
        cur.execute(
            "SELECT file_id, run_id, file_kind, status, size_bytes, sha256 "
            "FROM files WHERE run_id=%s ORDER BY updated_at DESC",
            (RUN,),
        )
        print("RUN01 files (latest first):")
        for row in cur.fetchall():
            print("   ", row[0], row[1], row[2], row[3], row[4], row[5][:16] + "...")
else:
    raise SystemExit(f"unknown mode: {MODE}")
