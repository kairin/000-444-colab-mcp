# Copyright 2026 Google Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import asyncio
from collections.abc import AsyncIterator
import contextlib
import inspect
import json
from contextlib import AsyncExitStack
from fastmcp import FastMCP, Client
from fastmcp.client.transports import ClientTransport
from fastmcp.dependencies import CurrentContext
from fastmcp.server.context import Context
from fastmcp.server.middleware import Middleware, MiddlewareContext
from fastmcp.server.middleware.tool_injection import ToolInjectionMiddleware

try:  # fastmcp >= 3 (the only location in fastmcp 4)
    from fastmcp.server.providers.proxy import FastMCPProxy
    from fastmcp.tools import Tool, ToolResult
except ImportError:  # fastmcp 2.x
    from fastmcp.server.proxy import FastMCPProxy
    from fastmcp.tools.tool import Tool, ToolResult
from mcp.client.session import ClientSession
from mcp.types import TextContent, ToolListChangedNotification
import logging
import os
import sys
import time
import webbrowser

from colab_mcp.websocket_server import ColabWebSocketServer, COLAB, SCRATCH_PATH

UI_CONNECTION_TIMEOUT = 60.0  # secs

FE_CONNECTED_KEY = "fe_connected"
PROXY_TOKEN_KEY = "proxy_token"
PROXY_PORT_KEY = "proxy_port"
INJECTED_TOOL_NAME = "open_colab_browser_connection"

# Used only when the server was started with --release-on-exit (off by default).
RELEASE_RUNTIME_CODE = "from google.colab import runtime; runtime.unassign()"
RELEASE_TIMEOUT = 20.0  # secs


async def _resolve(value):
    """fastmcp >= 3 made Context.get_state/set_state coroutines; fastmcp 2.x is synchronous."""
    return await value if inspect.isawaitable(value) else value


async def _notify_tool_list_changed(ctx):
    """fastmcp 2.x has Context.send_tool_list_changed; fastmcp >= 3 only has the generic send_notification."""
    send = getattr(ctx, "send_tool_list_changed", None)
    if send is not None:
        await send()
    else:
        await ctx.send_notification(ToolListChangedNotification())


class ColabTransport(ClientTransport):
    def __init__(self, wss: ColabWebSocketServer):
        self.wss = wss

    @contextlib.asynccontextmanager
    async def connect_session(self, **session_kwargs) -> AsyncIterator[ClientSession]:
        async with ClientSession(
            self.wss.read_stream, self.wss.write_stream, **session_kwargs
        ) as session:
            yield session

    def __repr__(self) -> str:
        return "<ColabSessionProxyTransport>"


class ColabProxyClient:
    def __init__(self, wss: ColabWebSocketServer):
        self.wss = wss
        self.stubbed_mcp_client = Client(FastMCP())
        self.proxy_mcp_client: Client | None = None
        self._exit_stack = AsyncExitStack()
        self._start_task = None

    def is_connected(self):
        return self.wss.connection_live.is_set() and self.proxy_mcp_client is not None

    async def await_proxy_connection(self):
        with contextlib.suppress(asyncio.TimeoutError):
            # wait for the connection to be live and for the proxy client to fully initialize.
            # The start task is shared by every call, so shield it: a timeout or a cancelled
            # caller must only stop this wait, never the startup itself (upstream #121, #122).
            connection_tasks = asyncio.gather(
                self.wss.connection_live.wait(), asyncio.shield(self._start_task)
            )
            await asyncio.wait_for(
                connection_tasks,
                timeout=UI_CONNECTION_TIMEOUT,
            )

    def client_factory(self):
        if self.is_connected():
            return self.proxy_mcp_client
        # return a client mapped to a stubbed mcp server if there is no session proxy
        return self.stubbed_mcp_client

    async def _start_proxy_client(self):
        # blocks until a websocket connection is made successfully
        self.proxy_mcp_client = await self._exit_stack.enter_async_context(
            Client(ColabTransport(self.wss))
        )

    async def __aenter__(self):
        self._start_task = asyncio.create_task(self._start_proxy_client())
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._start_task:
            self._start_task.cancel()
        await self._exit_stack.aclose()


