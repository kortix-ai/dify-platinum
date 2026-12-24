"""Live end-to-end check: every tool's invoke() against a real Platinum API.

    PLATINUM_API_KEY_FILE=/path/to/key PLATINUM_BASE_URL=https://api.platinum.dev \
        python tests/live_tools.py [--out tests/results/live.json]

The key is read from the file (or from PLATINUM_API_KEY) and never printed. Every sandbox
and browser the run creates is deleted before it exits, and the script checks that.
Exit code 0 means every check passed.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import uuid
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dify_plugin.entities.tool import ToolInvokeMessage  # noqa: E402  (patches gevent first)
from platinum import NotFoundError, Platinum  # noqa: E402

from provider.platinum import PlatinumProvider  # noqa: E402
from tools.create_browser import CreateBrowserTool  # noqa: E402
from tools.create_sandbox import CreateSandboxTool  # noqa: E402
from tools.delete_browser import DeleteBrowserTool  # noqa: E402
from tools.delete_sandbox import DeleteSandboxTool  # noqa: E402
from tools.list_sandboxes import ListSandboxesTool  # noqa: E402
from tools.read_file import ReadFileTool  # noqa: E402
from tools.run_command import RunCommandTool  # noqa: E402
from tools.run_python import RunPythonTool  # noqa: E402
from tools.write_file import WriteFileTool  # noqa: E402


def load_credentials() -> dict[str, str]:
    key = os.environ.get("PLATINUM_API_KEY", "")
    key_file = os.environ.get("PLATINUM_API_KEY_FILE")
    if key_file:
        key = pathlib.Path(key_file).expanduser().read_text().strip()
    if not key:
        sys.exit("Set PLATINUM_API_KEY_FILE (or PLATINUM_API_KEY).")
    return {"api_key": key, "base_url": os.environ.get("PLATINUM_BASE_URL", "")}


def collect(messages: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"json": None, "text": [], "blobs": []}
    for m in messages:
        if m.type == ToolInvokeMessage.MessageType.JSON:
            out["json"] = m.message.json_object
        elif m.type == ToolInvokeMessage.MessageType.TEXT:
            out["text"].append(m.message.text)
        elif m.type == ToolInvokeMessage.MessageType.BLOB:
            out["blobs"].append({"bytes": len(m.message.blob), "meta": dict(m.meta or {})})
    return out


class Run:
    def __init__(self, credentials: dict[str, str]) -> None:
        self.credentials = credentials
        self.records: list[dict[str, Any]] = []
        self.failures = 0

    def call(self, label: str, tool_cls: type, params: dict[str, Any], expect_error: bool = False) -> dict[str, Any]:
        started = time.monotonic()
        error = None
        result: dict[str, Any] = {"json": None, "text": [], "blobs": []}
        try:
            result = collect(tool_cls.from_credentials(self.credentials).invoke(params))
        except Exception as e:  # noqa: BLE001 - recorded and judged below
            error = f"{type(e).__name__}: {e}"
        ms = int((time.monotonic() - started) * 1000)
        self.records.append({"check": label, "tool": tool_cls.__name__, "ms": ms, "error": error, **result})
        if (error is not None) != expect_error:
            self.fail(label, f"unexpected {'success' if expect_error else 'error'}: {error}")
        print(f"{label:<34} {ms:>6} ms  {'error: ' + error[:90] if error else 'ok'}")
        return {**result, "error": error}

    def check(self, label: str, condition: bool, detail: Any = "") -> None:
        if not condition:
            self.fail(label, detail)

    def fail(self, label: str, detail: Any) -> None:
        self.failures += 1
        print(f"  FAIL {label}: {str(detail)[:300]}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "tests" / "results" / "live.json"))
    args = parser.parse_args()

    creds = load_credentials()
    run = Run(creds)
    tag = uuid.uuid4().hex[:6]
    sandbox_ids: list[str] = []
    browser_ids: list[str] = []
    started_all = time.monotonic()
    try:
        # Credentials: a good key, a bad key, a plain-http base URL.
        t = time.monotonic()
        ok = PlatinumProvider().validate_credentials(creds)
        run.records.append({"check": "validate good key", "ms": int((time.monotonic() - t) * 1000), "result": repr(ok)})
        run.check("validate good key", ok is None, ok)
        bad = PlatinumProvider().validate_credentials({**creds, "api_key": "pt_live_" + "0" * 40})
        run.check("validate bad key", bad is not None and bad.status == "invalid", bad)
        try:
            PlatinumProvider().validate_credentials({**creds, "base_url": "http://api.example.com"})
            run.fail("validate http base url", "accepted a plain-http base URL")
        except Exception as e:  # noqa: BLE001
            run.check("validate http base url", "https" in str(e), e)
        print(f"{'credential checks':<34} {'':>6}    {'ok' if run.failures == 0 else 'FAILED'}")

        r = run.call("create_sandbox", CreateSandboxTool, {"name": f"dify-test-{tag}", "ttl_minutes": 15})
        sid = (r["json"] or {}).get("sandbox_id")
        if not sid:
            run.fail("create_sandbox", r)
            return 1
        sandbox_ids.append(sid)
        run.check("create_sandbox state", r["json"].get("state") == "running", r["json"])
        run.check("create_sandbox expires", bool(r["json"].get("expires_at")), r["json"])

        r = run.call("run_command (cwd, env, exit 3)", RunCommandTool, {
            "sandbox_id": sid, "command": 'echo "$FOO"; pwd; echo oops >&2; exit 3',
            "cwd": "/tmp", "env_vars": '{"FOO": "bar"}', "timeout_seconds": 30,
        })
        j = r["json"] or {}
        run.check("run_command output", j.get("stdout") == "bar\n/tmp\n" and j.get("stderr") == "oops\n", j)
        run.check("run_command exit", j.get("exit_code") == 3 and j.get("timed_out") is False, j)

        r = run.call("run_command (timeout 3 s)", RunCommandTool, {
            "sandbox_id": sid, "command": "echo start; sleep 30; echo never", "timeout_seconds": 3,
        })
        j = r["json"] or {}
        run.check("run_command timeout", j.get("timed_out") is True and j.get("stdout") == "start\n", j)

        r = run.call("run_command (300 KB output)", RunCommandTool, {
            "sandbox_id": sid, "command": "python3 -c \"print('x' * 300000)\"",
        })
        j = r["json"] or {}
        run.check("run_command truncation", j.get("output_truncated") is True and len(j.get("stdout", "")) == 64 * 1024, len(j.get("stdout", "")))

        r = run.call("run_python", RunPythonTool, {"sandbox_id": sid, "code": "import sys\nprint(sum(range(10)), sys.version_info[0])"})
        j = r["json"] or {}
        run.check("run_python output", j.get("stdout") == "45 3\n" and j.get("exit_code") == 0, j)

        r = run.call("run_python (exception)", RunPythonTool, {"sandbox_id": sid, "code": "raise ValueError('boom')"})
        j = r["json"] or {}
        run.check("run_python exception", j.get("exit_code") == 1 and "ValueError: boom" in j.get("stderr", ""), j)

        r = run.call("run_python (timeout 2 s)", RunPythonTool, {
            "sandbox_id": sid, "code": "import time\nprint('a', flush=True)\ntime.sleep(10)", "timeout_seconds": 2,
        })
        j = r["json"] or {}
        run.check("run_python timeout", j.get("timed_out") is True and j.get("stdout") == "a\n", j)

        content = "line one\nünïcode ✓\n"
        r = run.call("write_file", WriteFileTool, {"sandbox_id": sid, "path": "/root/work/notes.txt", "content": content})
        run.check("write_file size", (r["json"] or {}).get("size_bytes") == len(content.encode()), r["json"])

        r = run.call("read_file (text)", ReadFileTool, {"sandbox_id": sid, "path": "/root/work/notes.txt"})
        run.check("read_file text", (r["json"] or {}).get("content") == content, r["json"])

        run.call("run_python (write a PNG)", RunPythonTool, {"sandbox_id": sid, "code": (
            "import struct, zlib\n"
            "def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))\n"
            "raw = b''.join(b'\\x00' + b'\\xff\\x00\\x00' * 4 for _ in range(4))\n"
            "png = b'\\x89PNG\\r\\n\\x1a\\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 4, 4, 8, 2, 0, 0, 0))"
            " + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')\n"
            "open('/root/work/red.png', 'wb').write(png)\nprint(len(png))"
        )})
        r = run.call("read_file (binary as file)", ReadFileTool, {"sandbox_id": sid, "path": "/root/work/red.png"})
        run.check("read_file blob", len(r["blobs"]) == 1 and r["blobs"][0]["meta"].get("mime_type") == "image/png", r["blobs"])

        run.call("read_file (missing)", ReadFileTool, {"sandbox_id": sid, "path": "/root/nope.txt"}, expect_error=True)

        r = run.call("list_sandboxes (running)", ListSandboxesTool, {"state": "running", "limit": 50})
        ids = [s["id"] for s in (r["json"] or {}).get("sandboxes", [])]
        run.check("list_sandboxes has ours", sid in ids, ids[:5])

        before = {s["id"] for s in Platinum(token=creds["api_key"], api_url=creds["base_url"] or None).sandboxes.list(limit=200, state="running")["rows"]}
        r = run.call("run_command (temporary sandbox)", RunCommandTool, {"command": "uname -sr; cat /etc/os-release | head -1"})
        j = r["json"] or {}
        run.check("run_command temporary", j.get("temporary_sandbox") is True and j.get("exit_code") == 0, j)
        temp_ids = [j.get("sandbox_id")] if j.get("sandbox_id") else []
        r = run.call("run_python (temporary sandbox)", RunPythonTool, {"code": "print(6 * 7)"})
        j = r["json"] or {}
        run.check("run_python temporary", j.get("temporary_sandbox") is True and j.get("stdout") == "42\n", j)
        temp_ids += [j.get("sandbox_id")] if j.get("sandbox_id") else []
        client = Platinum(token=creds["api_key"], api_url=creds["base_url"] or None)
        for tid in temp_ids:
            run.check("temporary sandbox gone", tid not in before, tid)
            try:
                state = client.sandboxes.get(tid).get("state")
            except NotFoundError:
                state = "not found"
            run.check(f"temporary sandbox {tid} deleted", state in ("deleted", "deleting", "not found"), state)
            run.records.append({"check": "temporary sandbox state after call", "sandbox_id": tid, "state": state})

        run.call("run_command (unknown sandbox)", RunCommandTool, {"sandbox_id": "sbx_doesnotexist", "command": "true"}, expect_error=True)
        run.call("run_command (bad env JSON)", RunCommandTool, {"sandbox_id": sid, "command": "true", "env_vars": "[1]"}, expect_error=True)

        r = run.call("create_browser", CreateBrowserTool, {
            "name": f"dify-test-{tag}", "start_url": "https://example.com", "max_duration_minutes": 5,
        })
        j = r["json"] or {}
        if j.get("browser_id"):
            browser_ids.append(j["browser_id"])
        run.check("create_browser cdp", str(j.get("cdp_url", "")).startswith("wss://"), {k: v for k, v in j.items() if k != "cdp_url"})
        run.check("create_browser live view", str(j.get("live_view_url", "")).startswith("https://"), j.get("live_view_url", "")[:30])
        # The CDP and live view URLs are credentials: keep them out of the saved record.
        for rec in run.records[-1:]:
            if rec.get("json"):
                rec["json"] = {k: (v[:12] + "...redacted" if k in ("cdp_url", "live_view_url") and v else v) for k, v in rec["json"].items()}
            rec["text"] = ["(redacted: contains the CDP and live view URLs)"]

        if browser_ids:
            r = run.call("delete_browser", DeleteBrowserTool, {"browser_id": browser_ids[0]})
            run.check("delete_browser", (r["json"] or {}).get("status") in ("deleting", "deleted"), r["json"])
            browser_ids.pop()

        r = run.call("delete_sandbox", DeleteSandboxTool, {"sandbox_id": sid})
        run.check("delete_sandbox", (r["json"] or {}).get("deleted") is True, r["json"])
        sandbox_ids.remove(sid)
        run.call("delete_sandbox (again)", DeleteSandboxTool, {"sandbox_id": sid}, expect_error=True)
    finally:
        client = Platinum(token=creds["api_key"], api_url=creds["base_url"] or None)
        for sid in sandbox_ids:
            try:
                client.sandboxes.delete(sid)
                print(f"cleanup: deleted leftover sandbox {sid}")
            except Exception as e:  # noqa: BLE001
                print(f"cleanup: sandbox {sid}: {e}")
        for bid in browser_ids:
            try:
                client.browsers.delete(bid)
                print(f"cleanup: deleted leftover browser {bid}")
            except Exception as e:  # noqa: BLE001
                print(f"cleanup: browser {bid}: {e}")

    total_ms = int((time.monotonic() - started_all) * 1000)
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"total_ms": total_ms, "failures": run.failures, "records": run.records}, indent=2, default=str))
    print(f"\n{len(run.records)} records, {run.failures} failure(s), {total_ms} ms total; details in {out}")
    return 1 if run.failures else 0


if __name__ == "__main__":
    sys.exit(main())
