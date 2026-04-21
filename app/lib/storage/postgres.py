from functools import lru_cache
import logging
from typing import Optional
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.lib.config.settings import get_settings

logger = logging.getLogger(__name__)


class Postgres:
    """Postgres数据库类，用于完成数据库相关配置及操作"""

    def __init__(self):
        self._engine: Optional[AsyncEngine] = None
        self._session_factory: Optional[async_sessionmaker] = None
        self._settings = get_settings()

    async def init(self):
        """初始化postgres数据库"""
        if self._engine is not None:
            logger.warning("Postgres引擎已初始化，无需重复操作")
            return

        try:
            logger.info("开始初始化postgres连接")

            self._engine = create_async_engine(
                self._settings.sqlalchemy_database_uri,
                echo=(
                    True if self._settings.env == "dev" else False
                ),  # 是否打印sql语句，调试用
                pool_pre_ping=True,  # 使用连接池时检查连接是否有限
            )

            self._session_factory = async_sessionmaker(
                bind=self._engine,  # 核心：绑定异步引擎
                # class_=AsyncSession,  # 指定异步Session类
                autoflush=False,  # 关闭自动刷新
                autocommit=False,  # 关闭自动提交
                expire_on_commit=False,  # 提交后不失效对象
            )

            async with self._engine.begin() as async_connection:
                await async_connection.execute(text("select 1"))
                logger.info("初始化postgres连接成功")
        except Exception as e:
            logger.error(f"初始化postgres连接失败：{str(e)}")
            raise

    async def shutdown(self):
        """关闭postgres数据库连接"""
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None
            logger.info("关闭postgres连接成功")

        # 清除postgres缓存
        get_postgres.cache_clear()

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        """获取数据库session，只读属性"""
        if self._session_factory is None:
            raise RuntimeError("请先初始化数据库连接")
        return self._session_factory

    @property
    def engine(self) -> AsyncEngine:
        """获取数据库引擎，只读属性。"""
        if self._engine is None:
            raise RuntimeError("请先初始化数据库连接")
        return self._engine


@lru_cache
def get_postgres() -> Postgres:
    """获取Postgres数据库实例"""
    return Postgres()


async def get_db_session():
    db_session = get_postgres().session_factory
    # 使用async with语句，会自动关闭session
    async with db_session() as session:
        try:
            yield session
        except Exception as e:
            logger.error(f"数据库操作失败：{str(e)}")
            await session.rollback()
            raise
