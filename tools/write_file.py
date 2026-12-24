from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from _client import api_errors, connect, platinum_client, require_id, require_path

MAX_WRITE_BYTES = 10 * 1024 * 1024


class WriteFileTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        sandbox_id = require_id(tool_parameters.get("sandbox_id"), "sandbox_id")
        path = require_path(tool_parameters.get("path"))
        content = tool_parameters.get("content")
        if content is None:
            raise ValueError("content is required (it may be an empty string)")
        data = str(content).encode("utf-8")
        if len(data) > MAX_WRITE_BYTES:
            raise ValueError(f"content is {len(data)} bytes; write_file accepts at most {MAX_WRITE_BYTES} bytes")

        with platinum_client(self.runtime.credentials) as client, api_errors():
            sbx = connect(client, sandbox_id)
            sbx.files.write(path, data)

        yield self.create_json_message({"sandbox_id": sandbox_id, "path": path, "size_bytes": len(data)})
        yield self.create_text_message(f"Wrote {len(data)} bytes to {path} in sandbox {sandbox_id}.")
