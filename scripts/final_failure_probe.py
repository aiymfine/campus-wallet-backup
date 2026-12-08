"""Bounded-timeout failure probe: one transfer attempt, honest result.

Used by the node-failure experiments (A5/B6): prints either the HTTP status
and body, or the timeout/connection error, with a timestamp.
"""
import datetime
import os
import uuid

import httpx

API = os.getenv("API_URL", "http://localhost:8000")
TOKEN = os.environ["ADMIN_TOKEN"]


def stamp():
    return datetime.datetime.utcnow().strftime("%H:%M:%S.%f")[:-3]


try:
    response = httpx.post(
        f"{API}/transfers",
        json={
            "from_account": os.environ["SENDER_ID"],
            "to_account": os.environ["RECEIVER_ID"],
            "amount": "1.00",
        },
        headers={"X-Admin-Token": TOKEN, "Idempotency-Key": str(uuid.uuid4())},
        timeout=15,
    )
    print(f"{stamp()}  probe status={response.status_code} body={response.text[:200]}")
except Exception as exc:  # noqa: BLE001 - the honest failure IS the evidence
    print(f"{stamp()}  probe FAILED: {type(exc).__name__}: {exc}")
