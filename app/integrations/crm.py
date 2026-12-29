from __future__ import annotations

from typing import Any

from app.config import Settings
from app.integrations.http import ExternalAPIError, get_json
from app.integrations.mock_data import load_json


class CRMClient:
    """Customer profile adapter backed by CRM API or local mock records."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.mock_path = settings.mock_data_dir / "customers.json"

    @property
    def live(self) -> bool:
        return bool(self.settings.crm_api_base_url.strip())

    def _mock_customers(self) -> list[dict[str, Any]]:
        return load_json(self.mock_path, [])

    async def get_customer(self, customer_id: str | None = None, email: str | None = None) -> dict[str, Any]:
        if not customer_id and not email:
            return {"ok": False, "error": "Provide a customer_id or email."}

        if self.live:
            try:
                params = {}
                if customer_id:
                    params["customer_id"] = customer_id
                if email:
                    params["email"] = email
                payload = await get_json(
                    self.settings.crm_api_base_url,
                    "customers/lookup",
                    api_key=self.settings.crm_api_key,
                    params=params,
                )
                return {"ok": True, "source": "live", "customer": payload}
            except ExternalAPIError as exc:
                return {"ok": False, "error": f"CRM API unavailable: {exc}"}

        customers = self._mock_customers()
        for customer in customers:
            if customer_id and customer.get("customer_id", "").upper() == customer_id.strip().upper():
                return {"ok": True, "source": "mock", "customer": customer}
            if email and customer.get("email", "").lower() == email.strip().lower():
                return {"ok": True, "source": "mock", "customer": customer}
        lookup = customer_id or email
        return {"ok": False, "error": f"No customer found for {lookup}."}
