import time
from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage
from platinum import PlatinumError, PlatinumTimeoutError, Process

from _client import (
    MAX_COMMAND_TIMEOUT_S,
    MAX_OUTPUT_BYTES,
    api_errors,
    optional_text,
    parse_env,
    platinum_client,
    sandbox_for,
    tail,
    to_int,
)

# Extra time the plugin waits past the command's own deadline for the sandbox to report it.
WAIT_SLACK_MS = 15_000


def read_output(proc: Process) -> tuple[str, str, bool]:
    """The last MAX_OUTPUT_BYTES of each stream, and whether any output was left out."""
    # Start each stream at its tail; the sandbox keeps the most recent 256 KiB per stream
    # and returns at most 64 KiB per read.
    stdout_offset = max(0, proc.stdout_len - MAX_OUTPUT_BYTES)
    stderr_offset = max(0, proc.stderr_len - MAX_OUTPUT_BYTES)
    truncated = stdout_offset > 0 or stderr_offset > 0
    stdout, stderr = [], []
    for _ in range(8):
        logs = proc.logs(stdout_offset=stdout_offset, stderr_offset=stderr_offset)
        stdout.append(logs.stdout or "")
        stderr.append(logs.stderr or "")
        truncated = truncated or bool(logs.stdout_dropped or logs.stderr_dropped)
        if logs.stdout_offset == stdout_offset and logs.stderr_offset == stderr_offset:
            break
        stdout_offset, stderr_offset = logs.stdout_offset, logs.stderr_offset
        if stdout_offset >= proc.stdout_len and stderr_offset >= proc.stderr_len:
            break
    out, cut_out = tail("".join(stdout))
    err, cut_err = tail("".join(stderr))
    return out, err, truncated or cut_out or cut_err


class RunCommandTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        command = str(tool_parameters.get("command") or "")
        if not command.strip():
            raise ValueError("command is required")
        cwd = optional_text(tool_parameters.get("cwd"))
        env = parse_env(tool_parameters.get("env_vars"))
        timeout_s = to_int(
            tool_parameters.get("timeout_seconds"), "timeout_seconds",
            default=60, minimum=1, maximum=MAX_COMMAND_TIMEOUT_S,
        )

        with platinum_client(self.runtime.credentials) as client, api_errors():
            with sandbox_for(client, tool_parameters.get("sandbox_id")) as (sbx, temporary):
                started = time.monotonic()
                # A managed process: the sandbox kills it at its deadline and keeps the
                # output it wrote until then, which a plain exec call would lose.
                proc = sbx.process.start(command, cwd=cwd, env=env, timeout_ms=timeout_s * 1000)
                killed = False
                try:
                    proc.wait(timeout_ms=timeout_s * 1000 + WAIT_SLACK_MS)
                except PlatinumTimeoutError:
                    # The sandbox did not report the end in time: stop the process here.
                    killed = True
                    try:
                        proc.kill()
                        proc.refresh()
                    except PlatinumError:
                        pass
                duration_ms = int((time.monotonic() - started) * 1000)
                stdout, stderr, truncated = read_output(proc)
                sandbox_id = sbx.id

        timed_out = bool(proc.timed_out) or killed
        exit_code = proc.exit_code if proc.exit_code is not None else -1
        result = {
            "exit_code": exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "timed_out": timed_out,
            "output_truncated": truncated,
            "duration_ms": duration_ms,
            "sandbox_id": sandbox_id,
            "temporary_sandbox": temporary,
        }
        yield self.create_json_message(result)

        text = stdout
        if stderr:
            text += ("\n" if text and not text.endswith("\n") else "") + f"[stderr]\n{stderr}"
        status = f"[timed out after {timeout_s} s]" if timed_out else f"[exit code {exit_code}]"
        if truncated:
            status += f" [output truncated to the last {MAX_OUTPUT_BYTES // 1024} KiB per stream]"
        yield self.create_text_message(f"{text.rstrip()}\n{status}".lstrip())
