"""Create dedicated wallet accounts for the final-project load tests.

Prints plain KEY=VALUE lines so the shell orchestrator can pick the ids up.
"""
import os
import uuid

import httpx

API = os.getenv("API_URL", "http://localhost:8000")
TOKEN = os.environ["ADMIN_TOKEN"]


def create(name, balance):
    response = httpx.post(
        f"{API}/accounts",
        json={"owner_name": name, "initial_balance": balance},
        headers={"X-Admin-Token": TOKEN},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["account_id"]


suffix = uuid.uuid4().hex[:8]
sender = create(f"load-sender-{suffix}", "999999")
receiver = create(f"load-receiver-{suffix}", "0")
print(f"SENDER_ID={sender}")
print(f"RECEIVER_ID={receiver}")
print(f"SENDER_INITIAL=999999.00")
print(f"RECEIVER_INITIAL=0.00")
