from __future__ import annotations

from typing import Any

import httpx


class ExternalAPIError(RuntimeError):
    """Raised when a live integration request fails."""


async def get_json(base_url: str, path: str, api_key: str = "", params: dict[str, Any] | None = None) -> Any:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(url, headers=headers, params=params)
    except httpx.HTTPError as exc:
        raise ExternalAPIError(str(exc)) from exc
    if response.status_code >= 400:
        raise ExternalAPIError(f"{response.status_code}: {response.text}")
    return response.json()


async def post_json(base_url: str, path: str, payload: dict[str, Any], api_key: str = "") -> Any:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise ExternalAPIError(str(exc)) from exc
    if response.status_code >= 400:
        raise ExternalAPIError(f"{response.status_code}: {response.text}")
    return response.json()