class ColabProxyMiddleware(Middleware):
    def __init__(self, proxy_client: ColabProxyClient):
        self.proxy_client = proxy_client
        self.last_message_connected = self.proxy_client.is_connected()

    async def on_message(self, context: MiddlewareContext, call_next):
        """
        Check for a change to Colab session connectivity on any communication with this MCP server and
        notify the client when the connectivity status has changed.
        """
        fe = context.fastmcp_context
        await _resolve(fe.set_state(FE_CONNECTED_KEY, self.proxy_client.is_connected()))
        await _resolve(fe.set_state(PROXY_TOKEN_KEY, self.proxy_client.wss.token))
        await _resolve(fe.set_state(PROXY_PORT_KEY, self.proxy_client.wss.port))

        result = await call_next(context)

        connected = self.proxy_client.is_connected()
        connection_state_changed = connected != self.last_message_connected
        self.last_message_connected = connected
        if connection_state_changed:
            await _notify_tool_list_changed(context.fastmcp_context)

        return result

    async def on_call_tool(self, context, call_next):
        result = await call_next(context)
        if context.message.name != INJECTED_TOOL_NAME:
            return result
        if self.proxy_client.is_connected():
            return result
        # if the tool call was for open_colab_browser_connection and there is no existing connection, try to await full connection
        await context.fastmcp_context.report_progress(
            progress=1, total=3, message="The user is not connected to the Colab UI"
        )
        await context.fastmcp_context.report_progress(
            progress=2,
            total=3,
            message="Waiting for user to connect in Colab - will wait for 60s",
        )
        await self.proxy_client.await_proxy_connection()
        if self.proxy_client.is_connected():
            await context.fastmcp_context.report_progress(
                progress=3, total=3, message="The Colab UI is successfully connected!"
            )
            return ToolResult(
                content=[TextContent(type="text", text="true")],
                structured_content={"result": True},
            )
        else:
            await context.fastmcp_context.report_progress(
                progress=3,
                total=3,
                message="Timeout while waiting for the user to connect.",
            )
            return ToolResult(
                content=[TextContent(type="text", text="false")],
                structured_content={"result": False},
            )


_logger = logging.getLogger(__name__)

# Names (never values) of the desktop variables a graphical browser launch needs on Linux.
_LINUX_DESKTOP_ENV = (
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "XAUTHORITY",
    "XDG_RUNTIME_DIR",
    "DBUS_SESSION_BUS_ADDRESS",
)


def _log_browser_launch(launched) -> None:
    """Record why the connect tool is about to return false, without logging the token or URL."""
    try:
        browser = webbrowser.get().name
    except webbrowser.Error:
        browser = "none found"
    parts = [
        f"webbrowser.open_new returned {bool(launched)}",
        f"browser={browser}",
    ]
    if sys.platform.startswith("linux"):
        present = [n for n in _LINUX_DESKTOP_ENV if os.environ.get(n)]
        missing = [n for n in _LINUX_DESKTOP_ENV if not os.environ.get(n)]
        parts.append(f"desktop variables set={present} missing={missing}")
    message = "; ".join(parts) + (
        ". No Colab tab is connected yet, so the connect tool returns false."
    )
    if launched:
        _logger.info(message)
    else:
        _logger.warning(
            message
            + " No browser could be launched; if the desktop variables are missing,"
            " the server was started without them."
        )


async def check_session_proxy_tool_fn(ctx: Context = CurrentContext()) -> bool:
    fe_connected = await _resolve(ctx.get_state(FE_CONNECTED_KEY))
    token = await _resolve(ctx.get_state(PROXY_TOKEN_KEY))
    port = await _resolve(ctx.get_state(PROXY_PORT_KEY))
    if fe_connected:
        return True
    launched = webbrowser.open_new(
        f"{COLAB}{SCRATCH_PATH}#mcpProxyToken={token}&mcpProxyPort={port}"
    )
    _log_browser_launch(launched)
    return False


check_session_proxy_tool = Tool.from_function(
    fn=check_session_proxy_tool_fn,
    name=INJECTED_TOOL_NAME,
    description="Opens a connection to a Google Colab browser session and unlocks notebook editing tools. Returns a boolean representing whether the connection attempt succeeded",
)


def _tool_json(result):
    """The JSON a notebook tool returned (a dict or list), or None if it was not JSON."""
    data = getattr(result, "data", None)
    if isinstance(data, (dict, list)):
        return data
    for part in getattr(result, "content", None) or []:
        text = getattr(part, "text", None)
        if text:
            with contextlib.suppress(ValueError):
                return json.loads(text)
    return None


