import asyncio
import io
from datetime import UTC, datetime, timedelta
from functools import partial
import alibabacloud_oss_v2 as oss
from alibabacloud_oss_v2 import presigner, types as oss_types
from .base import ObjectStorage


class OSSStorage(ObjectStorage):
    """阿里云 OSS 存储实现（alibabacloud-oss-v2，同步 Client 包装为异步）"""

    def __init__(
        self,
        access_key_id: str,
        access_key_secret: str,
        endpoint: str,
        bucket: str,
    ) -> None:
        credentials_provider = oss.credentials.StaticCredentialsProvider(
            access_key_id, access_key_secret
        )
        # endpoint 格式：oss-cn-shanghai.aliyuncs.com
        # v2 SDK 需要 region，从 endpoint 中提取（cn-shanghai）
        region = self._extract_region(endpoint)
        cfg = oss.Config(
            region=region,
            endpoint=f"https://{endpoint}",
            credentials_provider=credentials_provider,
        )
        self._client = oss.Client(cfg)
        self._bucket = bucket
        self._endpoint = endpoint

    @staticmethod
    def _extract_region(endpoint: str) -> str:
        """从 endpoint 提取 region，如 oss-cn-shanghai.aliyuncs.com → cn-shanghai"""
        # 去除 https:// 前缀
        host = endpoint.removeprefix("https://").removeprefix("http://")
        # oss-{region}.aliyuncs.com → cn-shanghai
        if host.startswith("oss-") and ".aliyuncs.com" in host:
            return host[len("oss-"):host.index(".aliyuncs.com")]
        # 无法解析时直接返回原值，由 SDK 处理
        return endpoint

    async def upload(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> str:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            partial(
                self._client.put_object,
                oss.PutObjectRequest(
                    bucket=self._bucket,
                    key=key,
                    body=io.BytesIO(data),
                    content_type=content_type,
                ),
            ),
        )
        return f"https://{self._bucket}.{self._endpoint}/{key}"

    async def download(self, key: str) -> bytes:
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            partial(
                self._client.get_object,
                oss.GetObjectRequest(bucket=self._bucket, key=key),
            ),
        )
        body = result.body
        if body is None:
            raise RuntimeError(f"failed to download object from OSS: {key}")
        if isinstance(body, oss_types.AsyncStreamBody):
            return await body.read()
        return body.read()

    async def delete(self, key: str) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            partial(
                self._client.delete_object,
                oss.DeleteObjectRequest(bucket=self._bucket, key=key),
            ),
        )

    async def generate_presigned_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        loop = asyncio.get_event_loop()
        expiration = datetime.now(UTC) + timedelta(seconds=expires_in)
        result = await loop.run_in_executor(
            None,
            partial(
                presigner.presign_inner,
                self._client._client,
                oss.GetObjectRequest(bucket=self._bucket, key=key),
                expiration=expiration,
            ),
        )
        if result.url is None:
            raise RuntimeError(
                f"failed to generate presigned url for OSS object: {key}"
            )
        return result.url

