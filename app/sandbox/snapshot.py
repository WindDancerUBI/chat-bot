from __future__ import annotations

from datetime import UTC, datetime, timedelta
import uuid

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.lib.config.settings import get_settings
from app.lib.storage.object import get_storage_client
from app.lib.storage.object.base import ObjectStorage
from app.lib.storage.postgres import get_db_session
from app.model.sandbox_session_model import SandboxSessionModel
from app.sandbox.e2b_client import SandboxClient, SandboxFileEntry

_DEFAULT_SANDBOX_ROOT = "/home/user"


class SandboxSessionManager:
    """管理会话级 E2B 沙箱的创建、恢复与快照持久化。"""

    def __init__(self, db: AsyncSession, storage: ObjectStorage) -> None:
        self._db = db
        self._storage = storage

    async def get_or_create_sandbox(self, session_id: uuid.UUID) -> SandboxClient:
        session = await self._get_session_record(session_id)
        if session and session.sandbox_id:
            try:
                sandbox = await SandboxClient.connect(session.sandbox_id)
                await self._touch_session(session, sandbox_id=sandbox.sandbox_id)
                return sandbox
            except Exception:
                pass

        sandbox = await SandboxClient.create()
        if session and session.snapshot_key:
            archive = await self._storage.download(session.snapshot_key)
            await sandbox.restore_from_archive(archive)

        await self._upsert_session(session_id, sandbox_id=sandbox.sandbox_id)
        return sandbox

    async def save_snapshot(
        self,
        session_id: uuid.UUID,
        sandbox: SandboxClient,
        message_id: uuid.UUID,
    ) -> str:
        archive_bytes = await sandbox.create_snapshot_archive()
        key = f"sandbox-snapshots/{session_id}/{message_id}/snapshot.tar.gz"
        url = await self._storage.upload(
            key=key,
            data=archive_bytes,
            content_type="application/gzip",
        )
        await self._upsert_session(
            session_id,
            sandbox_id=None,
            snapshot_url=url,
            snapshot_key=key,
        )
        return url

    async def register_preview_sandbox(
        self,
        session_id: uuid.UUID,
        sandbox_id: str,
        url: str,
    ) -> None:
        settings = get_settings()
        expires_at = datetime.now(UTC) + timedelta(
            seconds=settings.e2b_preview_max_keepalive
        )
        await self._upsert_session(
            session_id,
            preview_sandbox_id=sandbox_id,
            preview_url=url,
            preview_expires_at=expires_at,
        )

    async def keepalive_preview_sandbox(self, session_id: uuid.UUID) -> None:
        session = await self._require_session_record(session_id)
        if not session.preview_sandbox_id:
            return

        settings = get_settings()
        sandbox = await SandboxClient.connect(
            session.preview_sandbox_id,
            timeout=settings.e2b_preview_max_keepalive,
        )
        await sandbox.refresh_timeout(settings.e2b_preview_max_keepalive)
        await self._touch_session(
            session,
            preview_expires_at=datetime.now(UTC)
            + timedelta(seconds=settings.e2b_preview_max_keepalive),
        )

    async def refresh_preview_url(
        self,
        session_id: uuid.UUID,
        *,
        port: int = 3000,
    ) -> str | None:
        session = await self._get_session_record(session_id)
        if session is None:
            return None
        if not session.preview_sandbox_id:
            return session.preview_url

        settings = get_settings()
        try:
            sandbox = await SandboxClient.connect(
                session.preview_sandbox_id,
                timeout=settings.e2b_preview_max_keepalive,
            )
            await sandbox.refresh_timeout(settings.e2b_preview_max_keepalive)
            preview_url = sandbox.get_preview_url(port=port)
        except Exception:
            return session.preview_url

        await self._touch_session(
            session,
            preview_url=preview_url,
            preview_expires_at=datetime.now(UTC)
            + timedelta(seconds=settings.e2b_preview_max_keepalive),
        )
        return preview_url

    async def list_sandbox_files(
        self,
        sandbox: SandboxClient,
        base_path: str = _DEFAULT_SANDBOX_ROOT,
    ) -> list[SandboxFileEntry]:
        return await self._walk_files(sandbox, base_path)

    async def _walk_files(
        self,
        sandbox: SandboxClient,
        directory: str,
    ) -> list[SandboxFileEntry]:
        files: list[SandboxFileEntry] = []
        for entry in await sandbox.list_files(directory):
            if entry.type == "dir":
                files.extend(await self._walk_files(sandbox, entry.path))
                continue
            files.append(entry)
        return files

    async def _get_session_record(
        self,
        session_id: uuid.UUID,
    ) -> SandboxSessionModel | None:
        return await self._db.scalar(
            select(SandboxSessionModel).where(
                SandboxSessionModel.session_id == session_id
            )
        )

    async def _require_session_record(
        self, session_id: uuid.UUID
    ) -> SandboxSessionModel:
        session = await self._get_session_record(session_id)
        if session is None:
            raise ValueError(f"sandbox session not found: {session_id}")
        return session

    async def _upsert_session(
        self,
        session_id: uuid.UUID,
        sandbox_id: str | None | object = ...,
        snapshot_url: str | None | object = ...,
        snapshot_key: str | None | object = ...,
        preview_sandbox_id: str | None | object = ...,
        preview_url: str | None | object = ...,
        preview_expires_at: datetime | None | object = ...,
    ) -> SandboxSessionModel:
        session = await self._get_session_record(session_id)
        if session is None:
            session = SandboxSessionModel(session_id=session_id)
            self._db.add(session)

        self._apply_patch(
            session,
            sandbox_id=sandbox_id,
            snapshot_url=snapshot_url,
            snapshot_key=snapshot_key,
            preview_sandbox_id=preview_sandbox_id,
            preview_url=preview_url,
            preview_expires_at=preview_expires_at,
            last_active_at=datetime.now(UTC),
        )

        await self._db.commit()
        await self._db.refresh(session)
        return session

    async def _touch_session(
        self,
        session: SandboxSessionModel,
        sandbox_id: str | None | object = ...,
        preview_url: str | None | object = ...,
        preview_expires_at: datetime | None | object = ...,
    ) -> None:
        self._apply_patch(
            session,
            sandbox_id=sandbox_id,
            preview_url=preview_url,
            preview_expires_at=preview_expires_at,
            last_active_at=datetime.now(UTC),
        )
        await self._db.commit()
        await self._db.refresh(session)

    @staticmethod
    def _apply_patch(session: SandboxSessionModel, **values: object) -> None:
        for field_name, value in values.items():
            if value is ...:
                continue
            setattr(session, field_name, value)


def get_sandbox_session_manager(
    db: AsyncSession = Depends(get_db_session),
) -> SandboxSessionManager:
    return SandboxSessionManager(db=db, storage=get_storage_client())
