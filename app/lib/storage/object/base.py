from abc import ABC, abstractmethod


class ObjectStorage(ABC):
    """对象存储抽象接口，支持腾讯 COS / 阿里 OSS 无缝切换"""

    @abstractmethod
    async def upload(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> str:
        """
        上传文件，返回可访问的公共 URL。

        :param key: 对象存储路径，如 "uploads/user-id/filename.pdf"
        :param data: 文件字节内容
        :param content_type: MIME 类型
        :return: 完整公共访问 URL
        """

    @abstractmethod
    async def download(self, key: str) -> bytes:
        """根据 key 下载文件，返回字节流"""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """删除对象"""

    @abstractmethod
    async def generate_presigned_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """
        生成预签名下载 URL（用于私有桶的临时访问）。

        :param key: 对象存储路径
        :param expires_in: 有效期（秒），默认 1 小时
        :return: 预签名 URL
        """
