from dify_plugin import DifyPluginEnv, Plugin

# A tool call may create a sandbox (up to 60 s), run a command in it (up to 180 s) and delete
# it, so keep the default 300 s request budget.
plugin = Plugin(DifyPluginEnv(MAX_REQUEST_TIMEOUT=300))

if __name__ == "__main__":
    plugin.run()
