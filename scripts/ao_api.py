"""Small client for the local Auto Ontology REST API, used for certification.

    uv run python scripts/ao_api.py status
    uv run python scripts/ao_api.py dump OUT.json      # terms, columns, SQL attributes
    uv run python scripts/ao_api.py export OUT.yaml    # Ossie YAML snapshot

Signs in as the local admin from .env (browser-session cookie, localhost only).
Writes during certification go through `session()` from a Python prompt or a
one-off script, and every one is recorded in results/certification_log.md.
Never prints credentials.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).parents[1]


def session() -> httpx.Client:
    load_dotenv(ROOT / ".env")
    app_url = os.environ["APP_URL"]
    http = httpx.Client(base_url=app_url, timeout=120, headers={"Origin": app_url})
    response = http.post("/api/auth/sign-in/email", json={
        "email": os.environ["AUTO_ONTOLOGY_ADMIN_EMAIL"],
        "password": os.environ["AUTO_ONTOLOGY_ADMIN_PASSWORD"]})
    response.raise_for_status()
    return http


def get(http: httpx.Client, path: str, **params: Any) -> Any:
    response = http.get(path, params=params or None)
    response.raise_for_status()
    return response.json()


def _items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return payload
    for key in ("items", "terms", "data", "results"):
        if isinstance(payload, dict) and isinstance(payload.get(key), list):
            return payload[key]
    raise ValueError(f"unexpected list payload: {str(payload)[:200]}")


def dump(http: httpx.Client) -> list[dict[str, Any]]:
    terms = _items(get(http, "/api/terms"))  # no limit: every term
    out = []
    for term in terms:
        tid = term["id"]
        out.append({**get(http, f"/api/terms/{tid}"),
                    "column_attributes": get(http, f"/api/terms/{tid}/column-attributes"),
                    "sql_attributes": get(http, f"/api/terms/{tid}/sql-attributes")})
    return out


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    http = session()
    if command == "status":
        print(json.dumps(get(http, "/api/semantic-compilation/status"), indent=2))
    elif command == "dump":
        Path(sys.argv[2]).write_text(json.dumps(dump(http), indent=2, default=str) + "\n")
    elif command == "export":
        response = http.post("/api/model/export", json={"databases": [], "format": "ossie"})
        response.raise_for_status()
        Path(sys.argv[2]).write_text(response.text)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
