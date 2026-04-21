from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, TypedDict, cast
import jwt
from pwdlib import PasswordHash
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.lib.config.settings import get_settings
from app.lib.handler.exception import BadRequestError
from app.model import UserModel
from app.lib.storage.postgres import get_db_session
from app.schema.user_schema import UserProfileSchema

http_bearer_schema = HTTPBearer(auto_error=False)
password_hash = PasswordHash.recommended()


class JwtTokenPayload(TypedDict):
    id: str
    email: str
    name: str


class JwtDecodedPayload(TypedDict, total=False):
    id: str
    email: str
    email_verified: bool
    name: str
    image: str | None


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return password_hash.verify(plain_password, hashed_password)
    except Exception:
        return False


def create_jwt_token(
    payload: JwtTokenPayload, expires_minutes: int | None = None
) -> str:
    settings = get_settings()
    expire_delta = timedelta(minutes=expires_minutes or settings.token_expire_minutes)
    now = datetime.now(UTC)

    jwt_payload: dict[str, Any] = {
        **payload,
        "iat": now,
        "exp": now + expire_delta,
    }
    return jwt.encode(
        jwt_payload,
        settings.token_secret_key,
        algorithm=settings.token_algorithm,
    )


def decode_jwt_token(token: str) -> JwtDecodedPayload:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.token_secret_key,
            algorithms=[settings.token_algorithm],
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效或过期的访问令牌",
        )

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的访问令牌",
        )
    return cast(JwtDecodedPayload, payload)


def get_access_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(http_bearer_schema),
) -> str:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少访问令牌",
        )

    if credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的 Authorization 头",
        )
    return credentials.credentials


async def get_auth_user(
    token: Annotated[str, Depends(get_access_token)],
    db_session: AsyncSession = Depends(get_db_session),
) -> UserProfileSchema:
    decoded_payload = decode_jwt_token(token)

    user_id = decoded_payload.get("id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的访问令牌",
        )

    user = await db_session.scalar(select(UserModel).where(UserModel.id == user_id))
    if user is None:
        raise BadRequestError("用户不存在或已被删除")

    return UserProfileSchema(
        id=user.id,
        name=user.name,
        email=user.email,
        email_verified=user.email_verified,
        image=user.image,
    )
