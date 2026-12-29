from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import Settings
from app.integrations.http import ExternalAPIError, get_json, post_json
from app.integrations.mock_data import load_json, save_json


class TicketsClient:
    """Support ticket adapter. Mock tickets persist to local JSON for demo continuity."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.mock_path = settings.mock_data_dir / "tickets.json"

    @property
    def live(self) -> bool:
        return bool(self.settings.tickets_api_base_url.strip())

    def _mock_tickets(self) -> list[dict[str, Any]]:
        return load_json(self.mock_path, [])

    async def get_ticket(self, ticket_id: str) -> dict[str, Any]:
        ticket_id = ticket_id.strip().upper()
        if self.live:
            try:
                payload = await get_json(
                    self.settings.tickets_api_base_url,
                    f"tickets/{ticket_id}",
                    api_key=self.settings.tickets_api_key,
                )
                return {"ok": True, "source": "live", "ticket": payload}
            except ExternalAPIError as exc:
                return {"ok": False, "error": f"Tickets API unavailable: {exc}"}

        for ticket in self._mock_tickets():
            if ticket.get("ticket_id", "").upper() == ticket_id:
                return {"ok": True, "source": "mock", "ticket": ticket}
        return {"ok": False, "error": f"No ticket found for {ticket_id}."}

    async def create_ticket(
        self,
        subject: str,
        description: str,
        customer_id: str | None = None,
        priority: str = "normal",
        category: str = "general",
    ) -> dict[str, Any]:
        payload = {
            "subject": subject.strip(),
            "description": description.strip(),
            "customer_id": customer_id,
            "priority": priority,
            "category": category,
        }
        if not payload["subject"] or not payload["description"]:
            return {"ok": False, "error": "Subject and description are required."}

        if self.live:
            try:
                created = await post_json(
                    self.settings.tickets_api_base_url,
                    "tickets",
                    payload,
                    api_key=self.settings.tickets_api_key,
                )
                return {"ok": True, "source": "live", "ticket": created}
            except ExternalAPIError as exc:
                return {"ok": False, "error": f"Tickets API unavailable: {exc}"}

        tickets = self._mock_tickets()
        ticket = {
            "ticket_id": f"TCK-{uuid.uuid4().hex[:6].upper()}",
            "status": "open",
            "created_at": datetime.now(timezone.utc).isoformat(),
            **payload,
        }
        tickets.append(ticket)
        save_json(self.mock_path, tickets)
        return {"ok": True, "source": "mock", "ticket": ticket}

    async def list_tickets_for_customer(self, customer_id: str) -> dict[str, Any]:
        customer_id = customer_id.strip().upper()
        if self.live:
            try:
                payload = await get_json(
                    self.settings.tickets_api_base_url,
                    "tickets",
                    api_key=self.settings.tickets_api_key,
                    params={"customer_id": customer_id},
                )
                return {"ok": True, "source": "live", "tickets": payload}
            except ExternalAPIError as exc:
                return {"ok": False, "error": f"Tickets API unavailable: {exc}"}

        tickets = [
            ticket
            for ticket in self._mock_tickets()
            if (ticket.get("customer_id") or "").upper() == customer_id
        ]
        return {"ok": True, "source": "mock", "tickets": tickets}
