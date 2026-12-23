"""Sign in to the local Auto Ontology as its admin and get an MCP access token.

NVIDIA's MCP server accepts only OAuth tokens that Auto Ontology issued after a
person signed in (docs/mcp.md), and offers no static token. A scripted eval
therefore walks the same flow an MCP client and a browser walk together, all
on localhost:

1. sign in with email and password (Better Auth session cookie),
2. register a public client (RFC 7591 dynamic client registration),
3. authorize with PKCE (S256) for the MCP resource; accept the consent screen,
4. exchange the code for an access token.

The admin credentials come from .env (written by scripts/init_env.sh).
Nothing here is printed or stored.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

REDIRECT_URI = "http://127.0.0.1:8787/callback"  # never listened on; the code is read from it
SCOPES = "openid profile email offline_access"


class McpAuthError(RuntimeError):
    pass


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.rstrip(b"=").decode()


RATE_LIMIT_WAITS_S = (5, 15, 30, 60)


def _send(http: httpx.Client, step: str, method: str, url: str, **kwargs: Any
          ) -> httpx.Response:
    """One request; waits and retries when Auto Ontology's rate limiter answers 429."""
    for wait in (*RATE_LIMIT_WAITS_S, None):
        response = http.request(method, url, **kwargs)
        if response.status_code != 429 or wait is None:
            break
        time.sleep(wait)
    if response.status_code >= 400:
        raise McpAuthError(f"{step} failed: HTTP {response.status_code} {response.text[:300]}")
    return response


def _code_from(location: str, state: str) -> str | None:
    if not location.startswith(REDIRECT_URI):
        return None
    query = parse_qs(urlparse(location).query)
    if query.get("state") != [state]:
        raise McpAuthError("authorization returned a different state")
    if "error" in query:
        raise McpAuthError(f"authorization refused: {query['error'][0]}")
    return query["code"][0]


def _redirect_target(response: httpx.Response) -> str | None:
    if response.is_redirect:
        return response.headers["location"]
    try:
        body = response.json()
    except ValueError:
        return None
    return (body.get("url") or body.get("redirect_uri")) if isinstance(body, dict) else None


class McpAuth:
    """One signed-in session and one registered client per run; a fresh token per call.

    Registering a client per question trips Auto Ontology's rate limiter, so
    sign-in and registration happen once, lazily. Each token() runs the
    authorization-code flow again, so no token outlives its question.
    """

    def __init__(self, app_url: str, mcp_public_url: str, email: str, password: str) -> None:
        self.resource = mcp_public_url.rstrip("/") + "/mcp"
        self._credentials = {"email": email, "password": password}
        self._http = httpx.Client(base_url=app_url, timeout=30, headers={"Origin": app_url})
        self._client_id: str | None = None

    def _sign_in(self) -> None:
        _send(self._http, "sign-in", "POST", "/api/auth/sign-in/email", json=self._credentials)

    def _register(self, name: str = "auto-ontology-example eval",
                  grant_types: tuple[str, ...] = ("authorization_code",)) -> str:
        client = _send(self._http, "client registration", "POST", "/api/auth/oauth2/register",
                       json={"client_name": name,
                             "redirect_uris": [REDIRECT_URI],
                             "grant_types": list(grant_types),
                             "response_types": ["code"],
                             "token_endpoint_auth_method": "none"}).json()
        return client["client_id"]

    def token(self) -> str:
        if self._client_id is None:
            self._sign_in()
            self._client_id = self._register()
        try:
            return self._grant(self._client_id)["access_token"]
        except McpAuthError:  # e.g. the session expired during a long run
            self._sign_in()
            return self._grant(self._client_id)["access_token"]

    def refresh_credential(self) -> tuple[str, str]:
        """Register a client allowed to refresh, and return (client_id, refresh_token).

        For the policy gate's credential broker (gate/), which holds the refresh
        token and exchanges it for access tokens itself. Auto Ontology rotates
        the refresh token on every use, so the broker stores each new one.
        """
        self._sign_in()
        client_id = self._register("auto-ontology-example gate broker",
                                   ("authorization_code", "refresh_token"))
        refresh_token = self._grant(client_id).get("refresh_token")
        if not refresh_token:
            raise McpAuthError("no refresh token came back; is offline_access allowed?")
        return client_id, refresh_token

    def _grant(self, client_id: str) -> dict[str, Any]:
        http = self._http
        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(16)
        query = {"response_type": "code", "client_id": client_id,
                 "redirect_uri": REDIRECT_URI, "scope": SCOPES, "state": state,
                 "code_challenge": challenge, "code_challenge_method": "S256",
                 "resource": self.resource}
        response = _send(http, "authorize", "GET", "/api/auth/oauth2/authorize", params=query,
                         headers={"Accept": "application/json"})
        target = _redirect_target(response) or ""
        code = _code_from(target, state)
        if code is None:  # the consent screen: accept it, as the admin would
            consent_query = urlparse(target).query or urlencode(query)
            response = _send(http, "consent", "POST", "/api/auth/oauth2/consent",
                             json={"accept": True, "oauth_query": consent_query})
            code = _code_from(_redirect_target(response) or "", state)
        if code is None:
            raise McpAuthError("no authorization code came back")
        token = _send(http, "token exchange", "POST", "/api/auth/oauth2/token", data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI,
            "client_id": client_id, "code_verifier": verifier, "resource": self.resource,
        }).json()
        return token
