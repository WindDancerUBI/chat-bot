import logging
from typing import Annotated
from fastapi import APIRouter, Depends
from app.lib.handler.response import Response
from app.schema.user_schema import (
    UserAuthSchema,
    UserProfileSchema,
    UserLoginSchema,
    UserRegisterSchema,
)
from app.service.jwt_auth_service import get_access_token
from app.service.user_service import UserService, get_user_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["用户模块"], prefix="/user")


@router.post(
    "/register",
    summary="用户注册",
    description="1. 传入 name、email、password 完成注册。\n2. 注册成功后返回 access_token。\n3. 后续请求在 Authorization 头中携带 Bearer <access_token>。",
    response_model=Response[UserAuthSchema],
)
async def user_register(
    body: UserRegisterSchema,
    user_service: UserService = Depends(get_user_service),
):
    data = await user_service.register(body)
    return Response.ok(data=data, msg="注册成功")


@router.post(
    "/login",
    summary="用户登录",
    description="1. 传入 email、password 进行身份校验。\n2. 登录成功后返回 access_token。\n3. 访问受保护接口时将 access_token 放入 Authorization: Bearer <token>。",
    response_model=Response[UserAuthSchema],
)
async def user_login(
    body: UserLoginSchema,
    user_service: UserService = Depends(get_user_service),
):
    data = await user_service.login(body)
    return Response.ok(data=data, msg="登录成功")


@router.get(
    "/me",
    summary="获取当前登录用户",
    description="在请求头中携带 Authorization: Bearer <access_token> 获取当前用户信息。",
    response_model=Response[UserProfileSchema],
)
async def user_me(
    token: Annotated[str, Depends(get_access_token)],
    user_service: UserService = Depends(get_user_service),
):
    data = await user_service.get_me(token)
    return Response.ok(data=data, msg="获取当前用户成功")
