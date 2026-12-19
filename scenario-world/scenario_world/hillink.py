from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

import httpx


class HillinkError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, payload: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class VisitClient(Protocol):
    async def run_visit(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class AutonomyClient(Protocol):
    async def autonomy_meta(self) -> dict[str, Any]: ...

    async def autonomy_preview(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    async def run_autonomy(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class HillinkApi(VisitClient, AutonomyClient, Protocol):
    """The two HILLINK endpoints Scenario World depends on."""


class HillinkClient(VisitClient, AutonomyClient):
    def __init__(self, base_url: str, timeout_s: float = 900.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    async def run_visit(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/visit", payload, operation="visit")

    async def autonomy_meta(self) -> dict[str, Any]:
        return await self._request("GET", "/api/autonomy/meta", None, operation="autonomy meta")

    async def autonomy_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/autonomy/preview", payload, operation="autonomy preview")

    async def run_autonomy(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/autonomy", payload, operation="autonomy")

    async def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
        *,
        operation: str,
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout_s) as client:
                response = await client.request(method, path, json=payload)
        except httpx.HTTPError as exc:
            raise HillinkError(f"HILLINK request failed: {type(exc).__name__}: {exc}") from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise HillinkError(
                f"HILLINK returned non-JSON response ({response.status_code})",
                status_code=response.status_code,
                payload=response.text[:1000],
            ) from exc

        if response.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
            message = data.get("error") if isinstance(data, dict) else str(data)
            code = data.get("code") if isinstance(data, dict) else None
            raise HillinkError(
                f"HILLINK {operation} failed ({response.status_code}): {message}"
                + (f" [{code}]" if code else ""),
                status_code=response.status_code,
                payload=data,
            )
        if not isinstance(data, dict):
            raise HillinkError("HILLINK response must be a JSON object", payload=data)
        return data


class FixtureHillinkClient:
    def __init__(self, fixture_path: Path, autonomy_fixture_path: Path | None = None) -> None:
        self.fixture_path = fixture_path
        self.autonomy_fixture_path = autonomy_fixture_path or (
            fixture_path.parent / "hillink_autonomy.json"
        )

    async def run_visit(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = json.loads(self.fixture_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise HillinkError("fixture must be a JSON object")
        data.setdefault("request_echo", payload)
        return data

    async def autonomy_meta(self) -> dict[str, Any]:
        data = self._read_autonomy_fixture()
        meta = data.get("meta")
        if not isinstance(meta, dict):
            raise HillinkError("autonomy fixture must include a meta object")
        return meta

    async def autonomy_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = self._read_autonomy_fixture()
        preview = data.get("preview")
        if not isinstance(preview, dict):
            raise HillinkError("autonomy fixture must include a preview object")
        result = dict(preview)
        result.setdefault("request_echo", payload)
        return result

    async def run_autonomy(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = self._read_autonomy_fixture()
        result = data.get("run")
        if not isinstance(result, dict):
            raise HillinkError("autonomy fixture must include a run object")
        result.setdefault("request_echo", payload)
        return result

    def _read_autonomy_fixture(self) -> dict[str, Any]:
        data = json.loads(self.autonomy_fixture_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise HillinkError("autonomy fixture must be a JSON object")
        return data
