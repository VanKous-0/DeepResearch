"""Application-scoped durable DeepResearch runtime."""

import logging
from typing import Optional

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from core.database import CHECKPOINT_DATABASE_URL
from service.research_session_repository import ResearchSessionRepository

logger = logging.getLogger(__name__)


class DeepResearchRuntime:
    """Owns the pool, official checkpointer, compiled graph and service."""

    def __init__(self, connection_string: str = CHECKPOINT_DATABASE_URL):
        self.connection_string = connection_string
        self.pool: Optional[AsyncConnectionPool] = None
        self.checkpointer: Optional[AsyncPostgresSaver] = None
        self.service = None

    async def start(self) -> None:
        if self.pool is not None:
            return
        self.pool = AsyncConnectionPool(
            conninfo=self.connection_string,
            min_size=1,
            max_size=10,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
            name="deep-research-checkpoints",
            timeout=10.0,
            reconnect_timeout=10.0,
        )
        try:
            await self.pool.open(wait=True)
            self.checkpointer = AsyncPostgresSaver(self.pool)
            await self.checkpointer.setup()

            # Import only after durable persistence is ready. There is intentionally
            # no RAM fallback: startup must fail if checkpoint storage is unavailable.
            from service.deep_research_v2.graph import DeepResearchGraph
            from service.deep_research_v2.service import DeepResearchV2Service

            repository = ResearchSessionRepository()
            graph = DeepResearchGraph(
                checkpointer=self.checkpointer,
                session_repository=repository,
            )
            self.service = DeepResearchV2Service(graph=graph)
            logger.info("Durable DeepResearch runtime initialized")
        except Exception:
            await self.stop()
            logger.exception("Durable DeepResearch runtime initialization failed")
            raise

    async def stop(self) -> None:
        self.service = None
        self.checkpointer = None
        if self.pool is not None:
            await self.pool.close()
            self.pool = None


_runtime: Optional[DeepResearchRuntime] = None


def set_deep_research_runtime(runtime: Optional[DeepResearchRuntime]) -> None:
    global _runtime
    _runtime = runtime


def get_deep_research_runtime() -> DeepResearchRuntime:
    if _runtime is None or _runtime.service is None:
        raise RuntimeError("DeepResearch durable runtime is not initialized")
    return _runtime

