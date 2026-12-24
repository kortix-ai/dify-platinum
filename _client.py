"""Shared helpers for the Platinum tools: the API client, input checks and output shaping."""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

from platinum import (
    AuthenticationError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    Platinum,
    PlatinumError,
    PlatinumTimeoutError,
    RateLimitError,
    Sandbox,
)

DEFAULT_API_URL = "https://api.platinum.dev"

# Every sandbox and browser the plugin creates carries this tag, so it can be found in the
# Platinum dashboard or with list_sandboxes.
CREATED_BY = {"created_by": "dify-plugin"}

# Per-request timeout of the API client, in seconds. Calls that wait longer (create, a
# command's run) set their own.
REQUEST_TIMEOUT_S = 60.0

# How long create_sandbox waits for the sandbox to be running. Dify gives a tool call 300 s.
CREATE_WAIT_MS = 120_000

# The same for the sandbox run_command or run_python creates for one call (it usually takes
# about a second), so that the create, a 180 s command and the delete fit in the 300 s.
EPHEMERAL_CREATE_WAIT_MS = 60_000

# The longest run_command runs a command. run_python is bounded by Platinum's run-code call.
MAX_COMMAND_TIMEOUT_S = 180
MAX_CODE_TIMEOUT_S = 85

# A sandbox that run_command or run_python creates for one call is deleted at the end of
# the call. Its lifetime is a safety net in case that delete never runs.
EPHEMERAL_TTL_SECONDS = 600

# Output returned to Dify per stream. A longer stream keeps its last bytes.
MAX_OUTPUT_BYTES = 64 * 1024

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


def api_url(credentials: dict[str, Any]) -> str:
    """The API base URL: the configured one, else the hosted Platinum API.

    The API key is sent to this URL, so it must be HTTPS (plain HTTP only for a local
    development server on this machine) and carry nothing but scheme, host, port and path.
    """
    raw = str(credentials.get("base_url") or "").strip().rstrip("/")
    if not raw:
        return DEFAULT_API_URL
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        parts.port  # noqa: B018 - raises ValueError for an invalid port
    except ValueError as e:
        raise ValueError(f"Base URL is not a valid URL: {e}") from e
    if not host:
        raise ValueError("Base URL must be a full URL, for example https://api.platinum.dev")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("Base URL must not contain a user name, password, query or fragment")
    if parts.scheme == "https" or (parts.scheme == "http" and host in _LOOPBACK_HOSTS):
        return raw
    raise ValueError("Base URL must start with https:// (http:// is allowed only for localhost)")


@contextlib.contextmanager
def platinum_client(credentials: dict[str, Any]) -> Iterator[Platinum]:
    """A Platinum API client for the plugin's credentials, closed when the block ends."""
    token = str(credentials.get("api_key") or "").strip()
    if not token:
        raise ValueError("The Platinum API key is missing. Authorize the plugin with an API key.")
    client = Platinum(token=token, api_url=api_url(credentials), timeout=REQUEST_TIMEOUT_S)
    try:
        yield client
    finally:
        client.close()


def describe_error(e: PlatinumError) -> str:
    """A message for a failed API call. It never contains the API key."""
    if isinstance(e, AuthenticationError):
        return "Platinum rejected the API key (401). Check the key in the plugin's authorization."
    if isinstance(e, ForbiddenError):
        return (
            f"The API key is not allowed to do this (403 {e.code}): {e}. The plugin needs a key "
            "with the sandboxes:write scope, and browsers:write for the browser tools."
        )
    if isinstance(e, RateLimitError):
        wait = f" Retry in {e.retry_after_seconds} s." if e.retry_after_seconds else ""
        return f"Platinum rate-limited the request (429).{wait}"
    if isinstance(e, PlatinumTimeoutError):
        return f"The Platinum API did not answer in time: {e}"
    return f"Platinum API error ({e.status or 'client'} {e.code or 'error'}): {e}"


@contextlib.contextmanager
def api_errors() -> Iterator[None]:
    """Turn a failed API call into a ValueError with a readable message."""
    try:
        yield
    except PlatinumError as e:
        raise ValueError(describe_error(e)) from e


