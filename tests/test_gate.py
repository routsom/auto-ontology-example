"""The gate's credential step writes a private, valid broker config."""

import stat
import tomllib
from pathlib import Path

import pytest

from gate import credential


class FakeAuth:
    def __init__(self, *args: str) -> None:
        pass

    def refresh_credential(self) -> tuple[str, str]:
        return "client-123", "refresh-abc"


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(credential, "McpAuth", FakeAuth)
    monkeypatch.setattr(credential, "load_dotenv", lambda: None)
    for name, value in {"APP_URL": "http://localhost:3000/",
                        "AUTO_ONTOLOGY_MCP_PUBLIC_URL": "http://localhost:3003",
                        "AUTO_ONTOLOGY_ADMIN_EMAIL": "admin@example.com",
                        "AUTO_ONTOLOGY_ADMIN_PASSWORD": "x"}.items():
        monkeypatch.setenv(name, value)


def test_writes_owner_only_files_and_a_broker_config(tmp_path: Path, env: None) -> None:
    tmp_path.chmod(0o700)
    credential.main(tmp_path)

    for name in ("refresh_token", "broker.toml"):
        assert stat.S_IMODE((tmp_path / name).stat().st_mode) == 0o600
    assert (tmp_path / "refresh_token").read_text() == "refresh-abc"

    config = tomllib.loads((tmp_path / "broker.toml").read_text())
    assert config["server"]["bind"].startswith("127.0.0.1:")
    assert config["egress"]["allow"] == ["localhost"]
    upstream = config["upstream"][0]
    assert upstream["name"] == "auto-ontology"  # the name gate/portcullis.toml uses
    assert upstream["url"] == "http://localhost:3003/mcp"
    assert upstream["credential"] == {
        "kind": "oauth_refresh",
        "token_url": "http://localhost:3000/api/auth/oauth2/token",
        "client_id": "client-123",
        "refresh_secret": "auto_ontology_refresh",  # the name with_gate.sh stores
        "resource": "http://localhost:3003/mcp",
    }
    assert "refresh-abc" not in (tmp_path / "broker.toml").read_text()


def test_refuses_a_directory_others_can_read(tmp_path: Path, env: None) -> None:
    tmp_path.chmod(0o755)
    with pytest.raises(SystemExit, match="must be private"):
        credential.main(tmp_path)
    assert not (tmp_path / "refresh_token").exists()
