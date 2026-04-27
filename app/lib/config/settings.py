from functools import lru_cache
import os
from typing import Literal, Optional
from pydantic_settings import BaseSettings
from pydantic_settings.main import SettingsConfigDict


class Settings(BaseSettings):
    # 项目基础配置
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    env: Literal["dev", "prod"] = "dev"

    # postgres数据库相关配置
    sqlalchemy_database_uri: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/postgres"
    )
    alembic_database_uri: str = (
        "postgresql+psycopg2://postgres:postgres@localhost:5432/automation"
    )

    # redis缓存相关配置
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: Optional[str] = None

    # 用户认证相关配置
    token_algorithm: str = "HS256"
    token_secret_key: str = "dev-secret-key-change-in-production"
    token_expire_minutes: int = 30

    # 对象存储配置
    storage_type: Literal["cos", "oss"] = "cos"

    # 腾讯 COS
    cos_secret_id: str = ""
    cos_secret_key: str = ""
    cos_region: str = "ap-shanghai"
    cos_bucket: str = ""
    cos_scheme: Literal["http", "https"] = "https"

    # 阿里 OSS
    oss_access_key_id: str = ""
    oss_access_key_secret: str = ""
    oss_endpoint: str = "oss-cn-shanghai.aliyuncs.com"
    oss_bucket: str = ""

    # E2B 沙箱配置
    e2b_api_key: str = ""
    e2b_sandbox_timeout: int = 3600
    e2b_preview_max_keepalive: int = 7200

    # Workflow Worker
    workflow_worker_enabled: bool = True
    # 是否在 API 进程内嵌运行 worker。建议开发/生产都使用独立 worker 进程。
    workflow_worker_run_in_api: bool = True
    workflow_worker_recovery_scan_on_start: bool = True
    workflow_worker_concurrency: int = 3
    # 0 表示空闲时不做兜底扫描，适合 Neon 这类按资源计费/可休眠的数据库。
    workflow_worker_idle_scan_interval: float = 0.0

    model_config = SettingsConfigDict(
        env_file=os.getenv("ENV_FILE", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache()
def get_settings():
    """获取当前项目的配置信息，并对内容进行缓存，避免重复读取"""
    return Settings()
