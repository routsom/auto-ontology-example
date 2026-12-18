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


def _check(response: httpx.Response, step: str) -> httpx.Response:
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


def access_token(app_url: str, mcp_public_url: str, email: str, password: str) -> str:
    resource = mcp_public_url.rstrip("/") + "/mcp"
    with httpx.Client(base_url=app_url, timeout=30, headers={"Origin": app_url}) as http:
        _check(http.post("/api/auth/sign-in/email",
                         json={"email": email, "password": password}), "sign-in")

        client = _check(http.post("/api/auth/oauth2/register", json={
            "client_name": "auto-ontology-example eval",
            "redirect_uris": [REDIRECT_URI],
            "grant_types": ["authorization_code"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }), "client registration").json()

        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(16)
        query = {"response_type": "code", "client_id": client["client_id"],
                 "redirect_uri": REDIRECT_URI, "scope": SCOPES, "state": state,
                 "code_challenge": challenge, "code_challenge_method": "S256",
                 "resource": resource}
        response = _check(http.get("/api/auth/oauth2/authorize", params=query,
                                   headers={"Accept": "application/json"}), "authorize")
        target = _redirect_target(response) or ""
        code = _code_from(target, state)
        if code is None:  # the consent screen: accept it, as the admin would
            consent_query = urlparse(target).query or urlencode(query)
            response = _check(http.post("/api/auth/oauth2/consent", json={
                "accept": True, "oauth_query": consent_query}), "consent")
            code = _code_from(_redirect_target(response) or "", state)
        if code is None:
            raise McpAuthError("no authorization code came back")

        token = _check(http.post("/api/auth/oauth2/token", data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI,
            "client_id": client["client_id"], "code_verifier": verifier,
            "resource": resource,
        }), "token exchange").json()
        return token["access_token"]
