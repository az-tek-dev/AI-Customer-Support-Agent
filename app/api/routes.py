from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import AppContainer, get_container
from app.api.schemas import (
    ChatRequest,
    ChatResponse,
    Citation,
    HealthResponse,
    IngestResponse,
    KnowledgeHit,
    KnowledgeSearchRequest,
    MessageOut,
    SessionCreateRequest,
    SessionDetail,
    SessionSummary,
    ToolUsage,
)

api_router = APIRouter()


@api_router.get("/health", response_model=HealthResponse)
async def health(container: AppContainer = Depends(get_container)) -> HealthResponse:
    await container.knowledge_base.ensure_ready()
    return HealthResponse(
        status="ok",
        app=container.settings.app_name,
        llm_enabled=container.llm.enabled,
        knowledge_chunks=container.knowledge_base.chunk_count,
        integrations=container.integrations.status(),
    )


@api_router.post("/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest, container: AppContainer = Depends(get_container)) -> ChatResponse:
    if payload.session_id and not container.memory.get_session(payload.session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    result = await container.agent.reply(
        message=payload.message.strip(),
        session_id=payload.session_id,
        customer_id=payload.customer_id,
    )
    return ChatResponse(
        session_id=result.session_id,
        answer=result.answer,
        citations=[Citation(**item) for item in result.citations],
        tools_used=[ToolUsage(**trace.__dict__) for trace in result.tools_used],
        mode=result.mode,
    )


@api_router.post("/sessions", response_model=SessionSummary)
async def create_session(
    payload: SessionCreateRequest,
    container: AppContainer = Depends(get_container),
) -> SessionSummary:
    session = container.memory.create_session(customer_id=payload.customer_id, title=payload.title)
    return SessionSummary(**session.__dict__)


@api_router.get("/sessions", response_model=list[SessionSummary])
async def list_sessions(container: AppContainer = Depends(get_container)) -> list[SessionSummary]:
    return [SessionSummary(**session.__dict__) for session in container.memory.list_sessions()]


@api_router.get("/sessions/{session_id}", response_model=SessionDetail)
async def get_session(session_id: str, container: AppContainer = Depends(get_container)) -> SessionDetail:
    session = container.memory.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    messages = [
        MessageOut(
            message_id=item.message_id,
            role=item.role,
            content=item.content,
            metadata=item.metadata,
            created_at=item.created_at,
        )
        for item in container.memory.get_messages(session_id)
    ]
    return SessionDetail(**session.__dict__, messages=messages)


@api_router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, container: AppContainer = Depends(get_container)) -> dict[str, bool]:
    deleted = container.memory.delete_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"deleted": True}


@api_router.get("/knowledge/documents")
async def list_documents(container: AppContainer = Depends(get_container)) -> dict:
    await container.knowledge_base.ensure_ready()
    return {"documents": container.knowledge_base.list_documents()}


@api_router.post("/knowledge/search", response_model=list[KnowledgeHit])
async def search_knowledge(
    payload: KnowledgeSearchRequest,
    container: AppContainer = Depends(get_container),
) -> list[KnowledgeHit]:
    hits = await container.knowledge_base.search(payload.query, top_k=payload.top_k)
    return [
        KnowledgeHit(
            chunk_id=hit.chunk_id,
            title=hit.title,
            source=hit.source,
            heading=hit.heading,
            text=hit.text,
            score=hit.score,
            retriever=hit.retriever,
        )
        for hit in hits
    ]


@api_router.post("/knowledge/ingest", response_model=IngestResponse)
async def ingest_knowledge(container: AppContainer = Depends(get_container)) -> IngestResponse:
    stats = await container.knowledge_base.ingest(persist=True)
    return IngestResponse(**stats)


@api_router.get("/integrations/status")
async def integration_status(container: AppContainer = Depends(get_container)) -> dict:
    return {"integrations": container.integrations.status()}
