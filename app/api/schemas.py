from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str | None = None
    customer_id: str | None = None


class Citation(BaseModel):
    chunk_id: str
    title: str
    source: str
    heading: str | None = None
    score: float


class ToolUsage(BaseModel):
    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    citations: list[Citation]
    tools_used: list[ToolUsage]
    mode: str


class SessionCreateRequest(BaseModel):
    customer_id: str | None = None
    title: str | None = None


class SessionSummary(BaseModel):
    session_id: str
    customer_id: str | None
    title: str
    summary: str
    created_at: str
    updated_at: str
    message_count: int = 0


class MessageOut(BaseModel):
    message_id: str
    role: str
    content: str
    metadata: dict[str, Any]
    created_at: str


class SessionDetail(SessionSummary):
    messages: list[MessageOut]


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=12)


class KnowledgeHit(BaseModel):
    chunk_id: str
    title: str
    source: str
    heading: str | None
    text: str
    score: float
    retriever: str


class IngestResponse(BaseModel):
    documents: int
    chunks: int


class HealthResponse(BaseModel):
    status: str
    app: str
    llm_enabled: bool
    knowledge_chunks: int
    integrations: dict[str, str]