class IdleReleaser:
    """Release the runtime after it has been idle for a while. Opt-in (--release-after-idle).

    The timer arms when a run_code_cell call starts, the only tool that uses compute, and is held
    off while any tool call is in flight. Once the tab has had no tool call for `idle_seconds`,
    the runtime is released and the timer disarms until the next run_code_cell.
    Limit: work the runtime keeps doing after run_code_cell returns (a background thread or
    process) is not visible here, so it counts as idle and is ended by the release.
    """

    def __init__(self, session, idle_seconds: float, check_every: float = 15.0):
        self.session = session
        self.idle_seconds = idle_seconds
        self.check_every = check_every
        self.in_flight = 0
        self.armed = False
        self.last_activity = time.monotonic()

    def call_started(self, tool_name: str) -> None:
        self.in_flight += 1
        if tool_name == "run_code_cell":
            self.armed = True

    def call_finished(self) -> None:
        self.in_flight = max(0, self.in_flight - 1)
        self.last_activity = time.monotonic()

    def is_idle(self) -> bool:
        return (
            self.armed
            and self.in_flight == 0
            and time.monotonic() - self.last_activity >= self.idle_seconds
        )

    async def check_once(self) -> bool:
        """Release if idle. Returns True when a release was attempted. Never raises."""
        if not self.is_idle():
            return False
        self.armed = False
        logging.info(
            "release-after-idle: no Colab tool call for %.0f s, releasing the runtime",
            self.idle_seconds,
        )
        await self.session.release_runtime(reason="release-after-idle")
        return True

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self.check_every)
            try:
                await self.check_once()
            except Exception as error:
                logging.warning("release-after-idle: check failed (%s)", type(error).__name__)


class IdleActivityMiddleware(Middleware):
    def __init__(self, releaser: IdleReleaser):
        self.releaser = releaser

    async def on_call_tool(self, context, call_next):
        self.releaser.call_started(context.message.name)
        try:
            return await call_next(context)
        finally:
            self.releaser.call_finished()


class ColabSessionProxy:
    def __init__(self, idle_release_seconds: float | None = None):
        self.idle_release_seconds = idle_release_seconds
        self.idle_releaser: IdleReleaser | None = None
        self._idle_task: asyncio.Task | None = None
        self._exit_stack = AsyncExitStack()
        self.proxy_server: FastMCPProxy | None = None
        # list order matters, see: https://gofastmcp.com/servers/middleware#multiple-middleware
        self.middleware: list[Middleware] = []
        self.wss: ColabWebSocketServer | None = None
        self.proxy_client: ColabProxyClient | None = None

    async def start_proxy_server(self):
        self.wss = await self._exit_stack.enter_async_context(ColabWebSocketServer())
        proxy_client = await self._exit_stack.enter_async_context(
            ColabProxyClient(self.wss)
        )
        self.proxy_server = FastMCPProxy(
            client_factory=proxy_client.client_factory,
            instructions="Connects to a user's Google Colab session in a browser and allows for interactions with their Google Colab notebook",
        )
        # ColabProxyMiddleware must be first because it sets the fe_connected state
        self.proxy_client = proxy_client
        self.middleware.append(ColabProxyMiddleware(proxy_client))
        self.middleware.append(
            ToolInjectionMiddleware(tools=[check_session_proxy_tool])
        )
        if self.idle_release_seconds:
            self.idle_releaser = IdleReleaser(self, self.idle_release_seconds)
            self.middleware.append(IdleActivityMiddleware(self.idle_releaser))
            self._idle_task = asyncio.create_task(self.idle_releaser.run())

    async def release_runtime(self, timeout: float = RELEASE_TIMEOUT, reason: str = "release-on-exit") -> bool:
        """Ask the connected Colab tab to release its runtime. Never raises.

        Returns True when the release command was sent, False when no tab is connected or
        anything failed. True does not prove the runtime is gone. Nothing secret is logged.
        """
        client = self.proxy_client
        if client is None or not client.is_connected():
            logging.info("%s: no Colab tab is connected, nothing to release", reason)
            return False
        try:
            return await asyncio.wait_for(self._send_release(client.proxy_mcp_client, reason), timeout)
        except Exception as error:  # includes asyncio.TimeoutError
            logging.warning(
                "%s: could not release the runtime (%s)", reason, type(error).__name__
            )
            return False

    async def _send_release(self, tab, reason: str = "release-on-exit") -> bool:
        cells = (_tool_json(await tab.call_tool("get_cells", {})) or {}).get("cells", [])
        added = _tool_json(
            await tab.call_tool(
                "add_code_cell",
                {"cellIndex": len(cells), "language": "python", "code": RELEASE_RUNTIME_CODE},
            )
        )
        cell_id = (added or {}).get("newCellId")
        if not cell_id:
            raise RuntimeError("the tab did not return a cell id")
        try:
            # unassign() drops the runtime, so this call can fail after it has taken effect
            with contextlib.suppress(Exception):
                await tab.call_tool("run_code_cell", {"cellId": cell_id})
        finally:
            with contextlib.suppress(Exception):
                await tab.call_tool("delete_cell", {"cellId": cell_id})
        logging.info("%s: sent the runtime release command", reason)
        return True

    async def cleanup(self):
        if self._idle_task is not None:
            self._idle_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._idle_task
            self._idle_task = None
        await self._exit_stack.aclose()
