from __future__ import annotations

from typing import Any

from app.config import Settings
from app.integrations.http import ExternalAPIError, get_json
from app.integrations.mock_data import load_json


class OrdersClient:
    """Order lookup adapter. Uses a live API when configured, otherwise local mock data."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.mock_path = settings.mock_data_dir / "orders.json"

    @property
    def live(self) -> bool:
        return bool(self.settings.orders_api_base_url.strip())

    def _mock_orders(self) -> list[dict[str, Any]]:
        return load_json(self.mock_path, [])

    async def get_order(self, order_id: str) -> dict[str, Any]:
        order_id = order_id.strip().upper()
        if self.live:
            try:
                return await get_json(
                    self.settings.orders_api_base_url,
                    f"orders/{order_id}",
                    api_key=self.settings.orders_api_key,
                )
            except ExternalAPIError as exc:
                return {"ok": False, "error": f"Orders API unavailable: {exc}"}

        for order in self._mock_orders():
            if order.get("order_id", "").upper() == order_id:
                return {"ok": True, "source": "mock", "order": order}
        return {"ok": False, "error": f"No order found for {order_id}."}

    async def list_orders_for_customer(self, customer_id: str) -> dict[str, Any]:
        customer_id = customer_id.strip().upper()
        if self.live:
            try:
                payload = await get_json(
                    self.settings.orders_api_base_url,
                    "orders",
                    api_key=self.settings.orders_api_key,
                    params={"customer_id": customer_id},
                )
                return {"ok": True, "source": "live", "orders": payload}
            except ExternalAPIError as exc:
                return {"ok": False, "error": f"Orders API unavailable: {exc}"}

        orders = [
            order
            for order in self._mock_orders()
            if order.get("customer_id", "").upper() == customer_id
        ]
        return {"ok": True, "source": "mock", "orders": orders}
