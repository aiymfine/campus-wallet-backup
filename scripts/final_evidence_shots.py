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

if MODE == "health":
    response = httpx.get(f"{API}/health", timeout=15)
    print("GET /health ->", response.status_code)
    print(json.dumps(response.json(), indent=2))
elif MODE == "receipt":
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT file_id FROM files WHERE file_kind='RECEIPT' "
            "ORDER BY created_at DESC LIMIT 1"
        )
        file_id = cur.fetchone()[0]
    print(f"latest wallet receipt — GET /files/{file_id}/download/original:")
    print(httpx.get(f"{API}/files/{file_id}/download/original", timeout=15).text)
elif MODE == "backup":
    with psycopg.connect(DB) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT file_id FROM files WHERE file_kind='UPLOAD' AND status='RESTORED' "
            "ORDER BY updated_at DESC LIMIT 1"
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
else:
    raise SystemExit(f"unknown mode: {MODE}")
