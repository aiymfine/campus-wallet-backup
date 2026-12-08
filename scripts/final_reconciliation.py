"""Reconciliation checks (final project, A3).

1. Global double-entry invariant: total DEBIT amount == total CREDIT amount
   and every transfer has exactly one DEBIT + one CREDIT of the same amount.
2. Closed-loop check: two fresh accounts (500.00 each) exchange seven
   transfers; stored balances must equal initial + credits - debits.

Run inside the api container.
"""
import os
import uuid

import httpx
import psycopg

API = os.getenv("API_URL", "http://localhost:8000")
TOKEN = os.environ["ADMIN_TOKEN"]
DB = os.environ["DATABASE_URL"]
HEADERS = {"X-Admin-Token": TOKEN}

failures = []


def create(name, balance):
    response = httpx.post(
        f"{API}/accounts",
        json={"owner_name": name, "initial_balance": balance},
        headers=HEADERS,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["account_id"]


def transfer(sender, receiver, amount):
    response = httpx.post(
        f"{API}/transfers",
        json={"from_account": sender, "to_account": receiver, "amount": amount},
        headers={**HEADERS, "Idempotency-Key": str(uuid.uuid4())},
        timeout=30,
    )
    assert response.status_code == 201, response.text


print("=== 1. global double-entry invariant (covers every transfer of the run) ===")
with psycopg.connect(DB) as conn, conn.cursor() as cur:
    cur.execute(
        "SELECT direction, count(*), sum(amount) FROM ledger_entries GROUP BY direction"
    )
    totals = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
    debit = totals.get("DEBIT", (0, 0))
    credit = totals.get("CREDIT", (0, 0))
    print(f"    DEBIT  {debit[0]:>4} entries  {debit[1]}")
    print(f"    CREDIT {credit[0]:>4} entries  {credit[1]}")
    if debit != credit:
        failures.append("global totals mismatch")

    cur.execute(
        "SELECT count(*) FROM ("
        " SELECT t.transfer_id FROM transfers t"
        "  LEFT JOIN ledger_entries l USING (transfer_id)"
        " GROUP BY t.transfer_id, t.amount"
        " HAVING count(*) FILTER (WHERE l.direction='DEBIT') <> 1"
        "     OR count(*) FILTER (WHERE l.direction='CREDIT') <> 1"
        "     OR max(l.amount) FILTER (WHERE l.direction='DEBIT') <> t.amount"
        "     OR max(l.amount) FILTER (WHERE l.direction='CREDIT') <> t.amount"
        ") malformed"
    )
    bad = cur.fetchone()[0]
    print(f"    malformed transfers: {bad}")
    if bad:
        failures.append("malformed transfers")

print("=== 2. closed-loop account check (initial 500.00 each) ===")
suffix = uuid.uuid4().hex[:8]
sender = create(f"recon-a-{suffix}", "500")
receiver = create(f"recon-b-{suffix}", "500")
amounts = ["1.37", "0.88", "2.15", "3.42", "0.99", "1.76", "0.43"]
total = round(sum(float(a) for a in amounts), 2)
for amount in amounts:
    transfer(sender, receiver, amount)

with psycopg.connect(DB) as conn, conn.cursor() as cur:
    cur.execute("SELECT balance FROM accounts WHERE account_id=%s", (sender,))
    sender_balance = float(cur.fetchone()[0])
    cur.execute("SELECT balance FROM accounts WHERE account_id=%s", (receiver,))
    receiver_balance = float(cur.fetchone()[0])

expected_sender = round(500.0 - total, 2)
expected_receiver = round(500.0 + total, 2)
print(f"    sender:    stored {sender_balance}  expected {expected_sender}")
print(f"    receiver:  stored {receiver_balance}  expected {expected_receiver}")
if abs(sender_balance - expected_sender) > 0.001:
    failures.append("closed-loop sender mismatch")
if abs(receiver_balance - expected_receiver) > 0.001:
    failures.append("closed-loop receiver mismatch")

if failures:
    print(f"RECONCILIATION: FAIL {failures}")
    raise SystemExit(1)
print("RECONCILIATION: PASS")
