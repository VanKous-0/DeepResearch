"""DeepResearch V2 service facade with SSE-compatible output."""

import json
import logging
import uuid
from typing import Any, AsyncGenerator, Dict, Optional

from .graph import DeepResearchGraph
from .presentation import research_state_to_dto

try:
    from config.llm_config import get_config
except ImportError:
    from app.config.llm_config import get_config

logger = logging.getLogger("DeepResearchV2Service")


class DeepResearchV2Service:
    def __init__(
        self,
        llm_api_key: Optional[str] = None,
        llm_base_url: Optional[str] = None,
        search_api_key: Optional[str] = None,
        model: Optional[str] = None,
        max_iterations: Optional[int] = None,
        *,
        graph: Optional[DeepResearchGraph] = None,
        checkpointer: Any = None,
        session_repository: Any = None,
    ):
        config = get_config()
        self.max_iterations = max_iterations or config.research.max_iterations
        self.graph = graph or DeepResearchGraph(
            llm_api_key=llm_api_key or config.api_key,
            llm_base_url=llm_base_url or config.base_url,
            search_api_key=search_api_key or config.search_api_key,
            model=model or config.default_model,
            max_iterations=self.max_iterations,
            checkpointer=checkpointer,
            session_repository=session_repository,
        )
        self.session_repository = self.graph.session_repository

    async def research(
        self,
        query: str,
        session_id: Optional[str] = None,
        kb_name: Optional[str] = None,
        knowledge_base_id: Optional[str] = None,
        resume: bool = False,
        user_id: Optional[str] = None,
        search_web: bool = True,
        search_local: bool = False,
        max_iterations: Optional[int] = None,
    ) -> AsyncGenerator[str, None]:
        session_id = session_id or str(uuid.uuid4())
        try:
            async for event in self.graph.run(
                query,
                session_id,
                resume=resume,
                user_id=user_id,
                search_web=search_web,
                search_local=search_local,
                kb_name=kb_name,
                knowledge_base_id=knowledge_base_id,
                max_iterations=max_iterations,
            ):
                yield self._format_sse(event)
        except Exception as exc:
            logger.exception("DeepResearch request failed")
            yield self._format_sse({"type": "error", "content": str(exc)})
        yield "data: [DONE]\n\n"

    @staticmethod
    def _format_sse(event: Dict[str, Any]) -> str:
        return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    async def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        metadata = (
            await self.session_repository.aget_session(session_id)
            if self.session_repository
            else None
        )
        state = await self.graph.get_latest_state(session_id)
        if state is None:
            return None
        return research_state_to_dto(state, metadata)

    async def list_sessions(
        self,
        user_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
    ):
        if not self.session_repository:
            return []
        return await self.session_repository.alist_sessions(
            user_id=user_id, status=status, limit=limit
        )

    async def delete_session(self, session_id: str) -> None:
        await self.graph.delete_thread(session_id)

    async def research_sync(
        self, query: str, session_id: Optional[str] = None
    ) -> Dict[str, Any]:
        session_id = session_id or str(uuid.uuid4())
        state = await self.graph.run_sync(query, session_id)
        return research_state_to_dto(dict(state))


def create_service(**kwargs) -> DeepResearchV2Service:
    """Construct a service only when a durable checkpointer is explicitly supplied."""

    return DeepResearchV2Service(**kwargs)

