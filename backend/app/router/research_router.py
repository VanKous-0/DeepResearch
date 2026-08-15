from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from core.database import get_db
from models.user import User
from router.auth_router import get_current_user, get_current_user_required
from starlette.status import HTTP_200_OK, HTTP_400_BAD_REQUEST, HTTP_500_INTERNAL_SERVER_ERROR
import logging

from service.sse_utils import format_sse_event

# V2 导入
from service.deep_research_v2.runtime import get_deep_research_runtime
from service.deep_research_v2.presentation import research_state_to_dto
from service.local_rag.access import (
    KnowledgeBaseAccessDenied,
    KnowledgeBaseAccessService,
)
from service.deep_research_v2.cancellation import request_cancel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ResearchRouter")

# 创建路由实例
router = APIRouter(prefix="/research", tags=["research"])

# 请求模型
class ResearchRequest(BaseModel):
    """深度研究请求模型"""
    query: str
    session_id: Optional[str] = None  # 会话 ID（用于检查点保存）
    max_iterations: Optional[int] = 3
    knowledge_base_id: Optional[str] = None  # stable KB identity
    kb_name: Optional[str] = None  # 本地知识库名称
    search_web: Optional[bool] = None  # 是否搜索网络 (兼容旧版)
    search_local: Optional[bool] = None  # 是否搜索本地知识库 (兼容旧版)
    search_modes: Optional[list] = None  # 搜索模式: ['web', 'local'] (新版)

    class Config:
        json_schema_extra = {
            "example": {
                "query": "中国安责险的市场现状和未来发展趋势是什么？请提供具体数据支持。",
                "session_id": None,
                "max_iterations": 3,
                "kb_name": None,
                "search_modes": ["web", "local"],
            }
        }

    def get_search_web(self) -> bool:
        """获取是否搜索网络"""
        if self.search_modes is not None:
            return 'web' in self.search_modes
        return self.search_web if self.search_web is not None else True

    def get_search_local(self) -> bool:
        """获取是否搜索本地知识库"""
        if self.search_modes is not None:
            return 'local' in self.search_modes
        return self.search_local if self.search_local is not None else False

def get_research_service_v2():
    """Return the application-scoped durable V2 service."""
    return get_deep_research_runtime().service

