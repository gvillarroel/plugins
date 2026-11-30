"""Serve a single operator's Google catalog through an OAuth-protected MCP endpoint."""

import argparse
import asyncio
from functools import partial
import os
from urllib.parse import urlsplit

import jwt
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import ConfigDict

from main import create_server
from upstream import connect


SCOPE = "catalog.read"


class HostedAuthSettings(AuthSettings):
    """OAuth issuer identifiers distinguish an empty path from '/'."""

    model_config = ConfigDict(url_preserve_empty_path=True)


class OperatorVerifier:
    """Standalone copy of the curator's issuer, resource and operator JWT verification contract."""

    def __init__(self, issuer, resource, subject, keys):
        self.issuer = issuer
        self.resource = resource
        self.subject = subject
        self.keys = keys

    async def verify_token(self, token):
        try:
            key = await asyncio.to_thread(self.keys.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token, key.key, algorithms=["RS256"], audience=self.resource, issuer=self.issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except (jwt.PyJWTError, OSError, ValueError):
            return None
        client = claims.get("client_id") or claims.get("azp")
        scope = claims.get("scope", "")
        if claims["sub"] != self.subject or not isinstance(client, str) or not client or not isinstance(scope, str):
            return None
        return AccessToken(token=token, subject=self.subject, client_id=client, scopes=scope.split(),
                           expires_at=int(claims["exp"]), resource=self.resource)


def oauth_settings(env):
    required = ("KC_OAUTH_ISSUER", "KC_OAUTH_JWKS_URL", "KC_OAUTH_RESOURCE", "KC_OAUTH_SUBJECT")
    missing = [name for name in required if not env.get(name, "").strip()]
    if missing:
        raise ValueError("Hosted Reader requires " + ", ".join(missing))
    issuer, jwks, resource, subject = (env[name].strip() for name in required)
    for url in (issuer, jwks, resource):
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or
                parsed.password is not None or parsed.query or parsed.fragment):
            raise ValueError("OAuth addresses must be absolute HTTPS URLs without credentials, query or fragment.")
    endpoint = urlsplit(resource)
    if endpoint.path != "/mcp":
        raise ValueError("KC_OAUTH_RESOURCE must end in /mcp.")
    return {
        "stateless_http": True, "json_response": True,
        "auth": HostedAuthSettings(issuer_url=issuer, resource_server_url=resource, required_scopes=[SCOPE],
                                   validate_token_resource=True),
        "token_verifier": OperatorVerifier(issuer, resource, subject, jwt.PyJWKClient(jwks, timeout=5)),
        "transport_security": TransportSecuritySettings(allowed_hosts=[endpoint.netloc],
                                                      allowed_origins=["https://" + endpoint.netloc]),
    }


def create_hosted_server(env=None, *, host="127.0.0.1", port=8000):
    settings = oauth_settings(os.environ if env is None else env)
    return create_server(connector=partial(connect, mode="gcloud"), host=host, port=port, **settings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="Bind address behind the operator's TLS proxy.")
    parser.add_argument("--port", default=8000, type=int, help="Internal HTTP port (default 8000).")
    args = parser.parse_args()
    try:
        server = create_hosted_server(host=args.host, port=args.port)
    except ValueError as exc:
        parser.error(str(exc))
    server.run("streamable-http")


if __name__ == "__main__":
    main()
