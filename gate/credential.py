"""Get the gate's broker an Auto Ontology refresh token, and write its config.

Usage: python -m gate.credential RUN_DIR

Signs in as the local admin (the same flow as eval/mcp_auth.py), registers a
client allowed to refresh, and writes into RUN_DIR (which must be private):

- refresh_token: for `portcullis secret put`, then deleted by with_gate.sh,
- broker.toml: the broker's config, naming that client and the store.

Prints no secret.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

from eval.mcp_auth import McpAuth

BROKER_TOML = """\
# Written by gate/credential.py for one run of scripts/with_gate.sh.
[server]
bind = "127.0.0.1:8090"
key_env = "PORTCULLIS_BROKER_KEY"

[store]
path = "{store}"
passphrase_env = "PORTCULLIS_STORE_PASSPHRASE"

# The only hosts a credential may be sent to.
[egress]
allow = [{hosts}]

[[upstream]]
name = "auto-ontology"
url = "{mcp_url}"
[upstream.credential]
kind = "oauth_refresh"
token_url = "{token_url}"
client_id = "{client_id}"
refresh_secret = "auto_ontology_refresh"
resource = "{mcp_url}"
"""


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def main(run_dir: Path) -> None:
    if run_dir.stat().st_mode & 0o077:
        raise SystemExit(f"{run_dir} must be private (mode 0700)")
    load_dotenv()
    app_url = os.environ["APP_URL"].rstrip("/")
    mcp_url = os.environ["AUTO_ONTOLOGY_MCP_PUBLIC_URL"].rstrip("/") + "/mcp"
    auth = McpAuth(app_url, os.environ["AUTO_ONTOLOGY_MCP_PUBLIC_URL"],
                   os.environ["AUTO_ONTOLOGY_ADMIN_EMAIL"],
                   os.environ["AUTO_ONTOLOGY_ADMIN_PASSWORD"])
    client_id, refresh_token = auth.refresh_credential()
    hosts = sorted({urlparse(u).hostname or "" for u in (app_url, mcp_url)})
    _write_private(run_dir / "refresh_token", refresh_token)
    _write_private(run_dir / "broker.toml", BROKER_TOML.format(
        store=run_dir / "secrets.pcs", hosts=", ".join(f'"{h}"' for h in hosts),
        mcp_url=mcp_url, token_url=f"{app_url}/api/auth/oauth2/token", client_id=client_id))
    print("gate: broker credential obtained")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
