from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage
from platinum import NotFoundError

from _client import api_errors, platinum_client, require_id


class DeleteSandboxTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        sandbox_id = require_id(tool_parameters.get("sandbox_id"), "sandbox_id")

        with platinum_client(self.runtime.credentials) as client, api_errors():
            try:
                client.sandboxes.delete(sandbox_id)
            except NotFoundError as e:
                raise ValueError(f"Sandbox {sandbox_id} was not found (it may already be deleted).") from e

        yield self.create_json_message({"sandbox_id": sandbox_id, "deleted": True})
        yield self.create_text_message(f"Deleted sandbox {sandbox_id}.")
