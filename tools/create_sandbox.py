from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from _client import CREATE_WAIT_MS, CREATED_BY, api_errors, optional_text, platinum_client, sandbox_summary, to_int


class CreateSandboxTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        template = optional_text(tool_parameters.get("template"))
        name = optional_text(tool_parameters.get("name"))
        region = optional_text(tool_parameters.get("region"))
        ttl_minutes = to_int(tool_parameters.get("ttl_minutes"), "ttl_minutes", default=60, minimum=1, maximum=1440)

        with platinum_client(self.runtime.credentials) as client, api_errors():
            sbx = client.sandboxes.create(
                template=template,
                name=name,
                region=region,
                ttl_seconds=ttl_minutes * 60,
                metadata=dict(CREATED_BY),
                wait_for_running=True,
                wait_timeout_ms=CREATE_WAIT_MS,
            )
            info = sandbox_summary(client.sandboxes.get(sbx.id))

        # The API may report the image a template resolved to; show the name that was asked for.
        info["template"] = template or "pt-base"
        result = {"sandbox_id": sbx.id, **{k: v for k, v in info.items() if k != "id"}}
        yield self.create_json_message(result)
        yield self.create_text_message(
            f"Created sandbox {sbx.id} ({info['template']}, region {info.get('region')}). "
            f"It is deleted automatically at {info.get('expires_at')}."
        )
