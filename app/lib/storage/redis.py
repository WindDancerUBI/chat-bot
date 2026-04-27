from functools import lru_cache
from typing import Optional
from redis.asyncio import Redis
from app.lib.config.settings import get_settings
import logging

logger = logging.getLogger(__name__)


class RedisClient:
    """Redis数据库类，用于完成数据库相关配置及操作"""

    def __init__(self):
        self._client: Optional[Redis] = None
        self._settings = get_settings()

    async def init(self):
        """redis数据库初始化"""
        if self._client is not None:
            logger.warning("Redis数据库已初始化")
            return

        try:
            self._client = Redis(
                host=self._settings.redis_host,
                port=self._settings.redis_port,
                password=self._settings.redis_password,
                db=self._settings.redis_db,
                decode_responses=True,  # 将返回值解码为字符串
            )

            await self._client.execute_command("PING")
            logger.info("Redis数据库初始化成功")
        except Exception as e:
            logger.error(f"Redis数据库初始化失败: {e}")
            raise

    async def shutdown(self):
        """redis数据库关闭"""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
            logger.info("Redis数据库已关闭")

        get_redis.cache_clear()

    @property
    def client(self) -> Redis:
        """获取redis数据库连接"""
        if self._client is None:
            raise RuntimeError("Redis数据库未初始化")
        return self._client

    @property
    def is_initialized(self) -> bool:
        return self._client is not None


@lru_cache
def get_redis() -> RedisClient:
    """获取Redis数据库实例"""
    return RedisClient()
