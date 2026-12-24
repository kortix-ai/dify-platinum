from collections.abc import Generator
from typing import Any
from urllib.parse import urlsplit

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage
from platinum import PlatinumError

from _client import CREATED_BY, api_errors, describe_error, optional_text, platinum_client, to_bool, to_int


def check_start_url(value: Any) -> str | None:
    url = optional_text(value)
    if url is None:
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("start_url must be an http:// or https:// URL")
    return url


class CreateBrowserTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        name = optional_text(tool_parameters.get("name"))
        if name is not None and len(name) > 64:
            raise ValueError("name must be at most 64 characters")
        start_url = check_start_url(tool_parameters.get("start_url"))
        max_minutes = to_int(
            tool_parameters.get("max_duration_minutes"), "max_duration_minutes",
            default=30, minimum=1, maximum=1440,
        )
        headful = to_bool(tool_parameters.get("headful"))

        with platinum_client(self.runtime.credentials) as client, api_errors():
            # No idempotency key: if this call is cut off before Platinum answers, Platinum
            # deletes the browser instead of leaving one running that nobody has the id of.
            browser = client.browsers.create(
                name=name,
                start_url=start_url,
                headful=headful,
                max_duration_minutes=max_minutes,
                on_expire="delete",
                metadata=dict(CREATED_BY),
            )
            live: dict[str, Any] = {}
            live_error = None
            try:
                # A view-only link: whoever opens it can watch, not click, type or navigate.
                live = client.browsers.live_url(
                    browser["id"], mode="view", ttl_seconds=max(60, min(max_minutes * 60, 86_400))
                )
            except PlatinumError as e:
                live_error = describe_error(e)

        result = {
            "browser_id": browser.get("id"),
            "status": browser.get("status"),
            "cdp_url": browser.get("cdp_url"),
            "cdp_url_expires_at": browser.get("cdp_url_expires_at"),
            "live_view_url": live.get("url"),
            "live_view_expires_at": live.get("expires_at"),
            "expires_at": browser.get("expires_at"),
            "region": browser.get("region"),
            "headful": browser.get("headful"),
            "started_in_ms": browser.get("started_in_ms"),
        }
        if live_error:
            result["live_view_error"] = live_error
        yield self.create_json_message(result)
        yield self.create_text_message(
            f"Started browser {result['browser_id']} ({'headful' if result['headful'] else 'headless'}, "
            f"region {result['region']}). It is deleted automatically at {result['expires_at']}.\n"
            f"CDP URL (full control, valid until {result['cdp_url_expires_at']}): {result['cdp_url']}\n"
            f"Live view (watch only): {result['live_view_url'] or 'unavailable'}"
        )
