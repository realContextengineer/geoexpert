"""Small private client for the Supabase agent-control Edge Function."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_FUNCTION_URL = (
    "https://aoaxouldrgunihrmzrje.supabase.co/functions/v1/agent-control"
)


class ControlPlaneError(RuntimeError):
    """A bounded error safe to print in local worker logs."""


class ControlPlaneClient:
    def __init__(self, url: str | None = None, token: str | None = None) -> None:
        self.url = (url or os.environ.get("SUPABASE_AGENT_CONTROL_URL") or DEFAULT_FUNCTION_URL).rstrip("/")
        self.token = token or os.environ.get("HERMES_BRIDGE_TOKEN", "") or self._keychain_token()
        if not self.token:
            raise ControlPlaneError(
                "HERMES_BRIDGE_TOKEN is required in the environment or macOS Keychain."
            )

    @staticmethod
    def _keychain_token() -> str:
        if os.uname().sysname != "Darwin":
            return ""
        completed = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-a",
                "aeoexpert",
                "-s",
                "HERMES_BRIDGE_TOKEN",
                "-w",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return completed.stdout.strip() if completed.returncode == 0 else ""

    def call(self, action: str, **payload: Any) -> dict[str, Any]:
        body = json.dumps({"action": action, **payload}, ensure_ascii=False).encode("utf-8")
        request = Request(
            self.url,
            data=body,
            method="POST",
            headers={
                "content-type": "application/json",
                "x-hermes-bridge-token": self.token,
                "user-agent": "AEOExpertPrivateBridge/1.0",
            },
        )
        try:
            with urlopen(request, timeout=45) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            try:
                message = json.loads(detail).get("error", "Control plane request failed.")
            except json.JSONDecodeError:
                message = "Control plane request failed."
            raise ControlPlaneError(str(message)[:2000]) from error
        except (URLError, TimeoutError, json.JSONDecodeError) as error:
            raise ControlPlaneError("The Supabase agent control plane could not be reached safely.") from error
        if not isinstance(result, dict):
            raise ControlPlaneError("The control plane returned an invalid response.")
        if result.get("error"):
            raise ControlPlaneError(str(result["error"])[:2000])
        return result