def to_int(value: Any, name: str, *, default: int, minimum: int, maximum: int) -> int:
    """A whole number from a tool parameter (Dify sends numbers as floats)."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a whole number, got {value!r}")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ValueError(f"{name} must be a whole number, got {value!r}") from None
    if not isinstance(value, (int, float)) or (isinstance(value, float) and not value.is_integer()):
        raise ValueError(f"{name} must be a whole number, got {value!r}")
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}, got {number}")
    return number


def to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def optional_text(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def require_id(value: Any, name: str) -> str:
    """A sandbox or browser id: letters, digits, '_' and '-' only."""
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{name} is required")
    if not _ID_RE.fullmatch(text):
        raise ValueError(f"{name} must contain only letters, digits, '_' or '-' (got {text[:80]!r})")
    return text


def require_path(value: Any) -> str:
    """A file path in the sandbox. A relative path is resolved against / by Platinum."""
    path = str(value or "").strip()
    if not path:
        raise ValueError("path is required")
    if "\x00" in path:
        raise ValueError("path must not contain a NUL character")
    return path


def parse_env(raw: Any) -> dict[str, str] | None:
    """Environment variables from a JSON object string, e.g. {"DEBUG": "1"}."""
    if raw in (None, ""):
        return None
    if isinstance(raw, dict):
        parsed: Any = raw
    else:
        try:
            parsed = json.loads(str(raw))
        except ValueError as e:
            raise ValueError(f"env_vars must be a JSON object, for example {{\"DEBUG\": \"1\"}}: {e}") from e
    if not isinstance(parsed, dict):
        raise ValueError("env_vars must be a JSON object, for example {\"DEBUG\": \"1\"}")
    env: dict[str, str] = {}
    for key, val in parsed.items():
        if not _ENV_NAME_RE.fullmatch(str(key)):
            raise ValueError(f"env_vars: {str(key)[:80]!r} is not a valid variable name")
        env[str(key)] = "" if val is None else str(val)
    return env


def tail(text: str | None, limit: int = MAX_OUTPUT_BYTES) -> tuple[str, bool]:
    """The last `limit` bytes of `text` (UTF-8), and whether anything was cut."""
    text = text or ""
    data = text.encode("utf-8", errors="replace")
    if len(data) <= limit:
        return text, False
    return data[-limit:].decode("utf-8", errors="ignore"), True


def ensure_running(sbx: Sandbox, state: str | None) -> None:
    """Start a stopped (or paused) or archived sandbox; refuse one that is gone."""
    if state in (None, "running"):
        return
    if state in ("stopped", "paused", "archived", "stopping", "archiving"):
        sbx.start(wait_for_running=True, wait_timeout_ms=CREATE_WAIT_MS)
    elif state in ("deleted", "deleting", "failed", "error"):
        raise ValueError(f"Sandbox {sbx.id} is {state} and cannot run anything.")
    else:
        sbx.wait_running(timeout=CREATE_WAIT_MS / 1000)


def connect(client: Platinum, sandbox_id: str) -> Sandbox:
    """A handle on an existing sandbox, started if it was stopped."""
    try:
        # connect() reads the sandbox and pins the handle to the API host of its region.
        sbx = client.sandboxes.connect(sandbox_id)
        state = sbx.refresh().get("state")
    except NotFoundError as e:
        raise ValueError(f"Sandbox {sandbox_id} was not found (it may have been deleted or expired).") from e
    try:
        ensure_running(sbx, state)
    except ConflictError as e:
        raise ValueError(f"Sandbox {sandbox_id} could not be started: {e}") from e
    return sbx


@contextlib.contextmanager
def sandbox_for(client: Platinum, sandbox_id: Any) -> Iterator[tuple[Sandbox, bool]]:
    """The sandbox a run happens in, and whether it was created for this call.

    With an id, the existing sandbox. Without one, a new sandbox from the default template
    that is deleted when the block ends (and by its lifetime if that delete fails).
    """
    if optional_text(sandbox_id):
        yield connect(client, require_id(sandbox_id, "sandbox_id")), False
        return
    sbx = client.sandboxes.create(
        ttl_seconds=EPHEMERAL_TTL_SECONDS,
        metadata={**CREATED_BY, "ephemeral": "true"},
        wait_for_running=True,
        wait_timeout_ms=EPHEMERAL_CREATE_WAIT_MS,
    )
    try:
        yield sbx, True
    finally:
        with contextlib.suppress(PlatinumError):
            sbx.delete()


def sandbox_summary(row: dict[str, Any]) -> dict[str, Any]:
    """The fields of a sandbox record a workflow needs."""
    return {
        "id": row.get("id"),
        "name": row.get("name"),
        "state": row.get("state"),
        "template": row.get("templateName") or row.get("template"),
        "region": row.get("region"),
        "cpu": row.get("cpu"),
        "ram_mb": row.get("ramMb"),
        "created_at": row.get("createdAt") or row.get("created_at"),
        "expires_at": row.get("expires_at"),
    }
