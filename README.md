# Colab-mcp

An MCP server for bridging your local agent to a Colab session in the browser.

# Supported Clients
This MCP server requires client support for `notifications/tools/list_changed` and for the client to be running locally on your device. 

Popular clients that fit these criteria include:
- Gemini CLI
- Claude Code
- Windsurf


# Setup

- Install `uv` (`pip install uv`)
- Configure for usage (eg for mcp.json style services):

```
...
  "mcpServers": {
    "colab-mcp": {
      "command": "uvx",
      "args": ["git+https://github.com/googlecolab/colab-mcp"],
      "timeout": 30000
    }
  }
...
```

(If you have a non-standard default package index (**Googlers**), you may also need to add `--index https://pypi.org/simple`)

## Troubleshooting

- **Only `open_colab_browser_connection` is listed.** This is expected until a Colab tab
  pairs. The notebook tools (`add_code_cell`, `add_text_cell`, `delete_cell`, `get_cells`,
  `move_cell`, `run_code_cell`, `update_cell`) appear after pairing and are announced with
  `notifications/tools/list_changed`. If your client does not re-read the tool list, restart
  the MCP server or start a new agent session after pairing.
- **Use a notebook you already own.** Instead of the scratch notebook, open your notebook in
  Colab, choose `Tools` > `Command palette` > `Connect to a local Colab MCP server`, and paste
  the proxy token the server shows.
- **The tool returned `false`.** No tab paired within 60 seconds. The server stays ready, so
  click Connect in the tab and call `open_colab_browser_connection` again. If no browser
  opened, check the server log (see `--log`): it names the browser Python chose and, on Linux,
  which desktop variables (`DISPLAY`, `WAYLAND_DISPLAY`, ...) are missing.
- **After you change the runtime type** (for example to a GPU), the tab drops its connection.
  Call `open_colab_browser_connection` again.
- **Claude Code.** Register the server with `claude mcp add`, not in `settings.json`.
- **Update check.** The server turns off fastmcp's PyPI version check by default (it fails
  behind a SOCKS proxy). Set `FASTMCP_CHECK_FOR_UPDATES` yourself to override.

# Issues & Discussions

We are using GitHub [discussions](https://github.com/googlecolab/colab-mcp/discussions) as the
place for issue discussion and feature requests. As discussions mature into action items, we
will add those items as issues. This helps us ensure that issues in the issue tracker are
well-understood, deduplicated, and actionable. For these reasons, **please do <u>NOT</u> open
issues directly.** 

# Contributing 
We unfortunately don't have the bandwidth to support review of external contributions, and we 
don't want user PRs to languish, so we aren't accepting any external contributions right now.

If you have a great idea or pain point, we would love to hear about it on our 
[discussions](https://github.com/googlecolab/colab-mcp/discussions) page - the preferred place 
for issue discussion and feature requests.

# Internal - For Colab Developers

### Prerequisites

- `uv` is required (`pip install uv`)
- Configure git hooks to run repo presubmits

```shell
git config core.hooksPath .githooks
```

### Gemini CLI setup

```
...
  "mcpServers": {
    "colab-mcp": {
      "command": "uv",
      "args": ["run", "colab-mcp"],
      "cwd": "/path/to/github/colab-mcp",
      "timeout": 30000
    }
  }
...
```
