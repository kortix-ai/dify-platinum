## Platinum

**Author:** kortix-ai · **Version:** 0.0.1 · **Type:** tool · **Source:** https://github.com/kortix-ai/dify-platinum

### Description

Run code from Dify agents and workflows in [Platinum](https://www.platinum.dev) sandboxes. A Platinum sandbox is an isolated Linux microVM (Cloud Hypervisor on KVM), so commands and code never run on the Dify host. The plugin creates sandboxes, runs shell commands and Python code in them, writes and reads their files, and starts cloud Chromium browsers that you drive over the Chrome DevTools Protocol (CDP).

### Tools

| Tool | Inputs | Returns |
| --- | --- | --- |
| `create_sandbox` | `template` (default `pt-base`), `name`, `ttl_minutes` (1 to 1440, default 60), `region` (all optional) | `sandbox_id`, `state`, `template`, `region`, `cpu`, `ram_mb`, `created_at`, `expires_at` |
| `run_command` | `command` (required), `sandbox_id`, `cwd`, `env_vars` (JSON object), `timeout_seconds` (1 to 180, default 60) | `exit_code`, `stdout`, `stderr`, `timed_out`, `output_truncated`, `duration_ms`, `sandbox_id`, `temporary_sandbox` |
| `run_python` | `code` (required), `sandbox_id`, `timeout_seconds` (1 to 85, default 60) | the same fields as `run_command` |
| `write_file` | `sandbox_id`, `path`, `content` (all required) | `path`, `size_bytes` |
| `read_file` | `sandbox_id`, `path` (both required) | the text (`content`), or a Dify file for binary content such as a PNG |
| `list_sandboxes` | `state` (`any`, `running`, `stopped`, `archived`), `limit` (1 to 200, default 20) | `sandboxes` (`id`, `name`, `state`, `template`, `region`, `expires_at`, ...), `count`, `total`, `has_more` |
| `delete_sandbox` | `sandbox_id` (required) | `deleted` |
| `create_browser` | `name`, `start_url`, `max_duration_minutes` (1 to 1440, default 30), `headful` (all optional) | `browser_id`, `cdp_url`, `cdp_url_expires_at`, `live_view_url`, `live_view_expires_at`, `expires_at`, `region` |
| `delete_browser` | `browser_id` (required) | `status` |

Every tool returns a JSON message (the fields above) and a short text message for the model.

### Setup

1. Sign up at [platinum.dev](https://www.platinum.dev) and open the **API Keys** tab of the [dashboard](https://www.platinum.dev/dashboard#apikeys).
2. Create an API key. A key scoped to `sandboxes:write` and `browsers:write` is enough for every tool; `sandboxes:write` alone is enough without the browser tools.
3. In Dify, install the **Platinum** plugin from the Marketplace, open it under **Tools** and click **Authorize**.
4. Enter the credentials:

| Credential | Required | Meaning |
| --- | --- | --- |
| API Key | yes | Your Platinum API key (`pt_live_...`). Dify stores it as a secret. |
| Base URL | no | The Platinum API to call. Leave empty for the hosted API, `https://api.platinum.dev`. It must be an `https://` URL. |

Dify checks the key by listing one sandbox when you save it. Nothing is created.

### Connection requirements

The plugin makes outbound HTTPS requests to `api.platinum.dev` and, for organizations that run in several regions, to the regional API hosts under `*.api.platinum.dev`. Allow these hosts if your Dify plugin daemon runs behind an egress proxy or firewall. With a custom Base URL it calls that host instead.

### Usage

**One-off code in an agent.** Add `run_python` and `run_command` to an Agent app. Without a `sandbox_id`, each call creates a temporary sandbox from the default template (`pt-base`: Debian with Python 3, running as root), runs the code and deletes the sandbox before the tool returns. A temporary sandbox also has a 10-minute lifetime, so it is deleted even if that last step fails.

**A working sandbox across steps.** In a workflow or agent:

1. `create_sandbox` returns a `sandbox_id`.
2. `write_file` puts a script or data into it, for example `/root/work/data.csv`.
3. `run_command` installs packages and runs programs, for example `pip install pandas && python3 /root/work/report.py`, with `cwd` and `env_vars` when needed.
4. `read_file` brings results back: text as text, a chart such as `/root/work/chart.png` as a Dify file.
5. `delete_sandbox` removes it. If you skip this step, Platinum deletes it when its `ttl_minutes` run out.

Files and installed packages persist in the sandbox between calls. Python variables do not: each `run_python` call starts a new interpreter.

**A cloud browser.** `create_browser` starts a Chromium and returns `cdp_url` and `live_view_url`. Connect any CDP client to `cdp_url`, for example Playwright in a sandbox:

1. `run_command` (timeout 180): `apt-get update && apt-get install -y libatomic1 && pip install playwright`. Connecting over CDP needs no local browser; `libatomic1` is a library Playwright's driver needs that `pt-base` lacks.
2. `run_python` in the same sandbox:

```python
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp("<cdp_url>")
    page = browser.contexts[0].pages[0]
    page.goto("https://example.com")
    print(page.title())
```

Open `live_view_url` to watch the browser. The link only lets you watch: it cannot click, type or navigate. Call `delete_browser` when you are done; otherwise the browser is deleted after `max_duration_minutes`.

### Limits

| Limit | Value |
| --- | --- |
| `run_command` timeout | 1 to 180 s, default 60. The sandbox kills the command at the deadline and the tool returns the output so far with `timed_out: true`. |
| `run_python` timeout | 1 to 85 s, default 60. For longer jobs, write a script with `write_file` and start it with `run_command`. |
| Output per stream | The last 64 KiB of stdout and of stderr. `output_truncated: true` says when more was written. |
| `write_file` | Up to 10 MiB of UTF-8 text. Missing parent directories are created. |
| `read_file` | Files up to 10 MiB. Text is returned up to its first 1 MiB. |
| Sandbox lifetime | `ttl_minutes`, 1 to 1440 (24 h), default 60. The sandbox is deleted at that time, whatever it is doing. |
| Browser lifetime | `max_duration_minutes`, 1 to 1440, default 30. The browser is deleted at that time. |
| Paths | A relative path, and a command without `cwd`, start from `/`. Use absolute paths such as `/root/work/file.txt`. |

Sandboxes and browsers are billed by Platinum for the time they run. See [pricing](https://www.platinum.dev/pricing).

### Security

- Code and commands run inside the Platinum microVM, never on the Dify host. A sandbox runs as `root` inside its own VM and can reach the internet.
- The API key is sent only to the configured Platinum API, in the `Authorization` header. It never appears in tool output or error messages.
- `cdp_url` gives full control of the browser, including its cookies. It appears in the tool output, and from there in Dify's logs and conversation history. Treat it like a password, and delete the browser when you are done.
- Use a scoped API key (`sandboxes:write`, `browsers:write`) rather than a full-access key.

### Privacy

The plugin sends the commands, code, file contents and options you give it to the Platinum API, and returns the results to Dify. It stores and logs nothing itself. See [PRIVACY.md](PRIVACY.md) for the full list and the [Platinum privacy policy](https://www.platinum.dev/privacy).

### Development

Run the plugin against a Dify workspace with remote debugging: copy `.env.example` to `.env`, fill in the debugging host and key from **Plugins > Debugging**, then `pip install -r requirements.txt` and `python -m main`.

`tests/live_tools.py` in the source repository invokes every tool against a real Platinum API and deletes what it creates. Its header says how to pass the API key.

### Support

- Source and issues: https://github.com/kortix-ai/dify-platinum
- Platinum documentation: https://www.platinum.dev/docs
- Contact: hello@platinum.dev

License: MIT.
