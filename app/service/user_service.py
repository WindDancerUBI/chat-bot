import uuid
from fastapi import Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.lib.handler.exception import BadRequestError
from app.model import UserModel
from app.lib.storage.postgres import get_db_session
from app.service.jwt_auth_service import (
    JwtTokenPayload,
    create_jwt_token,
    decode_jwt_token,
    hash_password,
    verify_password,
)
from app.schema.user_schema import (
    UserAuthSchema,
    UserLoginSchema,
    UserProfileSchema,
    UserRegisterSchema,
)


class UserService:
    """用户注册与登录服务。"""

    def __init__(self, db_session: AsyncSession):
        self._db_session = db_session

    def _build_access_token(self, user: UserModel) -> str:
        payload: JwtTokenPayload = {
            "id": str(user.id),
            "email": user.email,
            "name": user.name,
        }
        return create_jwt_token(payload)

    def _build_auth_schema(self, user: UserModel) -> UserAuthSchema:
        return UserAuthSchema(
            access_token=self._build_access_token(user),
            user=UserProfileSchema(
                id=user.id,
                name=user.name,
                email=user.email,
                email_verified=user.email_verified,
                image=user.image,
            ),
        )

    async def register(self, payload: UserRegisterSchema) -> UserAuthSchema:
        existing_user = await self._db_session.scalar(
            select(UserModel).where(
                or_(
                    UserModel.email == payload.email,
                    UserModel.name == payload.name,
                )
            )
        )
        if existing_user is not None:
            if existing_user.email == payload.email:
                raise BadRequestError("邮箱已注册，请直接登录")
            raise BadRequestError("用户名已存在，请更换后重试")

        user = UserModel(
            name=payload.name,
            email=payload.email,
            password=hash_password(payload.password),
            email_verified=False,
            image=None,
        )
        self._db_session.add(user)
        await self._db_session.commit()
        await self._db_session.refresh(user)
        return self._build_auth_schema(user)

    async def login(self, payload: UserLoginSchema) -> UserAuthSchema:
        user = await self._db_session.scalar(
            select(UserModel).where(UserModel.email == payload.email)
        )
        if user is None:
            raise BadRequestError("邮箱或密码错误")

        if not verify_password(payload.password, user.password):
            raise BadRequestError("邮箱或密码错误")

        return self._build_auth_schema(user)

    async def get_me(self, token: str) -> UserProfileSchema:
        payload = decode_jwt_token(token)
        user_id = payload.get("id")
        if not user_id:
            raise BadRequestError("令牌缺少用户标识")

        try:
            parsed_user_id = uuid.UUID(str(user_id))
        except ValueError, TypeError:
            raise BadRequestError("令牌中的用户标识无效")

        user = await self._db_session.scalar(
            select(UserModel).where(UserModel.id == parsed_user_id)
        )
        if user is None:
            raise BadRequestError("用户不存在或已被删除")

        return UserProfileSchema(
            id=user.id,
            name=user.name,
            email=user.email,
            email_verified=user.email_verified,
            image=user.image,
        )


def get_user_service(db_session: AsyncSession = Depends(get_db_session)) -> UserService:
    return UserService(db_session)
