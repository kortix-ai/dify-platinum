"""Run the packaged plugin through the Dify plugin CLI and invoke its tools over the plugin protocol.

This uses dify_plugin's own integration harness (PluginRunner), which starts the plugin with
`dify plugin run` exactly as the plugin daemon does and talks to it over stdin/stdout:

    DIFY_CLI_PATH=/path/to/dify PLATINUM_API_KEY_FILE=/path/to/key \
        python tests/runner_tools.py path/to/platinum-0.0.1.difypkg

Every sandbox and browser it creates is deleted before it exits. Exit code 0 means every check passed.
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time
from typing import Any

from dify_plugin.config.integration_config import IntegrationConfig
from dify_plugin.core.entities.plugin.request import (
    PluginInvokeType,
    ToolActions,
    ToolInvokeRequest,
    ToolValidateCredentialsRequest,
)
from dify_plugin.entities.tool import ToolInvokeMessage
from dify_plugin.integration.run import PluginRunner
from platinum import Platinum
from pydantic import BaseModel, ConfigDict


class AnyResponse(BaseModel):
    model_config = ConfigDict(extra="allow")


def credentials() -> dict[str, str]:
    key = os.environ.get("PLATINUM_API_KEY", "")
    if os.environ.get("PLATINUM_API_KEY_FILE"):
        key = pathlib.Path(os.environ["PLATINUM_API_KEY_FILE"]).expanduser().read_text().strip()
    if not key:
        sys.exit("Set PLATINUM_API_KEY_FILE (or PLATINUM_API_KEY).")
    return {"api_key": key, "base_url": os.environ.get("PLATINUM_BASE_URL", "")}


def main() -> int:
    package = sys.argv[1] if len(sys.argv) > 1 else "."
    creds = credentials()
    failures = 0
    created: list[tuple[str, str]] = []
    log: list[dict[str, Any]] = []

    def check(label: str, ok: bool, detail: Any = "") -> None:
        nonlocal failures
        if not ok:
            failures += 1
            print(f"  FAIL {label}: {str(detail)[:300]}")

    with PluginRunner(config=IntegrationConfig(), plugin_package_path=package) as runner:

        def tool(name: str, params: dict[str, Any]) -> dict[str, Any]:
            started = time.monotonic()
            out: dict[str, Any] = {"json": None, "text": [], "blobs": 0, "error": None}
            try:
                for msg in runner.invoke(
                    PluginInvokeType.Tool, ToolActions.InvokeTool,
                    payload=ToolInvokeRequest(user_id="runner-test", provider="platinum", tool=name,
                                              credentials=creds, tool_parameters=params),
                    response_type=ToolInvokeMessage,
                ):
                    if msg.type == ToolInvokeMessage.MessageType.JSON:
                        out["json"] = msg.message.json_object
                    elif msg.type == ToolInvokeMessage.MessageType.TEXT:
                        out["text"].append(msg.message.text)
                    elif msg.type in (ToolInvokeMessage.MessageType.BLOB, ToolInvokeMessage.MessageType.BLOB_CHUNK):
                        out["blobs"] += 1
            except Exception as e:  # noqa: BLE001 - reported below
                out["error"] = f"{type(e).__name__}: {e}"
            out["ms"] = int((time.monotonic() - started) * 1000)
            print(f"{name:<16} {out['ms']:>6} ms  {(out['error'] or 'ok')[-160:]}")
            log.append({"tool": name, **{k: v for k, v in out.items() if k != "text"}})
            return out

        def validate(creds_: dict[str, str]) -> dict[str, Any]:
            started = time.monotonic()
            responses = list(runner.invoke(
                PluginInvokeType.Tool, ToolActions.ValidateCredentials,
                payload=ToolValidateCredentialsRequest(user_id="runner-test", provider="platinum", credentials=creds_,
                                                       credential_type="api_key", result_format="detailed"),
                response_type=AnyResponse,
            ))
            result = responses[-1].model_dump() if responses else {}
            print(f"{'validate':<16} {int((time.monotonic() - started) * 1000):>6} ms  {result}")
            return result

        try:
            check("validate good key", validate(creds).get("status") == "valid")
            check("validate bad key", validate({**creds, "api_key": "pt_live_" + "0" * 40}).get("status") == "invalid")

            r = tool("run_python", {"code": "print(2 + 2)", "timeout_seconds": 30.0})
            check("run_python", (r["json"] or {}).get("stdout") == "4\n", r)

            r = tool("create_sandbox", {"name": "dify-runner-test", "ttl_minutes": 10.0})
            sid = (r["json"] or {}).get("sandbox_id")
            check("create_sandbox", bool(sid), r)
            if sid:
                created.append(("sandbox", sid))
                r = tool("run_command", {"sandbox_id": sid, "command": "echo $X; exit 2", "env_vars": '{"X": "y"}', "timeout_seconds": 20.0})
                check("run_command", (r["json"] or {}).get("stdout") == "y\n" and r["json"].get("exit_code") == 2, r)
                r = tool("write_file", {"sandbox_id": sid, "path": "/root/a.txt", "content": "hello"})
                check("write_file", (r["json"] or {}).get("size_bytes") == 5, r)
                r = tool("read_file", {"sandbox_id": sid, "path": "/root/a.txt"})
                check("read_file", (r["json"] or {}).get("content") == "hello", r)
                r = tool("list_sandboxes", {"state": "running", "limit": 50.0})
                check("list_sandboxes", sid in [s["id"] for s in (r["json"] or {}).get("sandboxes", [])], r["json"])
                r = tool("delete_sandbox", {"sandbox_id": sid})
                check("delete_sandbox", (r["json"] or {}).get("deleted") is True, r)
                if (r["json"] or {}).get("deleted"):
                    created.remove(("sandbox", sid))

            r = tool("create_browser", {"max_duration_minutes": 5.0, "headful": False})
            bid = (r["json"] or {}).get("browser_id")
            check("create_browser", bool(bid) and str(r["json"].get("cdp_url", "")).startswith("wss://"), r.get("error"))
            if bid:
                created.append(("browser", bid))
                r = tool("delete_browser", {"browser_id": bid})
                check("delete_browser", r["error"] is None, r)
                if r["error"] is None:
                    created.remove(("browser", bid))

            r = tool("run_command", {"command": "true", "timeout_seconds": 999.0})
            check("run_command rejects timeout 999", r["error"] is not None and "between 1 and 180" in r["error"], r)
        finally:
            client = Platinum(token=creds["api_key"], api_url=creds["base_url"] or None)
            for kind, rid in created:
                try:
                    (client.sandboxes.delete if kind == "sandbox" else client.browsers.delete)(rid)
                    print(f"cleanup: deleted {kind} {rid}")
                except Exception as e:  # noqa: BLE001
                    print(f"cleanup: {kind} {rid}: {e}")

    # Browser URLs are credentials: drop them from the saved log.
    for entry in log:
        if isinstance(entry.get("json"), dict):
            for k in ("cdp_url", "live_view_url"):
                if entry["json"].get(k):
                    entry["json"][k] = entry["json"][k][:12] + "...redacted"
    out = os.environ.get("RUNNER_LOG")
    if out:
        pathlib.Path(out).write_text(json.dumps(log, indent=2, default=str))
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
