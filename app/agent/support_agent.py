from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.agent.prompts import SYSTEM_PROMPT, format_knowledge_context
from app.agent.tools import TOOL_DEFINITIONS
from app.config import Settings
from app.integrations.registry import IntegrationRegistry
from app.llm.client import LLMClient, LLMError
from app.memory.store import ConversationStore
from app.retrieval.knowledge_base import KnowledgeBase, RetrievedChunk

logger = logging.getLogger(__name__)

ORDER_RE = re.compile(r"\bORD-\d+\b", re.IGNORECASE)
TICKET_RE = re.compile(r"\bTCK-[A-Z0-9]+\b", re.IGNORECASE)
CUSTOMER_RE = re.compile(r"\bCUS-\d+\b", re.IGNORECASE)
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)


@dataclass
class ToolTrace:
    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


@dataclass
class AgentResponse:
    session_id: str
    answer: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    tools_used: list[ToolTrace] = field(default_factory=list)
    mode: str = "demo"
    retrieved: list[RetrievedChunk] = field(default_factory=list)


class SupportAgent:
    """Orchestrates retrieval, memory, tool use, and answer generation."""

    def __init__(
        self,
        settings: Settings,
        knowledge_base: KnowledgeBase,
        memory: ConversationStore,
        integrations: IntegrationRegistry,
        llm: LLMClient,
    ) -> None:
        self.settings = settings
        self.knowledge_base = knowledge_base
        self.memory = memory
        self.integrations = integrations
        self.llm = llm

    async def reply(
        self,
        message: str,
        session_id: str | None = None,
        customer_id: str | None = None,
    ) -> AgentResponse:
        session = self.memory.get_session(session_id) if session_id else None
        if session is None:
            session = self.memory.create_session(customer_id=customer_id)
        elif customer_id and customer_id != session.customer_id:
            self.memory.update_customer_id(session.session_id, customer_id)
            session.customer_id = customer_id

        resolved_customer_id = customer_id or session.customer_id
        self.memory.add_message(session.session_id, "user", message)
        retrieved = await self.knowledge_base.search(self._retrieval_query(session.session_id, message))
        citations = [chunk.citation() for chunk in retrieved]

        if self.llm.enabled:
            try:
                answer, traces = await self._llm_turn(
                    session.session_id, message, retrieved, resolved_customer_id
                )
                mode = "llm"
            except LLMError as exc:
                logger.warning("LLM turn failed, falling back to demo mode: %s", exc)
                answer, traces = await self._demo_turn(message, retrieved, resolved_customer_id)
                mode = "demo-fallback"
        else:
            answer, traces = await self._demo_turn(message, retrieved, resolved_customer_id)
            mode = "demo"

        self.memory.add_message(
            session.session_id,
            "assistant",
            answer,
            metadata={
                "citations": citations,
                "tools_used": [trace.__dict__ for trace in traces],
                "mode": mode,
            },
        )
        return AgentResponse(
            session_id=session.session_id,
            answer=answer,
            citations=citations,
            tools_used=traces,
            mode=mode,
            retrieved=retrieved,
        )

    def _retrieval_query(self, session_id: str, message: str) -> str:
        if len(message.split()) > 8:
            return message
        previous_user = [
            item.content
            for item in self.memory.get_messages(session_id)
            if item.role == "user"
        ]
        if len(previous_user) >= 2:
            return f"{previous_user[-2]} {message}"
        return message

    async def _llm_turn(
        self,
        session_id: str,
        message: str,
        retrieved: list[RetrievedChunk],
        customer_id: str | None,
    ) -> tuple[str, list[ToolTrace]]:
        knowledge = format_knowledge_context(
            [
                {
                    "title": chunk.title,
                    "heading": chunk.heading,
                    "source": chunk.source,
                    "text": chunk.text,
                }
                for chunk in retrieved
            ]
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "system", "content": knowledge},
        ]
        if customer_id:
            messages.append(
                {
                    "role": "system",
                    "content": f"The current customer_id is {customer_id}. Use it when a tool needs a customer identifier.",
                }
            )
        history = self.memory.as_chat_history(session_id)
        # The latest user message is already stored; as_chat_history includes it.
        messages.extend(history)

        traces: list[ToolTrace] = []
        for _ in range(self.settings.max_tool_rounds):
            assistant_message = await self.llm.chat(messages, tools=TOOL_DEFINITIONS)
            tool_calls = assistant_message.get("tool_calls") or []
            if not tool_calls:
                content = (assistant_message.get("content") or "").strip()
                return content or "I could not generate a response. Please try again.", traces

            messages.append(
                {
                    "role": "assistant",
                    "content": assistant_message.get("content") or "",
                    "tool_calls": tool_calls,
                }
            )
            for call in tool_calls:
                name = call.get("function", {}).get("name", "")
                raw_args = call.get("function", {}).get("arguments") or "{}"
                try:
                    arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    arguments = {}
                if customer_id and "customer_id" not in arguments and name in {
                    "list_customer_orders",
                    "list_customer_tickets",
                    "lookup_customer",
                    "create_ticket",
                }:
                    arguments["customer_id"] = customer_id
                result = await self.integrations.dispatch(name, arguments)
                traces.append(ToolTrace(name=name, arguments=arguments, result=result))
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id"),
                        "content": json.dumps(result),
                    }
                )

        return (
            "I gathered the available account details, but I need a human teammate to finish this. "
            "I can open a ticket if you would like.",
            traces,
        )

    async def _demo_turn(
        self,
        message: str,
        retrieved: list[RetrievedChunk],
        customer_id: str | None,
    ) -> tuple[str, list[ToolTrace]]:
        traces: list[ToolTrace] = []
        lowered = message.lower()

        order_ids = ORDER_RE.findall(message)
        ticket_ids = TICKET_RE.findall(message)
        customer_ids = CUSTOMER_RE.findall(message)
        emails = EMAIL_RE.findall(message)
        resolved_customer = (customer_ids[0] if customer_ids else customer_id)

        if emails or customer_ids or (resolved_customer and any(word in lowered for word in ("account", "profile", "plan", "who am i"))):
            arguments = {
                "customer_id": resolved_customer,
                "email": emails[0] if emails else None,
            }
            result = await self.integrations.dispatch("lookup_customer", arguments)
            traces.append(ToolTrace(name="lookup_customer", arguments=arguments, result=result))

        for order_id in order_ids:
            arguments = {"order_id": order_id.upper()}
            result = await self.integrations.dispatch("lookup_order", arguments)
            traces.append(ToolTrace(name="lookup_order", arguments=arguments, result=result))

        if resolved_customer and any(word in lowered for word in ("my orders", "recent orders", "order history")):
            arguments = {"customer_id": resolved_customer}
            result = await self.integrations.dispatch("list_customer_orders", arguments)
            traces.append(ToolTrace(name="list_customer_orders", arguments=arguments, result=result))

        for ticket_id in ticket_ids:
            arguments = {"ticket_id": ticket_id.upper()}
            result = await self.integrations.dispatch("lookup_ticket", arguments)
            traces.append(ToolTrace(name="lookup_ticket", arguments=arguments, result=result))

        wants_ticket = any(
            phrase in lowered
            for phrase in ("open a ticket", "create a ticket", "file a ticket", "escalate", "talk to a human")
        )
        if wants_ticket:
            arguments = {
                "subject": message[:80],
                "description": message,
                "customer_id": resolved_customer,
                "priority": "high" if "urgent" in lowered else "normal",
                "category": "general",
            }
            result = await self.integrations.dispatch("create_ticket", arguments)
            traces.append(ToolTrace(name="create_ticket", arguments=arguments, result=result))

        answer = self._compose_demo_answer(message, retrieved, traces)
        return answer, traces

    def _compose_demo_answer(
        self,
        message: str,
        retrieved: list[RetrievedChunk],
        traces: list[ToolTrace],
    ) -> str:
        parts: list[str] = []
        if traces:
            parts.append(self._summarize_tools(traces))

        if retrieved:
            top = retrieved[0]
            excerpt = top.text.strip()
            if len(excerpt) > 700:
                excerpt = excerpt[:700].rsplit(" ", 1)[0] + "..."
            heading = f" ({top.heading})" if top.heading else ""
            parts.append(
                f"From **{top.title}**{heading}:\n{excerpt}"
            )
            if len(retrieved) > 1:
                extras = ", ".join(chunk.title for chunk in retrieved[1:3])
                parts.append(f"Related articles: {extras}.")
        elif not traces:
            parts.append(
                "I could not find a matching help article for that question. "
                "Try asking about billing, account access, API keys, shipping, or include an order ID such as ORD-10021."
            )

        parts.append(
            "Demo mode is active because no LLM API key is configured. "
            "Add OPENAI_API_KEY for fully generated answers with tool calling."
        )
        return "\n\n".join(parts)

    def _summarize_tools(self, traces: list[ToolTrace]) -> str:
        lines = ["Here is what I found in connected systems:"]
        for trace in traces:
            result = trace.result
            if not result.get("ok"):
                lines.append(f"- {trace.name}: {result.get('error', 'Lookup failed.')}")
                continue
            if trace.name == "lookup_order":
                order = result["order"]
                lines.append(
                    f"- Order {order.get('order_id')}: {order.get('status')} · "
                    f"{order.get('item')} · ETA {order.get('eta', 'n/a')}"
                )
            elif trace.name == "lookup_customer":
                customer = result["customer"]
                lines.append(
                    f"- Customer {customer.get('customer_id')}: {customer.get('name')} · "
                    f"{customer.get('plan')} plan · {customer.get('email')}"
                )
            elif trace.name == "list_customer_orders":
                orders = result.get("orders") or []
                if not orders:
                    lines.append("- No orders were found for that customer.")
                for order in orders:
                    lines.append(
                        f"- {order.get('order_id')}: {order.get('status')} · {order.get('item')}"
                    )
            elif trace.name == "lookup_ticket":
                ticket = result["ticket"]
                lines.append(
                    f"- Ticket {ticket.get('ticket_id')}: {ticket.get('status')} · {ticket.get('subject')}"
                )
            elif trace.name == "create_ticket":
                ticket = result["ticket"]
                lines.append(
                    f"- Created ticket {ticket.get('ticket_id')} ({ticket.get('status')}): {ticket.get('subject')}"
                )
            else:
                lines.append(f"- {trace.name}: completed.")
        return "\n".join(lines)
