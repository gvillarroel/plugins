"""OAuth resource-server settings for a single-operator catalog deployment."""

import asyncio
from urllib.parse import urlsplit

import jwt
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import ConfigDict

SCOPE = "catalog.workspace"


class HostedAuthSettings(AuthSettings):
    """Advertise an issuer identifier exactly as it appears in the access token."""

    model_config = ConfigDict(url_preserve_empty_path=True)


class OperatorVerifier:
    def __init__(self, issuer, resource, subject, keys):
        self.issuer = issuer
        self.resource = resource
        self.subject = subject
        self.keys = keys

    async def verify_token(self, token):
        try:
            key = await asyncio.to_thread(self.keys.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=self.resource,
                issuer=self.issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except (jwt.PyJWTError, OSError, ValueError):
            return None
        client_id = claims.get("client_id") or claims.get("azp")
        if claims["sub"] != self.subject or not isinstance(client_id, str) or not client_id:
            return None
        scope = claims.get("scope", "")
        if not isinstance(scope, str):
            return None
        return AccessToken(
            token=token,
            subject=self.subject,
            client_id=client_id,
            scopes=scope.split(),
            expires_at=int(claims["exp"]),
            resource=self.resource,
        )


def cloud_settings(env):
    required = ("KC_HOME", "KC_OAUTH_ISSUER", "KC_OAUTH_JWKS_URL", "KC_OAUTH_RESOURCE", "KC_OAUTH_SUBJECT")
    missing = [key for key in required if not env.get(key, "").strip()]
    if missing:
        raise ValueError("Cloud mode requires " + ", ".join(missing))
    issuer, keys_url, resource, subject = (env[key] for key in required[1:])
    for value in (issuer, keys_url, resource):
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "OAuth addresses must be absolute HTTPS URLs without credentials, query or fragment"
            )
    endpoint = urlsplit(resource)
    if endpoint.path != "/mcp":
        raise ValueError("KC_OAUTH_RESOURCE must end in /mcp")
    return {
        "stateless_http": True,
        "json_response": True,
        "auth": HostedAuthSettings(
            issuer_url=issuer,
            resource_server_url=resource,
            required_scopes=[SCOPE],
            validate_token_resource=True,
        ),
        "token_verifier": OperatorVerifier(issuer, resource, subject, jwt.PyJWKClient(keys_url, timeout=5)),
        "transport_security": TransportSecuritySettings(
            allowed_hosts=[endpoint.netloc],
            allowed_origins=[f"https://{endpoint.netloc}"],
        ),
    }
