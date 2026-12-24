import mimetypes
import posixpath
from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage
from platinum import NotFoundError

from _client import api_errors, connect, platinum_client, require_id, require_path

MAX_READ_BYTES = 10 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024


class ReadFileTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        sandbox_id = require_id(tool_parameters.get("sandbox_id"), "sandbox_id")
        path = require_path(tool_parameters.get("path"))

        with platinum_client(self.runtime.credentials) as client, api_errors():
            sbx = connect(client, sandbox_id)
            try:
                info = sbx.files.stat(path)
            except NotFoundError as e:
                raise ValueError(f"{path} does not exist in sandbox {sandbox_id}") from e
            if info.get("is_dir"):
                raise ValueError(f"{path} is a directory; list it with run_command (ls -la {path})")
            size = int(info.get("size") or 0)
            if size > MAX_READ_BYTES:
                raise ValueError(f"{path} is {size} bytes; read_file returns files up to {MAX_READ_BYTES} bytes")
            data = sbx.files.read(path)

        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None

        if text is None or "\x00" in text:
            mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
            yield self.create_json_message({
                "sandbox_id": sandbox_id, "path": path, "size_bytes": len(data),
                "is_text": False, "mime_type": mime,
            })
            yield self.create_blob_message(
                blob=data, meta={"mime_type": mime, "filename": posixpath.basename(path) or "file"}
            )
            return

        truncated = len(data) > MAX_TEXT_BYTES
        if truncated:
            text = data[:MAX_TEXT_BYTES].decode("utf-8", errors="ignore")
        yield self.create_json_message({
            "sandbox_id": sandbox_id, "path": path, "size_bytes": len(data),
            "is_text": True, "truncated": truncated, "content": text,
        })
        yield self.create_text_message(text)
