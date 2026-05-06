"""Bearer-token auth shared with the MCP server / claude.ai connector."""
from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, status


def make_auth_dependency(expected_token: str):
    async def require_bearer(authorization: str = Header(default="")) -> None:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token, expected_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid or missing bearer token",
            )

    return require_bearer
