from datetime import datetime, timedelta, timezone
import hmac
from typing import Any, Callable, Optional

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import InvalidTokenError
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.database import get_db
from app.models.user import RolePermission, User

try:
    from passlib.context import CryptContext

    _pwd_context: Optional[CryptContext] = CryptContext(
        schemes=["bcrypt"], deprecated="auto"
    )
except Exception:
    _pwd_context = None

security_scheme = HTTPBearer(auto_error=False)

_BCRYPT_PREFIXES = ("$2a$", "$2b$", "$2y$")


def get_password_hash(password: str) -> str:
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, stored_password: str) -> bool:
    if not plain_password or not stored_password:
        return False

    # 1. Verify bcrypt hashes directly (compatible with bcrypt & passlib bcrypt hashes)
    if stored_password.startswith(_BCRYPT_PREFIXES):
        try:
            return bcrypt.checkpw(
                plain_password.encode("utf-8"),
                stored_password.encode("utf-8"),
            )
        except ValueError:
            return False

    # 2. Verify other passlib-formatted hashes if passlib is installed
    if _pwd_context is not None and stored_password.startswith("$"):
        try:
            if _pwd_context.identify(stored_password):
                return _pwd_context.verify(plain_password, stored_password)
        except Exception:
            return False

    # 3. Fallback plain-text comparison for seeded/legacy records
    return hmac.compare_digest(plain_password, stored_password)


def create_access_token(
    data: dict[str, Any],
    expires_delta: Optional[timedelta] = None,
) -> str:
    to_encode = data.copy()
    if "sub" in to_encode and to_encode["sub"] is not None:
        to_encode["sub"] = str(to_encode["sub"])

    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"iat": now, "exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.ALGORITHM],
    )


def get_role_permissions(db: Session, role_id: int) -> list[str]:
    rows = (
        db.query(RolePermission.permission_key)
        .filter(RolePermission.role_id == role_id)
        .order_by(RolePermission.permission_key.asc())
        .all()
    )
    return [row[0] for row in rows]


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: Session = Depends(get_db),
) -> User:
    auth_error_headers = {"WWW-Authenticate": "Bearer"}

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers=auth_error_headers,
        )

    try:
        payload = decode_access_token(credentials.credentials)
    except InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers=auth_error_headers,
        )

    sub = payload.get("sub")
    token_version = payload.get("token_version")
    if sub is None or token_version is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token payload.",
            headers=auth_error_headers,
        )

    try:
        user_id = int(sub)
        token_version_int = int(token_version)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token payload.",
            headers=auth_error_headers,
        )

    user = (
        db.query(User)
        .options(joinedload(User.role))
        .filter(User.user_id == user_id)
        .first()
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
            headers=auth_error_headers,
        )

    if user.status != "Active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive.",
            headers=auth_error_headers,
        )

    if user.token_version != token_version_int:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been invalidated. Please log in again.",
            headers=auth_error_headers,
        )

    return user


def require_permission(permission_key: str) -> Callable[..., User]:
    def dependency(
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        if current_user.role and (
            current_user.role.role_name == "Admin" or current_user.role.is_protected
        ):
            return current_user

        has_perm = (
            db.query(RolePermission.role_permission_id)
            .filter(
                RolePermission.role_id == current_user.role_id,
                RolePermission.permission_key == permission_key,
            )
            .first()
        )
        if not has_perm:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return current_user

    return dependency
