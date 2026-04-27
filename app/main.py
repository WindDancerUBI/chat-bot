from contextlib import asynccontextmanager
import logging
import os
from typing import Any
from fastapi import FastAPI
import asyncio
from fastapi.openapi.utils import get_openapi
from fastapi.middleware.cors import CORSMiddleware
from app.lib.config.settings import get_settings
from app.lib.handler.exception_handler import register_exception_handler
from app.lib.logger.setup_logger import setup_logger
from app.lib.storage.postgres import get_postgres
from app.lib.storage.redis import get_redis
from app.router.router import openapi_tags, api_router
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

# 加载配置信息
settings = get_settings()

# 初始化日志系统
logger = logging.getLogger()


# fastapi生命周期管理器
@asynccontextmanager
async def lifespan(app: FastAPI):
    """创建FastAPI应用生命周期上下文管理器"""
    workflow_worker_task: asyncio.Task[None] | None = None

    # 重新初始化日志系统(uvicorn启动时dictConfig会影响根日志处理器，需要在此重新配置)
    setup_logger()

    logger.info("项目正在初始化")

    # 初始化Redis/Postgres客户端
    await get_postgres().init()
    await get_redis().init()

    if settings.workflow_worker_enabled and settings.workflow_worker_run_in_api:
        from app.worker.workflow_worker import workflow_worker_loop

        workflow_worker_task = asyncio.create_task(
            workflow_worker_loop(),
            name="workflow-worker",
        )
        logger.info("Workflow Worker 已启动")
    elif settings.workflow_worker_enabled:
        logger.info("Workflow Worker 已启用，等待独立进程启动")

    try:
        # lifespan分界点
        yield
    finally:
        try:
            # 5.等待agent服务关闭
            logger.info("项目服务正在关闭")
            if workflow_worker_task is not None:
                workflow_worker_task.cancel()
                try:
                    await workflow_worker_task
                except asyncio.CancelledError:
                    logger.info("Workflow Worker 已停止")
            logger.info("项目服务成功关闭")
        except asyncio.TimeoutError:
            logger.warning("Agent服务关闭超时, 强制关闭, 部分任务将被释放")
        except Exception as e:
            logger.error(f"Agent服务关闭期间出现错误: {str(e)}")

        # 关闭其他应用
        await get_postgres().shutdown()
        await get_redis().shutdown()

        logger.info("项目应用关闭成功")


# 创建项目实例
app = FastAPI(
    title="通用智能体项目",
    description="一个通用的AI Agent系统，可以完全私有部署，使用A2A+MCP连接Agent/Tool，同时支持在沙箱中运行各种内置工具和操作",
    lifespan=lifespan,
    version="1.0.0",
    openapi_tags=openapi_tags,
)

# 配置跨域中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 挂载静态文件目录
# frontend_dist_dir = os.path.join(os.path.dirname(__file__), "../static")
# app.mount("/static", StaticFiles(directory=frontend_dist_dir), name="static")

app.include_router(api_router)
register_exception_handler(app)


def _patch_upload_files_schema(openapi_schema: dict[str, Any]) -> None:
    upload_post = openapi_schema.get("paths", {}).get("/api/upload", {}).get("post", {})
    request_schema = (
        upload_post.get("requestBody", {})
        .get("content", {})
        .get("multipart/form-data", {})
        .get("schema", {})
    )
    schema_ref = request_schema.get("$ref")
    if not isinstance(schema_ref, str):
        return

    schema_name = schema_ref.rsplit("/", maxsplit=1)[-1]
    body_schema = (
        openapi_schema.get("components", {}).get("schemas", {}).get(schema_name)
    )
    if not isinstance(body_schema, dict):
        return

    files_schema = body_schema.get("properties", {}).get("files")
    if not isinstance(files_schema, dict):
        return

    items_schema = files_schema.get("items")
    if not isinstance(items_schema, dict):
        return

    # Swagger UI 对数组文件字段的 contentMediaType 支持不完整，这里兼容为 format=binary。
    if items_schema.get("contentMediaType") == "application/octet-stream":
        items_schema.pop("contentMediaType", None)
        items_schema["type"] = "string"
        items_schema["format"] = "binary"


def custom_openapi() -> dict[str, Any]:
    if app.openapi_schema is not None:
        return app.openapi_schema

    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        description=app.description,
        routes=app.routes,
        tags=app.openapi_tags,
    )
    _patch_upload_files_schema(openapi_schema)
    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi

# 挂载静态文件目录
frontend_dist_dir = os.path.join(os.path.dirname(__file__), "../static")
app.mount("/static", StaticFiles(directory=frontend_dist_dir), name="static")


# 处理根路径请求，返回 index.html
@app.get("/")
async def serve_frontend():
    return FileResponse(os.path.join(frontend_dist_dir, "index.html"))


# # 可选：处理其他路由回退到 index.html（适用于 SPA）
# @app.get("/{full_path:path}")
# async def serve_spa(full_path: str):
#     file_path = os.path.join(frontend_dist_dir, full_path)
#     if os.path.exists(file_path) and not os.path.isdir(file_path):
#         return FileResponse(file_path)
#     return FileResponse(os.path.join(frontend_dist_dir, "index.html"))


@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    # 先尝试返回静态文件
    file_path = os.path.join(frontend_dist_dir, full_path)
    if os.path.exists(file_path) and not os.path.isdir(file_path):
        return FileResponse(file_path)
    # 如果是目录，尝试返回该目录下的 index.html
    index_path = os.path.join(frontend_dist_dir, full_path, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    # 兜底返回首页
    return FileResponse(os.path.join(frontend_dist_dir, "index.html"))
