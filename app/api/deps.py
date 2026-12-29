from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.agent.support_agent import SupportAgent
from app.config import Settings
from app.integrations.registry import IntegrationRegistry
from app.llm.client import LLMClient
from app.memory.store import ConversationStore
from app.retrieval.knowledge_base import KnowledgeBase


@dataclass
class AppContainer:
    settings: Settings
    llm: LLMClient
    knowledge_base: KnowledgeBase
    memory: ConversationStore
    integrations: IntegrationRegistry
    agent: SupportAgent


def get_container(request: Request) -> AppContainer:
    return request.app.state.container
