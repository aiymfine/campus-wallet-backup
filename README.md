# Campus Wallet — Receipt Backup and Recovery

CSS4004 Distributed and Cloud Computing — final project.

One system, two assessments:

- **Endterm pre-defense (40 pts):** file upload, S3 catalogue metadata, SHA-256
  verification, background backup, simulated original loss, restore.
- **Final project (100 pts):** atomic campus-wallet transfers, double-entry
  ledger, deterministic JSON receipts, receipt backup, three YugabyteDB
  nodes, two backup workers, lease recovery, Raft failure experiments.

FastAPI writes wallet and catalogue data to **YugabyteDB** (YSQL). Uploads
and generated wallet receipts are stored in **MinIO**, a self-hosted
S3-compatible object store, under `originals/`. Backup workers copy objects
to `backups/`, download them again, and compare SHA-256 hashes before
marking jobs `VERIFIED`. Restore copies a verified backup to `restored/`
and verifies the restored bytes.

A wallet transaction and its pending receipt metadata commit together in
YugabyteDB. Receipt generation and the S3 upload happen afterwards in a
worker. The receipt key and JSON content are deterministic, so retries do
not create a second financial transaction.

## Architecture

```
                              claim job (SKIP LOCKED + lease, guarded completion)
  client ──▶ FastAPI api ──┐        ┌────────────────────────────────┐
                            │        ▼                                │
              catalogue     │   backup worker(s)                     │
              + sha256      │   1. generate receipt JSON (if any)    │
                            │   2. read original, verify sha256      │
                            │   3. copy original ─▶ backups/         │
                            │   4. read backup back, verify sha256   │
                            │   5. VERIFIED only if both match       │
                            ▼        │                                │
                      ┌───────────┐  │        ┌───────────────────────┴──┐
                      │ YugabyteDB│  └───────▶│ MinIO (S3 API)           │
                      │ YSQL      │           │ originals/<run>/...      │
                      │ files     │           │ originals/<run>/receipts/│
                      │ jobs      │           │ backups/<run>/...        │
                      │ accounts  │           │ restored/<run>/...       │
                      │ transfers │           └──────────────────────────┘
                      │ ledger    │   loss: DELETE the original object
                      └───────────┘   restore: backups/ ─▶ restored/ + re-hash
```

## Stack

| Component | Role |
|---|---|
| FastAPI + Uvicorn | HTTP API, Pydantic validation, X-Admin-Token auth |
| YugabyteDB 2026.1.3.2-b1 | PostgreSQL-compatible catalogue, job queue, ledger |
| MinIO | Local S3-compatible object store (no cloud account) |
| `app/worker.py` | Crash-safe backup workers (lease + SKIP LOCKED, guarded completion) |
| Docker Compose | single-node default; `--profile cluster` adds yb2, yb3 and a 2nd worker |

## Endterm quickstart

```bash
cp .env.example .env      # set RUN_ID, ADMIN_TOKEN, S3_BUCKET, MinIO creds
docker compose up -d yb1
until docker compose exec yb1 postgres/bin/pg_isready -U yugabyte -h yb1; do sleep 2; done
docker compose up --build -d api backup-worker-1
curl http://localhost:8000/health
```

- Interactive API docs: <http://localhost:8000/docs>
- MinIO console: <http://localhost:9001>
- YugabyteDB UI: <http://localhost:15433>

One-command end-to-end demo (upload → verified backup → loss → restore →
transfer → receipt → idempotency):

```bash
docker compose run --rm -e API_URL=http://api:8000 api python scripts/demo_flow.py
```

## Final cluster setup

Set the multi-host connection string in `.env`:

```text
DATABASE_URL=postgresql://yugabyte:yugabyte@yb1:5433,yb2:5433,yb3:5433/yugabyte?target_session_attrs=any
```

```bash
docker compose --profile cluster up -d yb2 yb3
docker compose --profile cluster up -d --build api backup-worker-1 backup-worker-2
```

Check membership with `yb_servers()`. Raft leadership is per tablet; there
is no single global database leader.

## Configuration

| Variable | Meaning |
|---|---|
| `RUN_ID` | Isolates all rows and object keys of one deployment run |
| `ADMIN_TOKEN` | Value clients send as `X-Admin-Token` on mutating routes |
| `DATABASE_URL` | YSQL connection string (multi-host for the cluster) |
| `S3_BUCKET` | Object store bucket for originals/backups/restores |
| `S3_ENDPOINT_URL` / `S3_ENDPOINT_URL_INTERNAL` | MinIO endpoint from the host / from containers |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | MinIO credentials (standard AWS SDK names) |
| `LEASE_SECONDS` | Job lease; a crashed worker's job is re-claimed after it expires |
| `WORKER_DELAY_SECONDS` | Optional slow-motion delay used in the lease-recovery experiment |

