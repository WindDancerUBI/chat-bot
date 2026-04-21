import logging
from typing import Any, Sequence
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import ValidationError as PydanticCoreValidationError
from starlette.exceptions import HTTPException

from app.lib.handler.exception import AppException
from app.lib.handler.response import Response

logger = logging.getLogger(__name__)


def _validation_response(errors: Sequence[Any]) -> JSONResponse:
    messages = []
    for err in errors:
        if isinstance(err, dict):
            messages.append(err.get("msg", "参数校验失败"))
        else:
            messages.append("参数校验失败")

    return JSONResponse(
        status_code=422,
        content=Response(
            success=False,
            code=422,
            msg="请求参数校验失败",
            data="，".join(messages),
        ).model_dump(),
    )


def register_exception_handler(app: FastAPI) -> None:
    """处理项目中所有的异常并进行统一处理，涵盖：自定义业务状态异常、HTTP异常、通用异常"""

    @app.exception_handler(AppException)
    async def app_exception_handler(req: Request, e: AppException) -> JSONResponse:
        """处理业务异常，将所有状态统一响应结构"""
        logger.error(f"AppException: {e.msg}")
        return JSONResponse(
            status_code=e.code,
            content=Response.fail(code=e.code, msg=e.msg).model_dump(),
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_exception_handler(
        req: Request, e: RequestValidationError
    ) -> JSONResponse:
        """处理 Pydantic/FastAPI 请求参数校验异常，返回统一响应结构。"""
        logger.error(f"RequestValidationError: {e.errors()}")
        return _validation_response(e.errors())

    @app.exception_handler(PydanticValidationError)
    async def pydantic_validation_exception_handler(
        req: Request, e: PydanticValidationError
    ) -> JSONResponse:
        """处理在依赖解析阶段抛出的 Pydantic ValidationError。"""
        logger.error(f"PydanticValidationError: {e.errors()}")
        return _validation_response(e.errors())

    @app.exception_handler(PydanticCoreValidationError)
    async def pydantic_core_validation_exception_handler(
        req: Request, e: PydanticCoreValidationError
    ) -> JSONResponse:
        """处理 pydantic-core 直接抛出的 ValidationError，避免误判为500。"""
        logger.error(f"PydanticCoreValidationError: {e.errors()}")
        return _validation_response(e.errors())

    @app.exception_handler(HTTPException)
    async def http_exception_handler(req: Request, e: HTTPException) -> JSONResponse:
        """处理FastAPI抛出的http异常，将所有状态统一响应结构"""
        logger.error(f"HTTPException: {e.detail}")
        return JSONResponse(
            status_code=e.status_code,
            content=Response.fail(code=e.status_code, msg=str(e.detail)).model_dump(),
        )

    @app.exception_handler(Exception)
    async def exception_handler(req: Request, e: Exception) -> JSONResponse:
        """处理抛出的未定义的任意异常，将状态码统一设置为500"""
        logger.error(f"Exception: {str(e)}")
        return JSONResponse(
            status_code=500,
            content=Response.fail(
                code=500, msg="服务器出现异常请稍后重试"
            ).model_dump(),
        )
