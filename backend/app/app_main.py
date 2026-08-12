from contextlib import asynccontextmanager
import logging

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

from router import chat_router, document_router, research_router, search_router
from router.attachment_router import router as attachment_router
from router.auth_router import router as auth_router
from router.database_router import router as database_router
from router.knowledge_router import router as knowledge_router
from router.memory_router import router as memory_router
from router.news_router import router as news_router
from router.session_router import router as session_router
from core.database import Base, engine
from models import (
    BiddingInfo,
    ChatAttachment,
    ChatMessage,
    ChatSession,
    CompanyData,
    Document,
    DocumentIngestionOperation,
    IndustryNews,
    IndustryStats,
    KnowledgeBase,
    KnowledgeChunk,
    LongTermMemory,
    NewsCollectionTask,
    PolicyData,
    ResearchCheckpoint,
    ResearchSession,
    User,
)
from service.deep_research_v2.runtime import (
    DeepResearchRuntime,
    set_deep_research_runtime,
)

# SQLAlchemy owns business tables only. LangGraph's official saver owns and
# migrates checkpoint_* tables through setup() during lifespan startup.
Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("应用启动中...")
    deep_research_runtime = DeepResearchRuntime()

    # Durable persistence is mandatory; failure intentionally aborts startup.
    await deep_research_runtime.start()
    set_deep_research_runtime(deep_research_runtime)
    app.state.deep_research_runtime = deep_research_runtime

    try:
        try:
            from service.scheduler_service import init_scheduler_and_check_data
            await init_scheduler_and_check_data()
            logger.info("定时任务调度器启动成功")
        except Exception as exc:
            logger.error("定时任务调度器启动失败: %s", exc)

        yield
    finally:
        logger.info("应用关闭中...")
        try:
            from service.scheduler_service import get_scheduler_service
            get_scheduler_service().stop()
        except Exception as exc:
            logger.error("定时任务调度器关闭失败: %s", exc)
        set_deep_research_runtime(None)
        await deep_research_runtime.stop()


app = FastAPI(
    title="行业信息助手 API",
    description="基于 AI Agent 的行业信息助手系统",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(session_router)
app.include_router(knowledge_router)
app.include_router(attachment_router)
app.include_router(memory_router)
app.include_router(database_router)
app.include_router(document_router)
app.include_router(search_router)
app.include_router(chat_router)
app.include_router(research_router)
app.include_router(news_router)


@app.get("/hello")
async def hello_world():
    return {"status": "success", "message": "Hello World! The API is working correctly."}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