## API

| Method & path | Purpose |
|---|---|
| `GET /health` | Check YugabyteDB, MinIO and RUN_ID |
| `POST /accounts` / `GET /accounts` | Wallet accounts (create is admin) |
| `POST /transfers` | Idempotent atomic transfer + receipt job (admin, `Idempotency-Key` 3–100 chars) |
| `GET /transfers/{id}` | Transfer with receipt metadata |
| `GET /ledger/{id}` | Its DEBIT and CREDIT entries |
| `POST /files` | Upload ≤5 MiB → original copy + catalogue row + sha256 + job |
| `GET /files` / `GET /files/{id}` | Catalogue with backup-job state |
| `GET /files/{id}/download/{original\|backup\|restored}` | Download a copy |
| `POST /files/{id}/restore` | Restore from the verified backup + checksum gate (admin) |
| `POST /files/{id}/loss` | Convenience endpoint: delete the original object (admin) |

A replayed idempotent transfer returns **200** with the original transfer; a
new transfer returns **201**.

## Job queue: why the worker is crash-safe

- Claims are atomic: `FOR UPDATE SKIP LOCKED` inside the claim statement, so
  two workers never take or block on the same job.
- Every claim sets `status='RUNNING'`, `worker_id`, `attempts+1` and
  `lease_until = now() + LEASE_SECONDS`.
- A worker that dies mid-job leaves the job `RUNNING`; once the lease
  expires, any worker re-claims it (`attempts` grows, `worker_id` changes).
- Completion is guarded: `UPDATE ... WHERE job_id=%s AND worker_id=%s AND
  status='RUNNING'` — a stale worker that lost its lease can never
  overwrite the verdict of the worker that re-claimed the job.
- Failures are retried: a job with `attempts < 3` goes back to `PENDING`,
  after that it is `FAILED` with `last_error`.
- Processing is idempotent: re-generating a receipt or re-copying an object
  writes byte-identical content, and the verdict depends only on the
  recomputed SHA-256.

Lease-recovery experiment (B5): set `WORKER_DELAY_SECONDS=10` and
`LEASE_SECONDS=15`, upload a file, watch the job go `RUNNING/worker-1`,
`docker compose stop backup-worker-1`, wait 15 s, and watch worker-2 claim
it and verify it.

## Integration tests

Six tests, run inside the API container:

```bash
docker compose exec api pytest -q tests/test_integration.py
```

Endterm defense, run only the file-recovery test:

```bash
docker compose exec api pytest -q tests/test_integration.py::test_upload_backup_loss_and_restore
```

The recovery test deletes only the original object; the backup is never
touched during the loss exercise.

## Load test

```bash
export API_URL=http://localhost:8000 SENDER_ID=... RECEIVER_ID=...
export REQUEST_COUNT=50 CONCURRENCY=5
docker compose exec -e API_URL -e ADMIN_TOKEN -e SENDER_ID -e RECEIVER_ID \
-e REQUEST_COUNT -e CONCURRENCY api python scripts/load_transfers.py
```

## Security notes

- Mutating routes require `X-Admin-Token`; read routes are open by design so
  the lab tutorial's plain `curl` examples work. Keep the stack on your own
  machine, or put auth in front of reads before sharing it.
- Uploaded filenames are reduced to a safe base name before they are used in
  S3 keys, the catalogue, and the `Content-Disposition` header.
- All Compose ports are published on `127.0.0.1` (loopback) only, so nothing
  is reachable from other machines. On Windows/WSL, run `curl` and the demo
  commands from inside the WSL shell.
- `DATABASE_URL` and `ADMIN_TOKEN` have no defaults: the app refuses to
  start without them, and Compose fails fast with a clear error.
- No rate limiting (lab scope); uploads are capped at 5 MiB.

## Repository layout

```
app/                 FastAPI service and worker (config, db, storage, schema)
docker-compose.yml   the local stack (single node; `--profile cluster` adds more)
Dockerfile           image for the api and the backup workers
requirements.txt     Python dependencies installed into that image
.env.example         required environment variables (copy to .env)
scripts/demo_flow.py             one-command end-to-end demo
scripts/simulate_loss.py          delete one original object (loss exercise)
scripts/load_transfers.py         concurrent transfer workload + latency stats
tests/test_integration.py         the six integration tests
evidence/            run manifest, raw test output, SQL results
report/slides/       summary and presentation
```
