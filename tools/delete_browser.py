from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage
from platinum import NotFoundError

from _client import api_errors, platinum_client, require_id


class DeleteBrowserTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        browser_id = require_id(tool_parameters.get("browser_id"), "browser_id")

        with platinum_client(self.runtime.credentials) as client, api_errors():
            try:
                answer = client.browsers.delete(browser_id)
            except NotFoundError as e:
                raise ValueError(f"Browser {browser_id} was not found (it may already be deleted).") from e

        yield self.create_json_message({"browser_id": browser_id, "status": answer.get("status") or "deleted"})
        yield self.create_text_message(f"Deleted browser {browser_id}.")
