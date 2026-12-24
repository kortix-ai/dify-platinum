import time
from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from _client import MAX_CODE_TIMEOUT_S, MAX_OUTPUT_BYTES, api_errors, platinum_client, sandbox_for, tail, to_int


class RunPythonTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        code = str(tool_parameters.get("code") or "")
        if not code.strip():
            raise ValueError("code is required")
        timeout_s = to_int(
            tool_parameters.get("timeout_seconds"), "timeout_seconds",
            default=60, minimum=1, maximum=MAX_CODE_TIMEOUT_S,
        )

        with platinum_client(self.runtime.credentials) as client, api_errors():
            with sandbox_for(client, tool_parameters.get("sandbox_id")) as (sbx, temporary):
                started = time.monotonic()
                result = sbx.run_code(code, lang="python", timeout_ms=timeout_s * 1000)
                duration_ms = result.duration_ms or int((time.monotonic() - started) * 1000)
                sandbox_id = sbx.id

        stdout, cut_out = tail(result.stdout)
        stderr, cut_err = tail(result.stderr or result.error or "")
        # run-code reports a run stopped at its deadline as exit code -1.
        timed_out = bool(result.timed_out) or result.exit_code == -1
        yield self.create_json_message({
            "exit_code": result.exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "timed_out": timed_out,
            "output_truncated": cut_out or cut_err,
            "duration_ms": duration_ms,
            "sandbox_id": sandbox_id,
            "temporary_sandbox": temporary,
        })

        text = stdout
        if stderr:
            text += ("\n" if text and not text.endswith("\n") else "") + f"[stderr]\n{stderr}"
        status = f"[timed out after {timeout_s} s]" if timed_out else f"[exit code {result.exit_code}]"
        if cut_out or cut_err:
            status += f" [output truncated to the last {MAX_OUTPUT_BYTES // 1024} KiB per stream]"
        yield self.create_text_message(f"{text.rstrip()}\n{status}".lstrip())
