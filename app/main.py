from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent.support_agent import SupportAgent
from app.api.deps import AppContainer
from app.api.routes import api_router
from app.config import get_settings
from app.integrations.registry import IntegrationRegistry
from app.llm.client import LLMClient
from app.logging_config import configure_logging
from app.memory.store import ConversationStore
from app.retrieval.knowledge_base import KnowledgeBase

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings = get_settings()
    settings.knowledge_dir.mkdir(parents=True, exist_ok=True)
    settings.index_dir.mkdir(parents=True, exist_ok=True)
    settings.mock_data_dir.mkdir(parents=True, exist_ok=True)
    settings.sqlite_path.parent.mkdir(parents=True, exist_ok=True)

    llm = LLMClient(settings)
    knowledge_base = KnowledgeBase(settings, llm)
    memory = ConversationStore(settings.sqlite_path, window_size=settings.memory_window)
    integrations = IntegrationRegistry(settings)
    agent = SupportAgent(settings, knowledge_base, memory, integrations, llm)
    await knowledge_base.ensure_ready()

    app.state.container = AppContainer(
        settings=settings,
        llm=llm,
        knowledge_base=knowledge_base,
        memory=memory,
        integrations=integrations,
        agent=agent,
    )
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        description="AI support agent with knowledge retrieval, conversation memory, and API integrations.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router, prefix="/api")
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
