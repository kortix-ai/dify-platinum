## Privacy Policy for the Platinum Dify Plugin

This plugin connects Dify to the Platinum API (`https://api.platinum.dev`, its regional hosts under `*.api.platinum.dev`, or the Base URL you configure). It sends data to Platinum only when one of its tools runs or when Dify checks the credentials. It sends data to no other party.

### Data sent to the Platinum API

| When | What is sent |
| --- | --- |
| Every request | Your Platinum API key, in the `Authorization` header. |
| Credential check | A request to list one sandbox. |
| `create_sandbox` | The template, name, lifetime and region you give, and the fixed tag `created_by: dify-plugin`. |
| `run_command` | The command, working directory, environment variables and timeout. Without a `sandbox_id`, also a request to create a temporary sandbox (tagged `created_by: dify-plugin`, `ephemeral: true`) and one to delete it. |
| `run_python` | The Python code and timeout, plus the temporary-sandbox requests above when no `sandbox_id` is given. |
| `write_file` | The sandbox id, the file path and the file content. |
| `read_file` | The sandbox id and the file path. |
| `list_sandboxes` | The state filter and the limit. |
| `delete_sandbox`, `delete_browser` | The sandbox or browser id. |
| `create_browser` | The name, start URL, maximum duration and headful setting, the fixed tag `created_by: dify-plugin`, and a request for a view-only live link. |

Before running in an existing sandbox, the plugin also reads that sandbox's record and, if it is stopped, asks Platinum to start it.

### Data returned to Dify

Command and code output (stdout, stderr, exit code), file contents you read, sandbox and browser ids, states and timestamps, and for browsers the CDP URL and the live view URL. These become part of your Dify app's output, logs and conversation history. The CDP URL grants full control of the browser: treat it as a secret.

### Data the plugin stores or logs

None. The plugin keeps no data between tool calls, writes no logs of its own, and sends no analytics or telemetry. Dify stores the API key you enter in its credential storage.

### Data processed by Platinum

Platinum runs your commands and code and stores your sandbox's files for the sandbox's lifetime. Sandboxes and browsers created by this plugin are deleted when their lifetime ends or when you delete them. Platinum processes this data under the [Platinum privacy policy](https://www.platinum.dev/privacy) and [terms](https://www.platinum.dev/terms).

Code you run in a sandbox and pages a browser opens can contact other services on the internet. That traffic is decided by what you run, not by the plugin.

### Contact

Questions about data handling: hello@platinum.dev.
