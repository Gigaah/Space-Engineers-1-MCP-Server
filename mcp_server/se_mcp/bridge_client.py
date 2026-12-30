"""Typed HTTP JSON-RPC Client for the Space Engineers 1 In-Game Bridge Plugin."""

from __future__ import annotations

from typing import Any, Dict, Optional

import httpx

from .config import ServerConfig, save_live_dlc_cache


class BridgeUnavailableError(RuntimeError):
    """Raised when Space Engineers 1 (or the MCP Bridge plugin) is not running."""


class SpaceEngineersBridgeClient:
    """Communicates with SpaceEngineersMcpBridge.dll listening on 127.0.0.1."""

    def __init__(self, cfg: ServerConfig, timeout_sec: float = 20.0) -> None:
        self.cfg = cfg
        self.timeout_sec = timeout_sec

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.cfg.auth_token}",
            "Content-Type": "application/json",
        }

    def is_connected(self) -> bool:
        try:
            resp = httpx.get(
                f"{self.cfg.bridge_url}/health",
                headers=self._headers(),
                timeout=1.5,
            )
            return resp.status_code == 200
        except Exception:
            return False

    def call(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None) -> Dict[str, Any]:
        payload = {"method": method, "params": params or {}}
        try:
            resp = httpx.post(
                f"{self.cfg.bridge_url}/rpc",
                headers=self._headers(),
                json=payload,
                timeout=timeout or self.timeout_sec,
            )
        except httpx.ConnectError as exc:
            raise BridgeUnavailableError(
                f"Space Engineers in-game bridge is not reachable at {self.cfg.bridge_url}. "
                f"Offline design, catalog, analyzer, and blueprint tools all work while the game is closed! "
                f"To use live in-game tools, launch Space Engineers using launch_se_with_mcp.bat (or Pulsar) and load a world."
            ) from exc
        except httpx.HTTPError as exc:
            raise BridgeUnavailableError(f"Bridge HTTP communication error: {exc}") from exc

        if resp.status_code == 401:
            raise RuntimeError("Bridge rejected Bearer token (401 Unauthorized). Check config.json auth_token.")
        data = resp.json()
        if not data.get("ok", False):
            raise RuntimeError(f"In-game bridge error ({method}): {data.get('error', 'Unknown error')}")

        result = data.get("result", {})
        # Opportunistically update local owned-DLC cache whenever status or dlc_status returns owned DLCs
        if isinstance(result, dict) and "owned_dlc_app_ids" in result:
            save_live_dlc_cache(
                result.get("owned_dlc_app_ids", []),
                result.get("owned_dlc_subtypes", []),
            )
        return result
