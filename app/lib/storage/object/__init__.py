from functools import lru_cache

from app.lib.config.settings import get_settings
from .base import ObjectStorage


@lru_cache(maxsize=1)
def get_storage_client() -> ObjectStorage:
    """根据 STORAGE_BACKEND 配置返回对应存储客户端（单例）"""
    settings = get_settings()
    storage_type = settings.storage_type.lower()

    if storage_type == "cos":
        from .cos_storage import COSStorage

        return COSStorage(
            secret_id=settings.cos_secret_id,
            secret_key=settings.cos_secret_key,
            region=settings.cos_region,
            bucket=settings.cos_bucket,
            scheme=settings.cos_scheme,
        )
    elif storage_type == "oss":
        from .oss_storage import OSSStorage

        return OSSStorage(
            access_key_id=settings.oss_access_key_id,
            access_key_secret=settings.oss_access_key_secret,
            endpoint=settings.oss_endpoint,
            bucket=settings.oss_bucket,
        )
    else:
        raise ValueError(
            f"不支持的存储后端: {storage_type}，请将 STORAGE_TYPE 设为 cos 或 oss"
        )


__all__ = ["get_storage_client", "ObjectStorage"]
