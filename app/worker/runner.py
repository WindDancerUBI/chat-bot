from __future__ import annotations

import asyncio
import logging

from app.lib.logger.setup_logger import setup_logger
from app.lib.storage.postgres import get_postgres
from app.lib.storage.redis import get_redis
from app.worker.workflow_worker import workflow_worker_loop

logger = logging.getLogger(__name__)


async def _run_worker() -> None:
    setup_logger()
    logger.info("Workflow Worker 独立进程启动中")

    await get_postgres().init()
    await get_redis().init()

    try:
        await workflow_worker_loop()
    finally:
        await get_postgres().shutdown()
        await get_redis().shutdown()


def main() -> None:
    asyncio.run(_run_worker())


if __name__ == "__main__":
    main()
