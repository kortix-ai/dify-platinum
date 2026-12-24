from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from _client import api_errors, platinum_client, sandbox_summary, to_int

STATES = ("any", "running", "stopped", "archived")


class ListSandboxesTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        state = str(tool_parameters.get("state") or "any").strip().lower()
        if state not in STATES:
            raise ValueError(f"state must be one of {', '.join(STATES)}")
        limit = to_int(tool_parameters.get("limit"), "limit", default=20, minimum=1, maximum=200)

        with platinum_client(self.runtime.credentials) as client, api_errors():
            page = client.sandboxes.list(limit=limit, state=None if state == "any" else state)

        rows = [sandbox_summary(row) for row in page.get("rows") or []]
        yield self.create_json_message({
            "sandboxes": rows,
            "count": len(rows),
            "total": page.get("total"),
            "has_more": bool(page.get("has_more")),
        })
        if not rows:
            yield self.create_text_message("No sandboxes found.")
            return
        lines = [f"- {r['id']} {r['state']} {r['name'] or ''}".rstrip() for r in rows]
        yield self.create_text_message(f"{len(rows)} of {page.get('total')} sandbox(es):\n" + "\n".join(lines))
