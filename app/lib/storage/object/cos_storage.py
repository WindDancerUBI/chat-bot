import asyncio
from functools import partial
from .base import ObjectStorage


class COSStorage(ObjectStorage):
    """腾讯云 COS 存储实现（同步 SDK 包装为异步）"""

    def __init__(
        self,
        secret_id: str,
        secret_key: str,
        region: str,
        bucket: str,
        scheme: str = "https",
    ) -> None:
        from qcloud_cos import CosConfig, CosS3Client

        config = CosConfig(
            Region=region,
            SecretId=secret_id,
            SecretKey=secret_key,
            Scheme=scheme
        )
        self._client = CosS3Client(config)
        self._bucket = bucket
        self._region = region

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
                Bucket=self._bucket,
                Body=data,
                Key=key,
                ContentType=content_type,
            ),
        )
        return f"https://{self._bucket}.cos.{self._region}.myqcloud.com/{key}"

    async def download(self, key: str) -> bytes:
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None,
            partial(self._client.get_object, Bucket=self._bucket, Key=key),
        )
        return response["Body"].get_raw_stream().read()

    async def delete(self, key: str) -> None:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None,
            partial(self._client.delete_object, Bucket=self._bucket, Key=key),
        )

    async def generate_presigned_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        loop = asyncio.get_event_loop()
        url: str = await loop.run_in_executor(
            None,
            partial(
                self._client.get_presigned_url,
                Method="GET",
                Bucket=self._bucket,
                Key=key,
                Expired=expires_in,
            ),
        )
        return url
