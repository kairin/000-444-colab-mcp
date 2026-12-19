# Evidence: what this fork fixes, how, and how it was checked

This file backs the claims in the README. It lists each upstream issue we looked at, the cause, the change, and the checks that were run. Checks were run on 2026-12-19 on commit `1ec3b22` (fork `main` plus only README text changes after it), by separate agent sessions plus one human-assisted live run. Raw result files are not published; every command needed to repeat a check is given below.

"Upstream" means `googlecolab/colab-mcp` at commit `b9ab389`. A check is **VERIFIED** only if it ran and showed the stated result. Limits are listed with each issue and at the end.

## Summary

| Fork issue | Upstream | Fixed? | Strongest proof | Main limit |
|---|---|---|---|---|
| [#3](https://github.com/kairin/000-444-colab-mcp/issues/3) timeout kills the start task | #121, #122 | Yes | Live Colab tab: first call timed out at 60 s, a later pairing was accepted | Only one live run, on Linux |
| [#4](https://github.com/kairin/000-444-colab-mcp/issues/4) SOCKS proxy breaks the update check | #124 | Yes (for the missing `socksio` case) | Real entry point: upstream exits 1, fork exits 0, same environment | No real SOCKS proxy |
| [#5](https://github.com/kairin/000-444-colab-mcp/issues/5) dual-stack, two ports | #123 | Preventive | Real sockets with a simulated resolver | Never seen naturally; Windows untested |
| [#6](https://github.com/kairin/000-444-colab-mcp/issues/6) bare `false` | #46, #110 | Partly (diagnostics, not the cause) | Real server, real client, real log | Does not address #46's own symptom |
| [#7](https://github.com/kairin/000-444-colab-mcp/issues/7) fastmcp 3/4 | #73 (related) | Yes | 39 tests on four fastmcp versions; a real client on 3.4.16 and 4.2.10 | The fakeredis part of #73 was not seen |
| [#8](https://github.com/kairin/000-444-colab-mcp/issues/8) tools invisible before pairing | #50, #71, #83, #75 | Documentation only | None (not a code change) | Not tested |
| Opt-in `--release-on-exit` | related to #74 (runtime stop) | New, off by default | Live: 1 active assignment while connected, 0 after the client disconnected (4.6 s) | Runs only when the server exits normally |
| Opt-in `--release-after-idle` | related to #74 (runtime stop) | New, off by default | Live: 1 assignment, a 40 s cell not released while running, then 0 assignments 30.5 s after the last call with the client still connected | Background work counts as idle |

## #3 Timeout cancels the start task (upstream #121, #122)

- **Cause.** `await_proxy_connection` passed the start task through `asyncio.wait_for(gather(...))`. When the 60 s wait timed out, `wait_for` cancelled the gather and with it the shared start task. Every later pairing was refused until the server restarted.
- **Change.** `asyncio.shield(self._start_task)` in `src/colab_mcp/session.py` (PR #10).
- **Unit tests.** `TestAwaitProxyConnectionTimeout` (3 tests): 3 pass on the fork, 3 fail on upstream. They fail for the right reason: the start task is cancelled.
- **End to end, no Colab.** The real server classes with the timeout patched to 2 s, and a real local websocket client that answers MCP `initialize` and `tools/list`: the fork accepts a pairing made after the timeout; upstream does not.
- **Live.** On the pinned commit, started through `uvx` as the agents start it: the first `open_colab_browser_connection` call returned `false` after 60.2 s. A pairing opened after that was accepted (`true`), and the cell checks below then passed.
- **Limits.** One live run. The timeout fix itself was not run on Windows or macOS.

## #4 SOCKS proxy and the update check (upstream #124)

- **Cause.** fastmcp checks PyPI for updates at start. With a SOCKS proxy in the environment and no `socksio` package, that check raises `ImportError`.
- **Change.** `FASTMCP_CHECK_FOR_UPDATES` defaults to `off` in `src/colab_mcp/__init__.py`, set with `os.environ.setdefault` so a user's value wins (PR #10).
- **Tests.** `TestUpdateCheckDisabled` (2 tests). They pass.
- **Real entry point.** `ALL_PROXY=socks5://127.0.0.1:9`, a fresh `FASTMCP_HOME`, no `socksio`: upstream on fastmcp 2.14.5 exits 1 with "Using SOCKS proxy, but the 'socksio' package is not installed"; the fork exits 0 and starts. With `socksio` installed neither crashes, so the default only guards the no-`socksio` case.
- **A user's value still wins.** With `FASTMCP_CHECK_FOR_UPDATES=stable` the fork runs the check again and hits the same error. Valid values are `stable`, `prerelease` and `off`; `true` and `on` make fastmcp fail at start.
- **Limits.** No working SOCKS proxy was used.

## #5 Dual-stack `localhost` (upstream #123)

- **Cause (reported).** If `localhost` resolves to two addresses and each gets its own port, only one port is advertised.
- **Change.** If the server has more than one port, it closes and rebinds on `127.0.0.1` (PR #10).
- **Tests.** `test_matching_ports_are_kept` and `test_mismatched_dual_stack_ports_fall_back_to_ipv4` (stub sockets) pass. With real sockets and a simulated dual-stack resolver the rebind works and the advertised port equals the port that is listening on `127.0.0.1`.
- **Real host.** `ss` shows one listener on `127.0.0.1` and none on `::1`; a websocket handshake with the token succeeds.
- **Limits.** The mismatch has never been produced naturally here. Windows was not tested. If the first bind fails, the error is raised with no fallback. If the rebind fails, `_server` still points at the closed first server and the port stays 0. After a rebind only `127.0.0.1` listens, and the pairing link has no host, so a browser that tries `::1` first needs to fall back to IPv4 (not tested). This issue stays open for that reason.

## #6 Bare `false` from the connect tool (upstream #46, #110)

- **Cause.** The tool returns `false` from one place, but several things lead there: no browser could start, no tab paired within 60 s, a dead start task, a refused connection, and on fastmcp 3 an unawaited coroutine. Upstream logged none of this.
- **Change.** The server logs whether `webbrowser.open_new` reported a launch, which browser, and on Linux which desktop variables are set or missing (names only). It never logs the token, the URL or any value (PR #2).
- **Tests.** `TestBrowserLaunchLogging` (3 tests).
- **Real run.** A real server started with a failing launcher and driven by a real MCP client wrote a WARNING line with the launch result, the browser and the missing variable names. The whole log file contains no token, no URL and no variable value at the default INFO level. In the live run the log shows `webbrowser.open_new returned True`, the launcher and the variable names.
- **Limits.** At log level DEBUG the `websockets` library logs the request line and the `Authorization` header, including the token. The default is INFO and this is not new to the fork. The log separates "no browser" from "no tab paired"; it does not report the other causes, and it does not explain the symptom in #46.

## #7 fastmcp 3 and 4 (related to upstream #73)

- **Cause.** Upstream pins `fastmcp==2.14.5` and fails to import on fastmcp 4. On fastmcp 3, `get_state` and `set_state` are coroutines; upstream did not await them, so the connect tool returned before it opened a browser and built no pairing link. `send_tool_list_changed` also does not exist on 3/4.
- **Change.** `fastmcp>=2.14.5,<5`, awaiting the state calls, and a notification fallback (PR #1).
- **Tests.** The suite is 39 tests (26 from upstream and 13 added) and passes on fastmcp 2.14.5, 2.14.7, 3.4.16 and 4.2.10 with none skipped. Running one test file alone gives fewer (`session_test.py` 26, `websocket_server_test.py` 13).
- **Real client.** On fastmcp 3.4.16 and 4.2.10 the fork builds a pairing link with a 22-character token and a numeric port. Upstream on 3.4.16 builds no link and opens no browser, then returns `false` after 60 s. Upstream's own 26 stub tests still pass on 3.4.16 while the real client fails.
- **Limits.** The fakeredis import problem in #73 was not seen.

## #8 Tools invisible until pairing

Documentation only (a README troubleshooting section). No test covers it.

## Opt-in release of the runtime on exit (`--release-on-exit`)

- **Why.** When an agent disconnects, the Colab runtime can stay assigned and keep using compute units. A disconnect is not always the end of the work (a crash, a restart, or an agent finishing its turn while a long job runs), so this is **off by default**. Turn it on with `--release-on-exit` or `COLAB_MCP_RELEASE_ON_EXIT=1`.
- **Change.** When the server exits and a tab is connected, it adds a temporary cell running `runtime.unassign()`, runs it, and deletes the cell. Failures are logged by error type only and never stop the normal clean-up. Files: `session.py` (`release_runtime`) and `__init__.py` (`shutdown`, `release_on_exit_enabled`).
- **Unit tests.** 24 new tests; the suite is 63 and passes on fastmcp 2.14.5, 3.4.16 and 4.2.10. With the source change removed and the tests kept, 22 fail. Covered: off by default, the flag, the environment variable (on and off values), no tab connected, the command order, a failing run, a hanging run (times out), a missing cell id, and that clean-up still runs.
- **Live.** Real Colab tab, `colab usage` as the outside view. Before: 0 active assignments. After a real cell ran: 1 assignment at 0.08/hr. The test client then disconnected with no manual release: 0 assignments at 0.00/hr 4.6 s later, and the server log has the line `release-on-exit: sent the runtime release command`. The logs contain no token.
- **Limits.**
  - It runs when the client closes the connection, and on `SIGTERM` and `SIGINT` (Ctrl-C). It cannot run on `SIGKILL`, which no program can catch. On Windows the signal handlers are not available, so only the connection-close case applies.
  - Probe with no Colab and no tab (the server logs a `release-on-exit` line from its shutdown path): connection close, `SIGINT` and `SIGTERM` all ran the shutdown path and the process exited at once; `SIGKILL` did not. Before the signal handlers were added, `SIGTERM` ended the process with no shutdown, and `SIGINT` hung until stdin closed. Cancelling the main task did not work, because the stdio server reads stdin in a thread that cannot be interrupted, so the handler runs the shutdown itself and exits.
  - Live `SIGTERM` run on commit `5280b7c` (real Colab tab, `colab usage` as the outside view): 0 active assignments before; 1 (0.08/hr) after a real cell ran; `SIGTERM` sent to the server process; 0 (0.00/hr) 3.6 s later, with no manual release (the test's fallback release was not used). The log has `release-on-exit: sent the runtime release command` and no token. `SIGINT` was probed without a tab only; `SIGKILL` cannot be handled.
  - It releases the runtime of the whole notebook tab, which also ends any other work running in that notebook.
  - "Sent" does not prove the runtime is gone; `colab usage` is how to check.
  - A client that keeps the server process alive after it closes the session delays the release. A first live attempt showed this: fastmcp's stdio client keeps the server running by default, and the release only ran when the test process itself ended, about 100 s later. The result above used `keep_alive=False`, which is what closing a normal agent connection does.
  - Only the direct-exit case was tested live, on one client library.

## Opt-in idle release (`--release-after-idle MINUTES`)

- **Why.** `--release-on-exit` runs only when the server shuts down. An agent that runs a cell and then stays open leaves the runtime assigned and billing (seen with a Pi session: 1 assignment at 0.08/hr until released by hand). **Off by default.** Turn it on with `--release-after-idle <minutes>` or `COLAB_MCP_RELEASE_AFTER_IDLE=<minutes>`.
- **Change.** `IdleReleaser` and `IdleActivityMiddleware` in `session.py`. The timer arms when a `run_code_cell` call starts (the only tool that uses compute) and is held off while any tool call is in flight. After the limit with no tool call it reuses the same release as `--release-on-exit`, then disarms until the next `run_code_cell`. A bad value (not a number, zero, negative) leaves the option off and logs a warning.
- **Unit tests.** 18 new tests; the suite is 81. Covered: not armed before a cell runs; releases after idle; held off while a call is in flight; activity resets the timer; disarms after a release and re-arms on the next cell; the loop survives a failed release; calls are counted even when they fail; the flag, the environment variable, their precedence and bad values; the log names its real cause. With the source change removed, the new tests fail. The earlier 79 passed on fastmcp 2.14.5 and 3.4.16 as well.
- **Live** (real Colab tab, client kept connected the whole time, `--release-after-idle 0.5` = 30 s, `colab usage` as the outside view). 0 assignments before. After `print(1+1)`: 1. A 40 s cell (longer than the limit) was **not** released while it ran: 1 assignment right after it returned. The server then released on its own: 0 assignments at 0.00/hr 30.5 s after the last call. The log has `release-after-idle: no Colab tool call for 30 s, releasing the runtime`. No token in the logs. The test's manual fallback release was not needed.
- **Limits.**
  - Work the runtime keeps doing after a cell returns (a background thread or process) is invisible to the server, so it counts as idle and is ended by the release. Do not use this option for background jobs.
  - It releases the runtime of the whole notebook.
  - It counts only tool calls made through this server. A person running cells by hand in the tab is not seen.
  - The check runs every 15 s, so the release can come up to about 15 s after the limit.
  - Tested live once, with one client library and one short limit. The log label fix (`release-after-idle:` in place of `release-on-exit:` for this case) was added after the live run and covered by unit tests only.

## Idle timer through real agents (2026-12-20)

Setup: fresh Pi and agy sessions (and a fresh Codex), each config pinned to `3d4e278` with `--release-on-exit --release-after-idle 15`. Each agent was told to pair, run `print(1+1)` in a new cell, reply READY, then make **no further Colab call** and not release anything. Outside view: `colab usage`. Evidence per agent comes from that agent's own server log.

| Agent | Paired | Cell ran | Timer fired | What the server did | Account |
|---|---|---|---|---|---|
| agy | 01:50:06 | yes, output `2` | 02:05:25 (900 s after its last call) | `sent the runtime release command` at 02:05:26 | 1 assignment, then 0 at 0.00/hr by 02:05:44 |
| Pi | 01:48:40 | yes, output `2` | 02:04:13 (900 s after its last call) | `no Colab tab is connected, nothing to release` | stayed at 1 (see below) |
| Codex | never | no | not tested | none | not tested |

- **agy: passed.** An agent that ran a cell and then stayed open had its runtime released by the server's own idle timer, with no manual step.
- **Pi: the timer worked, the release could not be sent.** Pi's tab connection closed at 01:54:57, about six minutes after its cell, and nothing in the test did that. The cause is unknown. When the timer fired there was no tab to send the release through, so the runtime stayed assigned. It reached 0 only after agy's release at 02:05. Only one assignment was ever visible for the two agents, so they may have shared one runtime; this test cannot tell the two apart.
- **Codex: not verified.** Two separate problems were found:
  - Codex starts the server without desktop variables (`DISPLAY`, `XAUTHORITY`, `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS`), so the browser launch picked `www-browser` and no tab opened (`false` after 60 s). Adding an `[mcp_servers.colab-mcp.env]` block with those variables to `~/.codex/config.toml` fixed the launch: the log then showed `xdg-open` with the variables set.
  - After that, two attempts still returned `false` because no Connect click reached the server (no pairing event in its log). The idle timer was therefore never exercised through Codex.
  - Codex also asks for approval on every tool call, so a person has to approve each one.
- **New limit found: the release needs a connected tab.** The idle timer (and `--release-on-exit`) can only release through the Colab tab. If the tab connection drops or the tab is closed, the timer fires but cannot act, and the runtime stays assigned until it is released by hand or Colab ends it. Check `colab usage` afterwards.
- **Not covered:** Codex end to end; Claude Code and Hermes through a real agent; more than one run per agent; whether two agents share one runtime.

## Full end-to-end run on the pinned commit

`uvx git+https://github.com/kairin/000-444-colab-mcp@1ec3b22ec2c3cbdeda469559cad7160be69d2d20`, driven by a real MCP client against a real Colab tab (fastmcp 4.2.10, Linux, Firefox). A person clicked Connect.

| # | Check | Result |
|---|---|---|
| 0 | Only the connect tool is listed before pairing | pass |
| 1 | First connect call times out with `false` at about 60 s | pass (60.2 s) |
| 2 | A pairing after the timeout is accepted | pass |
| 3 | Seven notebook tools listed after pairing | pass |
| 4 to 6 | Add, update and move a cell | pass |
| 7 | Run `print(1+1)`; the output is `2` | pass |
| 8 | Delete the cell | pass |
| 9 | Release the runtime (`runtime.unassign()`), test cells removed | pass |
| 10 | The server's log files never contain the token | pass (0 hits) |

After the run, `colab usage` showed 0 active assignments and a 0.00/hr rate. (`colab sessions` lists only sessions the CLI created, so it is not a check for a runtime assigned from a browser tab.) A test must always release the runtime, so it does not keep billing.

## Security checks

- `pip-audit` on the lock file: no known vulnerabilities, in two independent runs (one audited 110 packages). It covers the lock file only.
- `bandit` on `src`: 1 low-severity finding, a false positive on a variable named `proxy_token`.
- A separate agent reviewed the full diff against upstream and found no blocking issues. Authorization, the origin check, the token and the loopback-only binding are unchanged. Non-blocking points, all inherited from upstream: the token is compared with `==` and a substring match (not constant-time); on fastmcp 3/4 it sits in fastmcp's in-memory state store for up to 24 hours; the launch URL (with the token) appears in the browser launcher's arguments; the logged browser name can reveal the command named in `BROWSER`; the version range is wider than upstream's exact pin.

## Repeat the checks

```
uv run pytest                                   # 39 tests on the locked fastmcp
uv venv && uv pip install -e . pytest pytest-asyncio "fastmcp==3.4.16" && uv run --no-sync pytest
uv export --frozen --no-hashes --no-emit-project -o requirements.txt
uv run --with pip-audit pip-audit -r requirements.txt --no-deps --disable-pip
```

The end-to-end run needs a Colab tab and a person to click Connect.

## Not covered

- Windows and macOS, and a real dual-stack resolver.
- The agent clients other than Claude Code, which were started with the pinned line but not run through a Colab tab.
- A working SOCKS proxy.
- MCP spec 2026-07-28 `server/discover`, runtime stop and restart, file upload and parallel sessions. These are new features or belong to other projects.
