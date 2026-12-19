# Colab-mcp

An MCP server for bridging your local agent to a Colab session in the browser.

# About this fork

This is a fork of [googlecolab/colab-mcp](https://github.com/googlecolab/colab-mcp), based on upstream commit
`b9ab389`. It is not affiliated with Google. Upstream does not accept outside contributions, so these changes
are carried here. Nothing was sent upstream as a pull request.

To use the fork, pin it to a commit instead of the upstream URL:

```
"args": ["git+https://github.com/kairin/000-444-colab-mcp@1ec3b22ec2c3cbdeda469559cad7160be69d2d20"]
```

## What changed from upstream

| Change | Why | Fork PR and issue | Upstream issue |
|---|---|---|---|
| Works with fastmcp 2.14 to 4.x and mcp 2 (`fastmcp>=2.14.5,<5`). Upstream pins `fastmcp==2.14.5`. | Upstream fails to import on fastmcp 4. Two more bugs showed up on fastmcp 3/4: unawaited `get_state`/`set_state` (on fastmcp 3 the connect tool then returned before opening a browser, so no pairing link was built at all), and no `Context.send_tool_list_changed`. Upstream's own 26 stub tests still pass on fastmcp 3.4.16 while a real client fails. | PR #1, issue #7 | related to #73 |
| The server log says why the connect tool returned `false`: whether a browser launched, which one, and on Linux which desktop variables are missing. Names only, never the token, URL or values. | A bare `false` had several causes (no browser could start, no tab paired within 60 s, a dead start task, a refused connection) and the log said nothing. The log now separates the first two; the others are not logged. | PR #2, issue #6 | #46, #110 |
| A pairing timeout no longer stops the shared start task (`asyncio.shield`). | After 60 s without a Connect click, later pairings were rejected until the server restarted. | PR #10, issue #3 | #121, #122 |
| `FASTMCP_CHECK_FOR_UPDATES` defaults to `off`. A value you set wins. | fastmcp's startup PyPI check raises under a SOCKS proxy without `socksio`. Reproduced on upstream with fastmcp 2.14.5 and no `socksio`; with `socksio` installed the crash does not occur. Valid values are `stable`, `prerelease` and `off`. | PR #10, issue #4 | #124 |
| If `localhost` binds a different port per address family, the server rebinds on `127.0.0.1`. | Only one port is advertised, so a client on the other address could not connect. Preventive and stub-tested only. | PR #10, issue #5 | #123 |
| Optional `--release-on-exit` (or `COLAB_MCP_RELEASE_ON_EXIT=1`), **off by default**: when the server exits it asks the connected tab to release its Colab runtime. | A disconnect can leave the runtime assigned and using compute units. A disconnect is not always the end of the work, so it is opt-in. It ends all work in that notebook's runtime. | PR #13 | related to #74 |
| Optional `--release-after-idle <minutes>` (or `COLAB_MCP_RELEASE_AFTER_IDLE`), **off by default**: releases the Colab runtime after that many minutes with no tool call, counted from the last `run_code_cell`. | `--release-on-exit` does not help when an agent runs a cell and then stays open: the runtime keeps billing. It ends background work in the runtime, so do not use it for those jobs. | PR #16 | related to #74 |
| README troubleshooting section. | Tools that appear only after pairing, connecting an existing notebook, runtime changes. | PR #10, issue #8 | #50, #71, #83, #75 |

Not changed: authorization, the origin check, the token, and the loopback-only binding. The tools and their names
are the same as upstream.

## How it was tested

- 39 unit tests pass on fastmcp 2.14.5, 2.14.7, 3.4.16 and 4.2.10 (upstream's 26 plus 13 added by the changes above).
- Live: with a real Firefox tab on fastmcp 4.2.10, the server paired, then added, updated, moved, ran (`print(1+1)` gave `2`) and deleted cells.
- The timeout fix has a control. With the real server classes and a stand-in Colab tab, the old code leaves the start task dead and rejects a late pairing; the fixed code accepts it.
- Start-up at the merge commit `1ec3b22`, checked through each agent client without changing its own config
  (before any tab pairs, so only the connect tool is expected):
  Claude Code and Codex ran a real headless prompt and reported `open_colab_browser_connection`; Gemini CLI, pi and
  hermes connected to the server through their own MCP layer, but their model step was not run (no API key set
  for headless use); agy has no per-run MCP option, so only the shared launch line was run for it.
- `pip-audit` on the lock file reports no known vulnerabilities. `bandit` reports one false positive.

## Known limits

- The dual-stack rebind has not run on a dual-stack host (for example Windows). After a rebind only `127.0.0.1` listens, and the pairing link carries no host, so a browser that tries `::1` first relies on falling back to IPv4; that was not tested.
- If the first bind fails, the error propagates with no fallback. If the rebind fails, `_server` still points at the closed first server and the port stays 0.
- The default host is the string `localhost`, which resolves to loopback addresses. On the test host it listened on `127.0.0.1` only (checked with `ss`). Other hosts may also listen on `::1`.
- At log level DEBUG the `websockets` library logs the request line and the `Authorization` header, including the pairing token. The default level is INFO and logs neither. This is not new to the fork.
- The token comparison is not constant-time and the token is held in fastmcp's in-memory state store for up to 24 hours on fastmcp 3/4. Both come from upstream's design.
- Of the six agent clients, only Claude Code was run live through a Colab tab.
- Both release options act through the connected Colab tab. If the tab closes or its connection drops, they cannot release the runtime (seen with Pi in `docs/EVIDENCE.md`). Check `colab usage`.
- `--release-on-exit` runs when the client closes the connection and on `SIGTERM` and `SIGINT` (not on Windows, for signals). It cannot run on `SIGKILL`. "Sent" does not prove the runtime is gone (check with `colab usage`).
- Not planned, because they are new features or belong to other projects: stop and restart tools for the runtime,
  file upload, several parallel sessions (upstream #74, #105), and MCP spec 2026-07-28 `server/discover`
  conformance (upstream #103).

The per-issue evidence (cause, change, commands, results and limits) is in [docs/EVIDENCE.md](docs/EVIDENCE.md).

The full triage of upstream's issues is in [issue #9](https://github.com/kairin/000-444-colab-mcp/issues/9).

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
