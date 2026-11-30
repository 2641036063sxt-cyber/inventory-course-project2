"""Small async Render API adapter with bounded network retries."""

import asyncio
import logging

import httpx

logger = logging.getLogger(__name__)


class ProviderError(RuntimeError):
    pass


class RenderClient:
    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None):
        self.client = httpx.AsyncClient(
            base_url="https://api.render.com/v1", timeout=15,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            transport=transport,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.client.aclose()

    async def request(self, method: str, path: str, **kwargs):
        # A timed-out POST may have succeeded. Never send a second create request blindly.
        max_attempts = 1 if method.upper() == "POST" else 3
        for attempt in range(max_attempts):
            try:
                response = await self.client.request(method, path, **kwargs)
                if response.status_code in {429, 500, 502, 503, 504}:
                    if attempt < max_attempts - 1:
                        await asyncio.sleep(2**attempt)
                        continue
                response.raise_for_status()
                return response.json() if response.content else None
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                if attempt < max_attempts - 1:
                    await asyncio.sleep(2**attempt)
                    continue
                raise ProviderError(f"Render {method} {path} timed out or could not connect") from exc
            except httpx.HTTPStatusError as exc:
                raise ProviderError(f"Render {method} {path} returned HTTP {exc.response.status_code}") from exc
        raise ProviderError(f"Render {method} {path} failed after retries")

    async def get_postgres(self, postgres_id: str) -> dict:
        return await self.request("GET", f"/postgres/{postgres_id}")

    async def list_postgres(self, owner_id: str, name: str | None = None) -> list[dict]:
        params = {"ownerId": owner_id, "limit": 100}
        if name:
            params["name"] = name
        result = await self.request("GET", "/postgres", params=params)
        return [entry["postgres"] for entry in result]

    async def get_service(self, service_id: str) -> dict:
        return await self.request("GET", f"/services/{service_id}")

    async def get_env(self, service_id: str, key: str) -> str:
        result = await self.request("GET", f"/services/{service_id}/env-vars/{key}")
        item = result.get("envVar", result)
        if item.get("key") != key or "value" not in item:
            raise ProviderError(f"Render service environment variable {key} has an unexpected format")
        return item["value"]

    async def connection_info(self, postgres_id: str) -> dict:
        return await self.request("GET", f"/postgres/{postgres_id}/connection-info")

    async def create_postgres(self, *, name: str, owner_id: str, region: str, version: str, plan: str) -> dict:
        return await self.request("POST", "/postgres", json={
            "name": name, "ownerId": owner_id, "region": region,
            "version": version, "plan": plan,
        })

    async def delete_postgres(self, postgres_id: str) -> None:
        await self.request("DELETE", f"/postgres/{postgres_id}")

    async def set_env(self, service_id: str, key: str, value: str) -> None:
        await self.request("PUT", f"/services/{service_id}/env-vars/{key}", json={"value": value})

    async def deploy(self, service_id: str) -> str:
        result = await self.request("POST", f"/services/{service_id}/deploys", json={"deployMode": "deploy_only"})
        return result.get("id") or result["deploy"]["id"]

    async def get_deploy(self, service_id: str, deploy_id: str) -> dict:
        return await self.request("GET", f"/services/{service_id}/deploys/{deploy_id}")
