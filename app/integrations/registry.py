from __future__ import annotations

from typing import Any

from app.config import Settings
from app.integrations.crm import CRMClient
from app.integrations.orders import OrdersClient
from app.integrations.tickets import TicketsClient


class IntegrationRegistry:
    """Facade over CRM, orders, and ticket systems used by the support agent."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.crm = CRMClient(settings)
        self.orders = OrdersClient(settings)
        self.tickets = TicketsClient(settings)

    def status(self) -> dict[str, str]:
        return {
            "crm": "live" if self.crm.live else "mock",
            "orders": "live" if self.orders.live else "mock",
            "tickets": "live" if self.tickets.live else "mock",
        }

    async def dispatch(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "lookup_customer":
            return await self.crm.get_customer(
                customer_id=arguments.get("customer_id"),
                email=arguments.get("email"),
            )
        if name == "lookup_order":
            return await self.orders.get_order(arguments.get("order_id", ""))
        if name == "list_customer_orders":
            return await self.orders.list_orders_for_customer(arguments.get("customer_id", ""))
        if name == "lookup_ticket":
            return await self.tickets.get_ticket(arguments.get("ticket_id", ""))
        if name == "list_customer_tickets":
            return await self.tickets.list_tickets_for_customer(arguments.get("customer_id", ""))
        if name == "create_ticket":
            return await self.tickets.create_ticket(
                subject=arguments.get("subject", ""),
                description=arguments.get("description", ""),
                customer_id=arguments.get("customer_id"),
                priority=arguments.get("priority", "normal"),
                category=arguments.get("category", "general"),
            )
        return {"ok": False, "error": f"Unknown tool: {name}"}