@router.post("/stream", status_code=HTTP_200_OK)
async def stream_research(
    request: ResearchRequest,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Run DeepResearch exclusively through the durable V2 LangGraph service."""

    authorized_kb = None
    if request.get_search_local():
        try:
            authorized_kb = KnowledgeBaseAccessService.authorize(
                db,
                user_id=getattr(current_user, "id", None),
                knowledge_base_id=request.knowledge_base_id,
                kb_name=request.kb_name,
            )
        except KnowledgeBaseAccessDenied as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    search_web = request.get_search_web()
    search_local = request.get_search_local()
    logger.info(
        "Using DeepResearch V2 for query: %s... "
        "(session_id=%s, search_web=%s, search_local=%s)",
        request.query[:50],
        request.session_id,
        search_web,
        search_local,
    )
    service_v2 = get_research_service_v2()

    async def generate_sse():
        try:
            async for event in service_v2.research(
                query=request.query,
                session_id=request.session_id,
                kb_name=authorized_kb.display_name if authorized_kb else None,
                knowledge_base_id=(
                    authorized_kb.knowledge_base_id if authorized_kb else None
                ),
                user_id=(
                    authorized_kb.user_id
                    if authorized_kb
                    else (str(current_user.id) if current_user else None)
                ),
                search_web=search_web,
                search_local=search_local,
                max_iterations=request.max_iterations,
            ):
                yield event
        except Exception as exc:
            logger.error("V2 Research error: %s", exc)
            yield format_sse_event({"type": "error", "content": str(exc)})

    return StreamingResponse(generate_sse(), media_type="text/event-stream")

@router.get("/stream", status_code=HTTP_200_OK)
async def stream_research_get(
    query: str = Query(
        ..., description="研究问题", example="中国安责险的市场现状和未来发展趋势是什么？"
    ),
    max_iterations: int = Query(3, description="最大迭代次数", ge=1, le=5),
    knowledge_base_id: Optional[str] = Query(None, description="稳定知识库ID"),
    kb_name: Optional[str] = Query(None, description="本地知识库名称"),
    search_web: bool = Query(True, description="是否搜索网络"),
    search_local: bool = Query(False, description="是否搜索本地知识库"),
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """GET compatibility endpoint backed exclusively by DeepResearch V2."""

    authorized_kb = None
    if search_local:
        try:
            authorized_kb = KnowledgeBaseAccessService.authorize(
                db,
                user_id=getattr(current_user, "id", None),
                knowledge_base_id=knowledge_base_id,
                kb_name=kb_name,
            )
        except KnowledgeBaseAccessDenied as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    logger.info("Using DeepResearch V2 (GET) for query: %s...", query[:50])
    service_v2 = get_research_service_v2()

    async def generate_sse():
        try:
            async for event in service_v2.research(
                query=query,
                kb_name=authorized_kb.display_name if authorized_kb else None,
                knowledge_base_id=(
                    authorized_kb.knowledge_base_id if authorized_kb else None
                ),
                user_id=(
                    authorized_kb.user_id
                    if authorized_kb
                    else (str(current_user.id) if current_user else None)
                ),
                search_web=search_web,
                search_local=search_local,
                max_iterations=max_iterations,
            ):
                yield event
        except Exception as exc:
            logger.error("V2 Research error: %s", exc)
            yield format_sse_event({"type": "error", "content": str(exc)})

    return StreamingResponse(generate_sse(), media_type="text/event-stream")


@router.get("/test-wizard", status_code=HTTP_200_OK)
async def test_wizard_endpoint():
    """
    测试 CodeWizard 数据分析功能（绕过搜索阶段）

    使用模拟数据直接测试图表生成功能。
    """
    from service.deep_research_v2.agents.wizard import CodeWizard
    from service.deep_research_v2.state import ResearchState, ResearchPhase, create_initial_state
    from config.llm_config import get_config

    # 使用配置创建 CodeWizard 实例
    llm_config = get_config()
    wizard = CodeWizard(
        llm_api_key=llm_config.api_key,
        llm_base_url=llm_config.base_url,
        model=llm_config.agents.wizard.model
    )

    # 使用 create_initial_state 创建完整的状态
    mock_state = create_initial_state("中国GDP增长率分析", "test-session")

    # 设置分析阶段
    mock_state["phase"] = ResearchPhase.ANALYZING.value

    # 添加测试大纲
    mock_state["outline"] = [
        {"id": "sec_1", "title": "GDP增长趋势", "requires_chart": True, "section_type": "quantitative", "description": "分析中国近年GDP增长趋势"}
    ]

    # 添加测试数据点
    mock_state["data_points"] = [
        {"name": "2020年GDP增长率", "value": 2.3, "unit": "%"},
        {"name": "2021年GDP增长率", "value": 8.1, "unit": "%"},
        {"name": "2022年GDP增长率", "value": 3.0, "unit": "%"},
        {"name": "2023年GDP增长率", "value": 5.2, "unit": "%"},
        {"name": "2024年GDP增长率", "value": 5.0, "unit": "%"}
    ]

    # 添加测试事实
    mock_state["facts"] = [
        {
            "id": "fact_1",
            "content": "2020年中国GDP增长率为2.3%，是新冠疫情影响下的低谷",
            "source_url": "http://example.com",
            "source_name": "国家统计局",
            "related_sections": ["sec_1"]
        },
        {
            "id": "fact_2",
            "content": "2021年中国GDP强劲反弹，增长率达到8.1%",
            "source_url": "http://example.com",
            "source_name": "国家统计局",
            "related_sections": ["sec_1"]
        }
    ]

    try:
        # 执行数据分析
        result_state = await wizard.process(mock_state)

        charts = result_state.get("charts", [])
        return {
            "success": True,
            "charts_count": len(charts),
            "charts": [
                {
                    "title": c.get("title", ""),
                    "type": c.get("type", ""),
                    "has_image": bool(c.get("image_base64")),
                    "image_length": len(c.get("image_base64", "")) if c.get("image_base64") else 0
                }
                for c in charts
            ],
            "errors": result_state.get("errors", [])
        }
    except Exception as e:
        logger.error(f"Test wizard error: {e}")
        import traceback
        return {
            "success": False,
            "error": str(e),
            "traceback": traceback.format_exc()
        }


@router.post("/cancel/{session_id}", status_code=HTTP_200_OK)
async def cancel_research(
    session_id: str,
    current_user: User = Depends(get_current_user_required),
):
    """
    取消正在进行的研究任务

    Args:
        session_id: 会话ID

    Returns:
        取消确认信息
    """
    try:
        runtime = get_deep_research_runtime()
        service = runtime.service
        await _require_owned_research_session(service, session_id, current_user)
        if not request_cancel(session_id):
            raise RuntimeError("Failed to persist research cancellation request")

        logger.info(f"Research cancellation requested for session: {session_id}")
        repository = service.session_repository
        if repository:
            await repository.aupdate_status(session_id, "paused")
        return {"success": True, "message": "Research cancellation requested"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to cancel research: {e}")
        raise HTTPException(status_code=HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


# ============ Durable research session API ============

async def _legacy_completed_dto(session_id: str):
    """Read-only compatibility for completed pre-LangGraph-Postgres sessions."""

    import asyncio
    from service.checkpoint_service import get_checkpoint_service

    legacy = await asyncio.to_thread(
        get_checkpoint_service().load_full_checkpoint, session_id
    )
    if not legacy or legacy.get("status") != "completed":
        return None
    state = dict(legacy.get("state_json") or {})
    state.setdefault("session_id", session_id)
    state.setdefault("query", legacy.get("query", ""))
    state.setdefault("phase", "completed")
    state.setdefault("final_report", legacy.get("final_report") or "")
    metadata = {
        key: value
        for key, value in legacy.items()
        if key not in {"state_json", "ui_state_json", "final_report"}
    }
    metadata["legacy"] = True
    return research_state_to_dto(state, metadata)


async def _require_owned_research_session(service, session_id: str, current_user: User):
    metadata = (
        await service.session_repository.aget_session(session_id)
        if service.session_repository
        else None
    )
    if metadata and metadata.get("user_id") == str(current_user.id):
        return metadata

    # Preserve pre-migration history, but only for its recorded owner.
    import asyncio
    from service.checkpoint_service import get_checkpoint_service

    legacy = await asyncio.to_thread(
        get_checkpoint_service().get_checkpoint_info, session_id
    )
    if legacy and legacy.get("user_id") == str(current_user.id):
        return legacy
    raise HTTPException(status_code=404, detail="Research session not found")


@router.get("/checkpoint/{session_id}", status_code=HTTP_200_OK)
async def get_checkpoint(
    session_id: str,
    current_user: User = Depends(get_current_user_required),
):
    """Return latest authoritative graph state projected for the UI."""

    service = get_research_service_v2()
    await _require_owned_research_session(service, session_id, current_user)
    data = await service.get_session(session_id)
    if data is None:
        data = await _legacy_completed_dto(session_id)
    if data:
        return {"success": True, "checkpoint": data}
    return {"success": False, "message": "No durable research session found"}


@router.get("/checkpoint/{session_id}/full", status_code=HTTP_200_OK)
async def get_full_checkpoint(
    session_id: str,
    current_user: User = Depends(get_current_user_required),
):
    """Compatibility URL returning the same latest-State projection."""

    return await get_checkpoint(session_id, current_user)


@router.get("/checkpoints", status_code=HTTP_200_OK)
async def list_checkpoints(
    user_id: Optional[str] = Query(None, description="用户 ID"),
    status: Optional[str] = Query(
        None, description="过滤状态: running/paused/completed/failed"
    ),
    limit: int = Query(20, ge=1, le=100, description="返回数量限制"),
    current_user: User = Depends(get_current_user_required),
):
    """List thin research_sessions metadata without deserializing graph state."""

    import asyncio
    from service.checkpoint_service import get_checkpoint_service

    service = get_research_service_v2()
    sessions = await service.list_sessions(
        user_id=str(current_user.id), status=status, limit=limit
    )
    # Metadata-only compatibility keeps pre-migration history visible without
    # reading state_json or using it as an execution source.
    legacy = await asyncio.to_thread(
        get_checkpoint_service().list_checkpoints,
        user_id=str(current_user.id),
        status=status,
        limit=limit,
    )
    known = {item["session_id"] for item in sessions}
    for item in legacy:
        if item["session_id"] not in known and len(sessions) < limit:
            item["legacy"] = True
            item["thread_id"] = item["session_id"]
            item["title"] = item.get("query", "")[:255]
            sessions.append(item)
    return {"success": True, "checkpoints": sessions, "total": len(sessions)}


@router.delete("/checkpoint/{session_id}", status_code=HTTP_200_OK)
async def delete_checkpoint(
    session_id: str,
    current_user: User = Depends(get_current_user_required),
):
    """Delete every owned V2 and legacy representation for this session ID."""

    import asyncio
    from service.checkpoint_service import get_checkpoint_service

    service = get_research_service_v2()
    await _require_owned_research_session(service, session_id, current_user)
    owner_id = str(current_user.id)
    repository = service.session_repository
    v2_metadata = (
        await repository.aget_session(session_id) if repository else None
    )
    legacy_service = get_checkpoint_service()
    legacy_metadata = await asyncio.to_thread(
        legacy_service.get_checkpoint_info, session_id
    )

    deleted_sources = []
    if v2_metadata and v2_metadata.get("user_id") == owner_id:
        await service.delete_session(session_id)
        deleted_sources.append("v2")
    if legacy_metadata and legacy_metadata.get("user_id") == owner_id:
        deleted = await asyncio.to_thread(
            legacy_service.delete_checkpoint, session_id
        )
        if deleted:
            deleted_sources.append("legacy")

    if not deleted_sources:
        raise HTTPException(status_code=404, detail="Research session not found")
    return {
        "success": True,
        "message": "Research session deleted",
        "deleted_sources": deleted_sources,
    }


@router.post("/resume/{session_id}", status_code=HTTP_200_OK)
async def resume_research(
    session_id: str,
    current_user: User = Depends(get_current_user_required),
):
    """Resume exclusively from the official LangGraph PostgreSQL checkpoint."""

    service = get_research_service_v2()
    await _require_owned_research_session(service, session_id, current_user)
    state = await service.graph.get_latest_state(session_id)
    if state is None:
        from service.checkpoint_service import get_checkpoint_service
        import asyncio

        legacy = await asyncio.to_thread(
            get_checkpoint_service().get_checkpoint_info, session_id
        )
        if legacy:
            raise HTTPException(
                status_code=409,
                detail=(
                    "legacy_unresumable: this session has no official "
                    "LangGraph PostgreSQL checkpoint"
                ),
            )
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST,
            detail="No durable LangGraph checkpoint found for this session",
        )

    async def generate_sse():
        async for event in service.research(
            query=state.get("query", ""),
            session_id=session_id,
            resume=True,
        ):
            yield event

    return StreamingResponse(generate_sse(), media_type="text/event-stream")

