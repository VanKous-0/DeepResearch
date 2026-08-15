"""DeepResearch V2 - durable LangGraph StateGraph orchestration."""

import asyncio
import logging
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, Literal, Optional

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from .agents import (
    ChiefArchitect,
    CodeWizard,
    CriticMaster,
    DataAnalyst,
    DeepScout,
    LeadWriter,
)
from .cancellation import clear_cancel_flag, is_research_cancelled
from .state import ResearchPhase, ResearchState, create_initial_state

try:
    from config.llm_config import get_config
except ImportError:
    from app.config.llm_config import get_config

logger = logging.getLogger("DeepResearchGraph")
ReviewRoute = Literal["complete", "revise", "re_research"]


class ResearchThreadNotFound(ValueError):
    """Raised when a requested thread has no official LangGraph checkpoint."""


class DeepResearchGraph:
    """Six-Agent graph whose execution state is owned by its checkpointer."""

    def __init__(
        self,
        llm_api_key: str = None,
        llm_base_url: str = None,
        search_api_key: str = None,
        model: str = None,
        max_iterations: int = None,
        checkpointer: Any = None,
        session_repository: Any = None,
    ):
        if checkpointer is None:
            raise RuntimeError(
                "A durable LangGraph checkpointer is required; RAM fallback is disabled"
            )

        config = get_config()
        self.llm_api_key = llm_api_key or config.api_key
        self.llm_base_url = llm_base_url or config.base_url
        self.search_api_key = search_api_key or config.search_api_key
        self.model = model or config.default_model
        self.max_iterations = max_iterations or config.research.max_iterations
        self.session_repository = session_repository

        self.architect = ChiefArchitect(
            self.llm_api_key, self.llm_base_url, config.agents.architect.model
        )
        self.scout = DeepScout(
            self.llm_api_key,
            self.llm_base_url,
            self.search_api_key,
            config.agents.scout.model,
        )
        self.data_analyst = DataAnalyst(
            self.llm_api_key, self.llm_base_url, config.agents.data_analyst.model
        )
        self.wizard = CodeWizard(
            self.llm_api_key, self.llm_base_url, config.agents.wizard.model
        )
        self.writer = LeadWriter(
            self.llm_api_key, self.llm_base_url, config.agents.writer.model
        )
        self.critic = CriticMaster(
            self.llm_api_key, self.llm_base_url, config.agents.critic.model
        )

        self.checkpointer = checkpointer
        self.graph = self._build_langgraph()

    def _build_langgraph(self, interrupt_after=None):
        workflow = StateGraph(ResearchState)
        workflow.add_node("plan", self._plan_node)
        workflow.add_node("research", self._research_node)
        workflow.add_node("data_analyze", self._data_analyze_node)
        workflow.add_node("code_analyze", self._code_analyze_node)
        workflow.add_node("write", self._write_node)
        workflow.add_node("review", self._review_node)
        workflow.add_node("revise_report", self._revise_node)
        workflow.add_node("re_research", self._re_research_node)
        workflow.add_node("rewrite", self._rewrite_node)

        workflow.add_edge(START, "plan")
        self._add_guarded_edge(workflow, "plan", "research")
        self._add_guarded_edge(workflow, "research", "data_analyze")
        self._add_guarded_edge(workflow, "data_analyze", "code_analyze")
        self._add_guarded_edge(workflow, "code_analyze", "write")
        self._add_guarded_edge(workflow, "write", "review")
        self._add_guarded_edge(workflow, "revise_report", "review")
        self._add_guarded_edge(workflow, "re_research", "rewrite")
        self._add_guarded_edge(workflow, "rewrite", "review")
        workflow.add_conditional_edges(
            "review",
            self.route_after_review,
            {
                "complete": END,
                "revise": "revise_report",
                "re_research": "re_research",
            },
        )
        return workflow.compile(
            checkpointer=self.checkpointer, interrupt_after=interrupt_after
        )

    @staticmethod
    def _add_guarded_edge(workflow: StateGraph, source: str, target: str) -> None:
        workflow.add_conditional_edges(
            source,
            lambda state, target_node=target: (
                "complete" if state.get("cancelled") else target_node
            ),
            {target: target, "complete": END},
        )

    @staticmethod
    def route_after_review(state: ResearchState) -> ReviewRoute:
        if state.get("cancelled"):
            return "complete"
        if state.get("iteration", 0) >= state.get("max_iterations", 1):
            return "complete"
        if state.get("phase") == ResearchPhase.RE_RESEARCHING.value:
            return "re_research"
        if state.get("phase") == ResearchPhase.REVISING.value:
            return "revise"
        return "complete"

    @staticmethod
    def _emit(event: Dict[str, Any]) -> None:
        get_stream_writer()(event)

    
    @staticmethod
    def _compact_checkpoint_artifacts(state: Dict[str, Any]) -> None:
        """Keep binary chart payloads on live custom streams, not checkpoints."""
        for chart in state.get("charts", []):
            if chart.pop("image_base64", None):
                chart["image_omitted_from_checkpoint"] = True
        for execution in state.get("code_executions", []):
            if execution.get("charts"):
                execution["charts"] = []
                execution["chart_payload_omitted"] = True

    async def _execute_node(
        self,
        state: ResearchState,
        *,
        phase: ResearchPhase,
        phase_name: str,
        content: str,
        agent: Any,
    ) -> Dict[str, Any]:
        state = dict(state)
        session_id = state.get("session_id", "")
        if session_id and is_research_cancelled(session_id):
            state["cancelled"] = True
            self._emit({"type": "research_cancelled", "message": "研究已取消"})
            return state

        state["phase"] = phase.value
        self._emit({"type": "phase", "phase": phase_name, "content": content})
        result = dict(await agent.process(state))
        self._compact_checkpoint_artifacts(result)
        if session_id and is_research_cancelled(session_id):
            result["cancelled"] = True
            self._emit({"type": "research_cancelled", "message": "研究已取消"})
        else:
            result["cancelled"] = False
        return result

    async def _plan_node(self, state: ResearchState) -> Dict[str, Any]:
        return await self._execute_node(
            state,
            phase=ResearchPhase.PLANNING,
            phase_name="planning",
            content="开始规划研究...",
            agent=self.architect,
        )

    async def _research_node(self, state: ResearchState) -> Dict[str, Any]:
        return await self._execute_node(
            state,
            phase=ResearchPhase.RESEARCHING,
            phase_name="researching",
            content="开始深度搜索...",
            agent=self.scout,
        )

    async def _data_analyze_node(self, state: ResearchState) -> Dict[str, Any]:
        return await self._execute_node(
            state,
            phase=ResearchPhase.ANALYZING,
            phase_name="analyzing",
            content="开始结构化数据分析...",
            agent=self.data_analyst,
        )

    async def _code_analyze_node(self, state: ResearchState) -> Dict[str, Any]:
        return await self._execute_node(
            state,
            phase=ResearchPhase.ANALYZING,
            phase_name="analyzing",
            content="开始代码与图表分析...",
            agent=self.wizard,
        )

    async def _write_node(self, state: ResearchState) -> Dict[str, Any]:
        return await self._execute_node(
            state,
            phase=ResearchPhase.WRITING,
            phase_name="writing",
            content="开始撰写报告...",
            agent=self.writer,
        )

    async def _review_node(self, state: ResearchState) -> Dict[str, Any]:
        result = await self._execute_node(
            state,
            phase=ResearchPhase.REVIEWING,
            phase_name="reviewing",
            content=f"审核中（第 {state.get('iteration', 0) + 1} 轮）...",
            agent=self.critic,
        )
        if (
            not result.get("cancelled")
            and result.get("phase") != ResearchPhase.COMPLETED.value
            and result.get("iteration", 0) >= result.get("max_iterations", 1)
        ):
            result["phase"] = ResearchPhase.COMPLETED.value
            self._emit(
                {
                    "type": "warning",
                    "content": "已达最大迭代次数，工作流已安全结束",
                }
            )
        return result

    async def _revise_node(self, state: ResearchState) -> Dict[str, Any]:
        return await self._execute_node(
            state,
            phase=ResearchPhase.REVISING,
            phase_name="revising",
            content="根据反馈修订报告...",
            agent=self.writer,
        )

    async def _re_research_node(self, state: ResearchState) -> Dict[str, Any]:
        return await self._execute_node(
            state,
            phase=ResearchPhase.RE_RESEARCHING,
            phase_name="re_researching",
            content="根据审核反馈补充搜索...",
            agent=self.scout,
        )

    async def _rewrite_node(self, state: ResearchState) -> Dict[str, Any]:
        return await self._execute_node(
            state,
            phase=ResearchPhase.WRITING,
            phase_name="rewriting",
            content="基于新信息重新撰写...",
            agent=self.writer,
        )

    @staticmethod
    def _config(session_id: str) -> Dict[str, Any]:
        return {"configurable": {"thread_id": session_id}}

    @staticmethod
    def _research_complete_event(
        state: Dict[str, Any], session_id: str
    ) -> Dict[str, Any]:
        event = {
            "type": "research_complete",
            "session_id": session_id,
            "report": state.get("final_report", ""),
            "final_report": state.get("final_report", ""),
            "quality_score": state.get("quality_score", 0.0),
            "outline": state.get("outline", []),
            "facts": state.get("facts", []),
            "data_points": state.get("data_points", []),
            "charts": state.get("charts", []),
            "references": state.get("references", []),
            "insights": state.get("insights", []),
            "knowledge_graph": state.get("knowledge_graph", {}),
            "facts_count": len(state.get("facts", [])),
            "charts_count": len(state.get("charts", [])),
            "iterations": state.get("iteration", 0),
            "timestamp": datetime.now().isoformat(),
        }
        if "figure_manifest" in state:
            event["figure_manifest"] = state.get("figure_manifest", [])
        return event

    async def _set_business_status(
        self, session_id: str, status: str, error: Optional[str] = None
    ) -> None:
        if self.session_repository:
            await self.session_repository.aupdate_status(
                session_id, status, error_message=error
            )

    async def run(
        self,
        query: str,
        session_id: str,
        resume: bool = False,
        user_id: str = None,
        search_web: bool = True,
        search_local: bool = False,
        kb_name: Optional[str] = None,
        knowledge_base_id: Optional[str] = None,
        max_iterations: Optional[int] = None,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        config = self._config(session_id)

        if resume:
            snapshot = await self.graph.aget_state(config)
            if not snapshot.values:
                raise ResearchThreadNotFound(
                    f"No durable LangGraph checkpoint for thread {session_id}"
                )
            state = dict(snapshot.values)
            yield {
                "type": "research_resumed",
                "phase": state.get("phase", ""),
                "session_id": session_id,
                "timestamp": datetime.now().isoformat(),
            }
            if state.get("cancelled"):
                clear_cancel_flag(session_id)
                yield {"type": "research_cancelled", "message": "研究已取消"}
                return
            if state.get("phase") == ResearchPhase.COMPLETED.value:
                yield self._research_complete_event(state, session_id)
                return
            graph_input = None
            await self._set_business_status(session_id, "running")
        else:
            clear_cancel_flag(session_id)
            state = create_initial_state(
                query,
                session_id,
                search_web=search_web,
                search_local=search_local,
                kb_name=kb_name,
                knowledge_base_id=knowledge_base_id,
                user_id=user_id,
            )
            state["max_iterations"] = max_iterations or self.max_iterations
            graph_input = state
            if self.session_repository:
                await self.session_repository.acreate_session(
                    session_id, query, user_id=user_id
                )
            yield {
                "type": "research_start",
                "query": query,
                "session_id": session_id,
                "search_web": search_web,
                "search_local": search_local,
                "timestamp": datetime.now().isoformat(),
            }

        cancelled = False
        cancellation_acknowledged = False
        try:
            async for mode, chunk in self.graph.astream(
                graph_input,
                config=config,
                stream_mode=["custom", "updates"],
            ):
                if mode == "custom":
                    cancelled = (
                        cancelled or chunk.get("type") == "research_cancelled"
                    )
                    yield chunk
                elif mode == "updates":
                    latest = await self.graph.aget_state(config)
                    if (
                        latest.values.get("cancelled")
                        and not cancellation_acknowledged
                    ):
                        clear_cancel_flag(session_id)
                        cancellation_acknowledged = True
                    yield {
                        "type": "checkpoint_saved",
                        "phase": latest.values.get("phase", ""),
                        "session_id": session_id,
                    }

            final_state = dict((await self.graph.aget_state(config)).values)
            if cancelled or final_state.get("cancelled"):
                if (
                    final_state.get("cancelled")
                    and not cancellation_acknowledged
                ):
                    clear_cancel_flag(session_id)
                await self._set_business_status(session_id, "paused")
                return

            if final_state.get("phase") != ResearchPhase.COMPLETED.value:
                await self.graph.aupdate_state(
                    config, {"phase": ResearchPhase.COMPLETED.value}
                )
                final_state = dict((await self.graph.aget_state(config)).values)
            await self._set_business_status(session_id, "completed")
            yield self._research_complete_event(final_state, session_id)
        except (GeneratorExit, asyncio.CancelledError):
            await self._set_business_status(session_id, "paused")
            raise
        except Exception as exc:
            await self._set_business_status(session_id, "failed", str(exc))
            logger.exception("Durable LangGraph execution failed")
            yield {"type": "error", "content": str(exc)}

    async def get_latest_state(self, session_id: str) -> Optional[Dict[str, Any]]:
        snapshot = await self.graph.aget_state(self._config(session_id))
        return dict(snapshot.values) if snapshot.values else None

    async def get_state_history(
        self, session_id: str, limit: int = 20
    ) -> list[Dict[str, Any]]:
        history = []
        async for snapshot in self.graph.aget_state_history(
            self._config(session_id), limit=limit
        ):
            history.append(
                {
                    "config": snapshot.config,
                    "created_at": snapshot.created_at,
                    "metadata": snapshot.metadata,
                    "next": list(snapshot.next),
                    "values": dict(snapshot.values),
                }
            )
        return history

    async def delete_thread(self, session_id: str) -> None:
        await self.checkpointer.adelete_thread(session_id)
        if self.session_repository:
            await self.session_repository.adelete_session(session_id)
        clear_cancel_flag(session_id)

    async def run_sync(self, query: str, session_id: str) -> ResearchState:
        async for _ in self.run(query, session_id):
            pass
        state = await self.get_latest_state(session_id)
        return ResearchState(**(state or {}))
