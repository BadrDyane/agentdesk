"""Authentication boundary for operator-facing API routes."""

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings


operator_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="OperatorBearer",
    description="Shared bearer token for AgentDesk operator APIs.",
)


def require_operator(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(operator_bearer)],
) -> None:
    """Require the configured shared operator bearer token."""
    configured_token = settings.operator_bearer_token
    if not configured_token or configured_token == "replace-me":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Operator authentication is not configured",
        )

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing operator credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not secrets.compare_digest(
        credentials.credentials.encode("utf-8"),
        configured_token.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing operator credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
