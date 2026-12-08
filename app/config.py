import os
from dataclasses import dataclass


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"{name} is not set. Copy .env.example to .env (or export the "
            "variable) before running outside Docker Compose."
        )
    return value


@dataclass(frozen=True)
class Settings:
    # Required: no silent fallbacks for the database or the admin token.
    database_url: str = _required("DATABASE_URL")
    admin_token: str = _required("ADMIN_TOKEN")

    s3_bucket: str = os.getenv("S3_BUCKET", "campus-wallet-files")
    s3_endpoint_url: str = os.getenv("S3_ENDPOINT_URL") or "http://localhost:9000"
    run_id: str = os.getenv("RUN_ID", "CWFB-DEFAULT-RUN")
    worker_id: str = os.getenv("WORKER_ID", "worker-1")
    lease_seconds: int = int(os.getenv("LEASE_SECONDS", "15"))
    worker_delay_seconds: int = int(os.getenv("WORKER_DELAY_SECONDS", "0"))


settings = Settings()
