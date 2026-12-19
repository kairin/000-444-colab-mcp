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
import importlib
import os

import colab_mcp
from colab_mcp import session
from fastmcp.server.middleware import MiddlewareContext
import pytest
from unittest.mock import patch, AsyncMock, Mock


@pytest.fixture(autouse=True)
def mock_webbrowser(monkeypatch):
    import webbrowser

    mock_open = Mock()
    monkeypatch.setattr(webbrowser, "open_new", mock_open)
    return mock_open


@pytest.fixture
def mock_wss():
    """Provides a mock ColabWebSocketServer instance."""
    return MockColabWebSocketServer()


class MockColabWebSocketServer:
    def __init__(self):
        self.connection_live = asyncio.Event()
        self.read_stream = AsyncMock()
        self.write_stream = AsyncMock()
        self.token = "test-token"
        self.port = 1234

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        pass


@pytest.fixture
def mock_proxy_client(mock_wss):
    client = Mock(spec=session.ColabProxyClient)
    client.wss = mock_wss
    client.is_connected.return_value = False
    return client


class TestColabProxyMiddleware:
    @pytest.mark.asyncio
    async def test_connection_live(self, mock_proxy_client):
        """Tests connection state change from disconnected to connected."""
        middleware = session.ColabProxyMiddleware(mock_proxy_client)
        mock_proxy_client.is_connected.return_value = True
        context = Mock(spec=MiddlewareContext)
        context.fastmcp_context.set_state = Mock()
        context.fastmcp_context.send_tool_list_changed = AsyncMock()
        call_next = AsyncMock()

        await middleware.on_message(context, call_next)

        call_next.assert_called_once_with(context)
        context.fastmcp_context.set_state.assert_any_call("fe_connected", True)
        context.fastmcp_context.set_state.assert_any_call("proxy_token", "test-token")
        context.fastmcp_context.set_state.assert_any_call("proxy_port", 1234)
        assert middleware.last_message_connected is True
        context.fastmcp_context.send_tool_list_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_connection_not_live(self, mock_proxy_client):
        """Tests connection state change from connected to disconnected."""
        mock_proxy_client.is_connected.return_value = True
        middleware = session.ColabProxyMiddleware(mock_proxy_client)
        mock_proxy_client.is_connected.return_value = False
        context = Mock(spec=MiddlewareContext)
        context.fastmcp_context.set_state = Mock()
        context.fastmcp_context.send_tool_list_changed = AsyncMock()
        call_next = AsyncMock()

        await middleware.on_message(context, call_next)

        call_next.assert_called_once_with(context)
        context.fastmcp_context.set_state.assert_any_call("fe_connected", False)
        assert middleware.last_message_connected is False
        context.fastmcp_context.send_tool_list_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_no_connection_change(self, mock_proxy_client):
        """Tests no connection state change."""
        mock_proxy_client.is_connected.return_value = True
        middleware = session.ColabProxyMiddleware(mock_proxy_client)
        context = Mock(spec=MiddlewareContext)
        context.fastmcp_context.set_state = Mock()
        context.fastmcp_context.send_tool_list_changed = AsyncMock()
        call_next = AsyncMock()

        await middleware.on_message(context, call_next)

        call_next.assert_called_once_with(context)
        context.fastmcp_context.set_state.assert_any_call("fe_connected", True)
        assert middleware.last_message_connected is True
        context.fastmcp_context.send_tool_list_changed.assert_not_called()

    @pytest.mark.asyncio
    async def test_on_call_tool_await_connection(self, mock_proxy_client):
        middleware = session.ColabProxyMiddleware(mock_proxy_client)
        context = Mock()
        context.fastmcp_context.report_progress = AsyncMock()
        context.message.name = session.INJECTED_TOOL_NAME
        mock_proxy_client.is_connected.side_effect = [False, True]
        mock_proxy_client.await_proxy_connection = AsyncMock()
        call_next = AsyncMock()

        result = await middleware.on_call_tool(context, call_next)

        mock_proxy_client.await_proxy_connection.assert_called_once()
        context.fastmcp_context.report_progress.assert_called()
        assert result.structured_content == {"result": True}

    @pytest.mark.asyncio
    async def test_on_call_tool_timeout(self, mock_proxy_client):
        middleware = session.ColabProxyMiddleware(mock_proxy_client)
        context = Mock()
        context.fastmcp_context.report_progress = AsyncMock()
        context.message.name = session.INJECTED_TOOL_NAME
        mock_proxy_client.is_connected.return_value = False
        mock_proxy_client.await_proxy_connection = AsyncMock()
        call_next = AsyncMock()

        result = await middleware.on_call_tool(context, call_next)

        mock_proxy_client.await_proxy_connection.assert_called_once()
        assert result.structured_content == {"result": False}

    @pytest.mark.asyncio
    async def test_state_is_awaited_when_context_is_async(self, mock_proxy_client):
        """fastmcp >= 3: Context.set_state is a coroutine and must be awaited."""
        mock_proxy_client.is_connected.return_value = True
        middleware = session.ColabProxyMiddleware(mock_proxy_client)
        context = Mock(spec=MiddlewareContext)
        context.fastmcp_context.set_state = AsyncMock()
        context.fastmcp_context.send_tool_list_changed = AsyncMock()

        await middleware.on_message(context, AsyncMock())

        context.fastmcp_context.set_state.assert_any_await("fe_connected", True)
        context.fastmcp_context.set_state.assert_any_await("proxy_token", "test-token")
        context.fastmcp_context.set_state.assert_any_await("proxy_port", 1234)

    @pytest.mark.asyncio
    async def test_tool_list_changed_without_helper_method(self, mock_proxy_client):
        """fastmcp >= 3 has no Context.send_tool_list_changed; it must use send_notification."""
        mock_proxy_client.is_connected.return_value = False
        middleware = session.ColabProxyMiddleware(mock_proxy_client)
        mock_proxy_client.is_connected.return_value = True
        context = Mock(spec=MiddlewareContext)
        context.fastmcp_context = Mock(spec=["set_state", "send_notification"])
        context.fastmcp_context.set_state = AsyncMock()
        context.fastmcp_context.send_notification = AsyncMock()

        await middleware.on_message(context, AsyncMock())

        context.fastmcp_context.send_notification.assert_awaited_once()
        (sent,), _ = context.fastmcp_context.send_notification.await_args
        assert type(sent).__name__ == "ToolListChangedNotification"


class TestCheckSessionProxyToolFn:
    @pytest.mark.asyncio
    async def test_connected(self):
        ctx = Mock()
        ctx.get_state.side_effect = lambda k: (
            True if k == session.FE_CONNECTED_KEY else None
        )
        assert await session.check_session_proxy_tool_fn(ctx) is True

    @pytest.mark.asyncio
    async def test_disconnected(self, mock_webbrowser):
        ctx = Mock()

        def get_state(k):
            if k == session.FE_CONNECTED_KEY:
                return False
            if k == session.PROXY_TOKEN_KEY:
                return "test-token"
            if k == session.PROXY_PORT_KEY:
                return 1234
            return None

        ctx.get_state.side_effect = get_state
        assert await session.check_session_proxy_tool_fn(ctx) is False
        mock_webbrowser.assert_called_once()
        args, _ = mock_webbrowser.call_args
        assert "mcpProxyToken=test-token" in args[0]
        assert "mcpProxyPort=1234" in args[0]

    @pytest.mark.asyncio
    async def test_disconnected_with_async_state(self, mock_webbrowser):
        """fastmcp >= 3: Context.get_state is a coroutine and must be awaited."""
        ctx = Mock()
        state = {
            session.FE_CONNECTED_KEY: False,
            session.PROXY_TOKEN_KEY: "test-token",
            session.PROXY_PORT_KEY: 1234,
        }
        ctx.get_state = AsyncMock(side_effect=state.get)
        assert await session.check_session_proxy_tool_fn(ctx) is False
        args, _ = mock_webbrowser.call_args
        assert "mcpProxyToken=test-token" in args[0]
        assert "mcpProxyPort=1234" in args[0]


class TestBrowserLaunchLogging:
    """The connect tool returns false until a Colab tab connects; the log must say why."""

    @staticmethod
    def _ctx():
        ctx = Mock()
        state = {
            session.FE_CONNECTED_KEY: False,
            session.PROXY_TOKEN_KEY: "secret-token-value",
            session.PROXY_PORT_KEY: 4321,
        }
        ctx.get_state.side_effect = state.get
        return ctx

    @pytest.mark.asyncio
    async def test_logs_missing_desktop_variables_without_values(
        self, mock_webbrowser, monkeypatch, caplog
    ):
        monkeypatch.setattr("sys.platform", "linux")
        monkeypatch.delenv("DISPLAY", raising=False)
        monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/secret-path")
        mock_webbrowser.return_value = False
        with caplog.at_level("INFO"):
            assert await session.check_session_proxy_tool_fn(self._ctx()) is False
        text = caplog.text
        assert "webbrowser.open_new returned False" in text
        assert "No browser could be launched" in text
        assert "missing=" in text and "DISPLAY" in text.split("missing=")[1]
        assert "XDG_RUNTIME_DIR" in text.split("missing=")[0]
        # names only: neither values nor the pairing token or URL are logged
        assert "secret-path" not in text
        assert "secret-token-value" not in text
        assert "mcpProxyToken" not in text

    @pytest.mark.asyncio
    async def test_logs_info_when_browser_launched(
        self, mock_webbrowser, monkeypatch, caplog
    ):
        monkeypatch.setattr("sys.platform", "linux")
        mock_webbrowser.return_value = True
        with caplog.at_level("INFO"):
            assert await session.check_session_proxy_tool_fn(self._ctx()) is False
        assert "webbrowser.open_new returned True" in caplog.text
        assert "No browser could be launched" not in caplog.text
        assert "secret-token-value" not in caplog.text

    @pytest.mark.asyncio
    async def test_no_desktop_variable_report_off_linux(
        self, mock_webbrowser, monkeypatch, caplog
    ):
        monkeypatch.setattr("sys.platform", "darwin")
        mock_webbrowser.return_value = True
        with caplog.at_level("INFO"):
            await session.check_session_proxy_tool_fn(self._ctx())
        assert "desktop variables" not in caplog.text


class TestColabProxyClient:
    def test_is_connected(self, mock_wss):
        client = session.ColabProxyClient(mock_wss)
        assert client.is_connected() is False
        mock_wss.connection_live.set()
        assert client.is_connected() is False
        client.proxy_mcp_client = Mock()
        assert client.is_connected() is True

    def test_client_factory_connection_live(self, mock_wss):
        mock_wss.connection_live.set()
        client = session.ColabProxyClient(mock_wss)
        client.proxy_mcp_client = Mock()

        assert client.client_factory() is client.proxy_mcp_client

    def test_client_factory_connection_not_live(self, mock_wss):
        client = session.ColabProxyClient(mock_wss)
        assert client.client_factory() is client.stubbed_mcp_client

    @pytest.mark.asyncio
    async def test_await_proxy_connection(self, mock_wss):
        client = session.ColabProxyClient(mock_wss)
        client._start_task = asyncio.create_task(asyncio.sleep(0.01))
        mock_wss.connection_live.set()
        with patch("colab_mcp.session.UI_CONNECTION_TIMEOUT", 0.1):
            await client.await_proxy_connection()
        await client._start_task

    @pytest.mark.asyncio
    @patch("colab_mcp.session.Client")
    @patch("colab_mcp.session.ColabTransport", spec=session.ColabTransport)
    async def test_start_proxy_client(
        self, mock_colab_transport, mock_client, mock_wss
    ):
        mock_client.return_value.__aenter__ = AsyncMock()
        client = session.ColabProxyClient(mock_wss)
        mock_wss.connection_live.set()
        async with client:
            await client._start_task

        mock_colab_transport.assert_called_once_with(mock_wss)
        mock_client.assert_called_with(mock_colab_transport.return_value)


class TestColabTransport:
    @pytest.mark.asyncio
    @patch("colab_mcp.session.ClientSession")
    async def test_connect_session(self, mock_client_session, mock_wss):
        transport = session.ColabTransport(mock_wss)
        mock_client_session.return_value.__aenter__ = AsyncMock()
        async with transport.connect_session(foo="bar") as client_session:
            assert (
                client_session
                == mock_client_session.return_value.__aenter__.return_value
            )

        mock_client_session.assert_called_once_with(
            mock_wss.read_stream, mock_wss.write_stream, foo="bar"
        )


class TestColabSessionProxy:
    @pytest.mark.asyncio
    @patch("colab_mcp.session.ToolInjectionMiddleware")
    @patch("colab_mcp.session.ColabWebSocketServer")
    @patch("colab_mcp.session.ColabProxyClient")
    @patch("colab_mcp.session.ColabProxyMiddleware")
    async def test_start_proxy_server(
        self,
        mock_colab_proxy_middleware,
        mock_colab_proxy_client,
        mock_colab_web_socket_server,
        mock_tool_injection_middleware,
    ):
        mock_colab_web_socket_server.return_value.__aenter__ = AsyncMock()
        mock_colab_proxy_client.return_value.__aenter__ = AsyncMock()
        proxy = session.ColabSessionProxy()
        await proxy.start_proxy_server()
        mock_colab_proxy_client.assert_called_once()
        assert proxy.proxy_server is not None
        mock_colab_proxy_middleware.assert_called_once()
        mock_tool_injection_middleware.assert_called_once()

    @pytest.mark.asyncio
    async def test_cleanup(self):
        proxy = session.ColabSessionProxy()
        proxy._exit_stack = AsyncMock()
        await proxy.cleanup()
        proxy._exit_stack.aclose.assert_called_once()


class TestAwaitProxyConnectionTimeout:
    """A pairing timeout must not stop the shared startup task (upstream #121, #122)."""

    @pytest.mark.asyncio
    async def test_timeout_keeps_start_task_alive(self, mock_wss):
        client = session.ColabProxyClient(mock_wss)
        client._start_task = asyncio.create_task(asyncio.Event().wait())
        with patch("colab_mcp.session.UI_CONNECTION_TIMEOUT", 0.05):
            await client.await_proxy_connection()
        await asyncio.sleep(0)
        assert not client._start_task.done()
        client._start_task.cancel()

    @pytest.mark.asyncio
    async def test_caller_cancellation_keeps_start_task_alive(self, mock_wss):
        client = session.ColabProxyClient(mock_wss)
        client._start_task = asyncio.create_task(asyncio.Event().wait())
        waiter = asyncio.create_task(client.await_proxy_connection())
        await asyncio.sleep(0.01)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert not client._start_task.done()
        client._start_task.cancel()

    @pytest.mark.asyncio
    async def test_pairing_after_timeout_succeeds(self, mock_wss):
        client = session.ColabProxyClient(mock_wss)
        paired = asyncio.Event()

        async def start():
            await paired.wait()
            client.proxy_mcp_client = Mock()

        client._start_task = asyncio.create_task(start())
        with patch("colab_mcp.session.UI_CONNECTION_TIMEOUT", 0.05):
            await client.await_proxy_connection()
            assert client.is_connected() is False
            mock_wss.connection_live.set()
            paired.set()
            await client.await_proxy_connection()
        assert client.is_connected() is True


class TestUpdateCheckDisabled:
    """fastmcp's PyPI version check must be off by default (upstream #124)."""

    def test_default_is_off(self, monkeypatch):
        monkeypatch.delenv("FASTMCP_CHECK_FOR_UPDATES", raising=False)
        importlib.reload(colab_mcp)
        assert os.environ["FASTMCP_CHECK_FOR_UPDATES"] == "off"

    def test_existing_value_wins(self, monkeypatch):
        monkeypatch.setenv("FASTMCP_CHECK_FOR_UPDATES", "stable")
        importlib.reload(colab_mcp)
        assert os.environ["FASTMCP_CHECK_FOR_UPDATES"] == "stable"


def _result(data):
    return Mock(data=data, content=[])


def _tab(calls, run=None):
    """A stand-in for the connected Colab tab that records every tool call."""

    async def call_tool(name, args):
        calls.append((name, args))
        if name == "get_cells":
            return _result({"cells": [{"id": "a"}, {"id": "b"}]})
        if name == "add_code_cell":
            return _result({"newCellId": "new1"})
        if name == "run_code_cell" and run is not None:
            return await run()
        return _result({})

    return Mock(call_tool=call_tool)


def _proxy_with(tab, connected=True):
    proxy = session.ColabSessionProxy()
    proxy.proxy_client = Mock(is_connected=Mock(return_value=connected), proxy_mcp_client=tab)
    return proxy


class TestReleaseRuntime:
    """--release-on-exit: ask the tab to release its runtime. Off by default, never raises."""

    @pytest.mark.asyncio
    async def test_no_proxy_client_does_nothing(self):
        assert await session.ColabSessionProxy().release_runtime() is False

    @pytest.mark.asyncio
    async def test_no_connected_tab_sends_nothing(self):
        calls = []
        assert await _proxy_with(_tab(calls), connected=False).release_runtime() is False
        assert calls == []

    @pytest.mark.asyncio
    async def test_connected_tab_gets_the_release_command_then_the_cell_is_removed(self):
        calls = []
        assert await _proxy_with(_tab(calls)).release_runtime() is True
        assert [name for name, _ in calls] == ["get_cells", "add_code_cell", "run_code_cell", "delete_cell"]
        assert calls[1][1] == {
            "cellIndex": 2,
            "language": "python",
            "code": session.RELEASE_RUNTIME_CODE,
        }
        assert calls[2][1] == {"cellId": "new1"} and calls[3][1] == {"cellId": "new1"}

    @pytest.mark.asyncio
    async def test_failing_run_still_removes_the_cell(self):
        calls = []

        async def run():
            raise RuntimeError("runtime is gone")

        assert await _proxy_with(_tab(calls, run)).release_runtime() is True
        assert calls[-1][0] == "delete_cell"

    @pytest.mark.asyncio
    async def test_hanging_run_times_out_without_raising(self):
        calls = []

        async def run():
            await asyncio.Event().wait()

        assert await _proxy_with(_tab(calls, run)).release_runtime(timeout=0.05) is False
        assert "delete_cell" in [name for name, _ in calls]

    @pytest.mark.asyncio
    async def test_missing_cell_id_runs_nothing(self):
        calls = []
        tab = _tab(calls)

        async def call_tool(name, args):
            calls.append((name, args))
            return _result({"cells": []} if name == "get_cells" else {})

        tab.call_tool = call_tool
        assert await _proxy_with(tab).release_runtime() is False
        assert [name for name, _ in calls] == ["get_cells", "add_code_cell"]

    @pytest.mark.asyncio
    async def test_tool_error_is_logged_by_type_only(self, caplog):
        async def call_tool(name, args):
            raise ValueError("SECRET-DETAIL")

        proxy = _proxy_with(Mock(call_tool=call_tool))
        with caplog.at_level("WARNING"):
            assert await proxy.release_runtime() is False
        assert "ValueError" in caplog.text and "SECRET-DETAIL" not in caplog.text

    def test_json_is_read_from_text_content_when_data_is_empty(self):
        result = Mock(data=None, content=[Mock(text='{"newCellId": "x"}')])
        assert session._tool_json(result) == {"newCellId": "x"}
        assert session._tool_json(Mock(data=None, content=[Mock(text="not json")])) is None


class TestReleaseOnExitOption:
    def test_off_by_default(self):
        assert colab_mcp.parse_args([]).release_on_exit is False
        assert colab_mcp.release_on_exit_enabled(colab_mcp.parse_args([]), {}) is False

    def test_flag_turns_it_on(self):
        args = colab_mcp.parse_args(["--release-on-exit"])
        assert colab_mcp.release_on_exit_enabled(args, {}) is True

    @pytest.mark.parametrize("value", ["1", "true", "YES", " on "])
    def test_environment_variable_turns_it_on(self, value):
        args = colab_mcp.parse_args([])
        assert colab_mcp.release_on_exit_enabled(args, {"COLAB_MCP_RELEASE_ON_EXIT": value}) is True

    @pytest.mark.parametrize("value", ["", "0", "false", "no", "off"])
    def test_environment_variable_values_that_mean_off(self, value):
        args = colab_mcp.parse_args([])
        assert colab_mcp.release_on_exit_enabled(args, {"COLAB_MCP_RELEASE_ON_EXIT": value}) is False

    @pytest.mark.asyncio
    async def test_shutdown_without_release_only_cleans_up(self):
        proxy = Mock(release_runtime=AsyncMock(), cleanup=AsyncMock())
        await colab_mcp.shutdown(proxy, release=False)
        proxy.release_runtime.assert_not_awaited()
        proxy.cleanup.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_shutdown_releases_before_cleanup(self):
        order = []
        proxy = Mock(
            release_runtime=AsyncMock(side_effect=lambda: order.append("release")),
            cleanup=AsyncMock(side_effect=lambda: order.append("cleanup")),
        )
        await colab_mcp.shutdown(proxy, release=True)
        assert order == ["release", "cleanup"]

    @pytest.mark.asyncio
    async def test_cleanup_still_runs_if_release_fails(self):
        proxy = Mock(release_runtime=AsyncMock(side_effect=RuntimeError("x")), cleanup=AsyncMock())
        with pytest.raises(RuntimeError):
            await colab_mcp.shutdown(proxy, release=True)
        proxy.cleanup.assert_awaited_once()


class TestGracefulSignals:
    @pytest.mark.asyncio
    async def test_sigterm_runs_shutdown_then_exits(self):
        import signal

        order = []
        proxy = Mock(
            release_runtime=AsyncMock(side_effect=lambda: order.append("release")),
            cleanup=AsyncMock(side_effect=lambda: order.append("cleanup")),
        )
        done = asyncio.Event()

        def fake_exit(code):
            order.append(f"exit{code}")
            done.set()

        loop = asyncio.get_running_loop()
        try:
            with patch.object(colab_mcp.os, "_exit", fake_exit):
                colab_mcp.graceful_signals(proxy, True)
                os.kill(os.getpid(), signal.SIGTERM)
                await asyncio.wait_for(done.wait(), 5)
        finally:
            loop.remove_signal_handler(signal.SIGTERM)
            loop.remove_signal_handler(signal.SIGINT)
        assert order == ["release", "cleanup", "exit0"]

    @pytest.mark.asyncio
    async def test_exits_even_if_shutdown_fails(self):
        import signal

        proxy = Mock(release_runtime=AsyncMock(side_effect=RuntimeError("x")), cleanup=AsyncMock())
        done = asyncio.Event()
        codes = []
        loop = asyncio.get_running_loop()
        try:
            with patch.object(colab_mcp.os, "_exit", lambda c: (codes.append(c), done.set())):
                colab_mcp.graceful_signals(proxy, True)
                os.kill(os.getpid(), signal.SIGTERM)
                await asyncio.wait_for(done.wait(), 5)
        finally:
            loop.remove_signal_handler(signal.SIGTERM)
            loop.remove_signal_handler(signal.SIGINT)
        assert codes == [0]
        proxy.cleanup.assert_awaited_once()


def _releaser(idle=0.05, in_flight=0):
    session_stub = Mock(release_runtime=AsyncMock(return_value=True))
    r = session.IdleReleaser(session_stub, idle_seconds=idle, check_every=0.01)
    r.in_flight = in_flight
    return r, session_stub


class TestIdleReleaser:
    @pytest.mark.asyncio
    async def test_not_armed_until_a_cell_runs(self):
        r, stub = _releaser()
        r.call_started("get_cells")
        r.call_finished()
        await asyncio.sleep(0.1)
        assert await r.check_once() is False
        stub.release_runtime.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_releases_after_idle_once_a_cell_has_run(self):
        r, stub = _releaser()
        r.call_started("run_code_cell")
        r.call_finished()
        await asyncio.sleep(0.1)
        assert await r.check_once() is True
        stub.release_runtime.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_not_idle_while_a_call_is_in_flight(self):
        r, stub = _releaser()
        r.call_started("run_code_cell")  # a long cell still running
        await asyncio.sleep(0.1)
        assert await r.check_once() is False
        stub.release_runtime.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_activity_resets_the_timer(self):
        r, stub = _releaser(idle=0.2)
        r.call_started("run_code_cell")
        r.call_finished()
        await asyncio.sleep(0.12)
        r.call_started("get_cells")
        r.call_finished()
        await asyncio.sleep(0.12)  # 0.24 s since the cell, but only 0.12 s since the last call
        assert await r.check_once() is False

    @pytest.mark.asyncio
    async def test_disarms_after_a_release_until_the_next_cell(self):
        r, stub = _releaser()
        r.call_started("run_code_cell")
        r.call_finished()
        await asyncio.sleep(0.1)
        assert await r.check_once() is True
        await asyncio.sleep(0.1)
        assert await r.check_once() is False
        r.call_started("run_code_cell")
        r.call_finished()
        await asyncio.sleep(0.1)
        assert await r.check_once() is True
        assert stub.release_runtime.await_count == 2

    @pytest.mark.asyncio
    async def test_background_loop_releases_and_survives_a_failed_release(self):
        r, stub = _releaser()
        stub.release_runtime.side_effect = [RuntimeError("x"), True]
        r.call_started("run_code_cell")
        r.call_finished()
        task = asyncio.create_task(r.run())
        await asyncio.sleep(0.3)
        task.cancel()
        assert stub.release_runtime.await_count == 1
        assert not task.done() or task.cancelled()

    @pytest.mark.asyncio
    async def test_middleware_counts_calls_even_when_they_fail(self):
        r, _ = _releaser()
        mw = session.IdleActivityMiddleware(r)
        ctx = Mock(message=Mock())
        ctx.message.name = "run_code_cell"

        async def boom(_):
            assert r.in_flight == 1 and r.armed
            raise RuntimeError("tab error")

        with pytest.raises(RuntimeError):
            await mw.on_call_tool(ctx, boom)
        assert r.in_flight == 0

    @pytest.mark.asyncio
    async def test_session_starts_and_stops_the_timer_only_when_enabled(self):
        off = session.ColabSessionProxy()
        assert off.idle_release_seconds is None and off.idle_releaser is None
        await off.cleanup()


class TestReleaseAfterIdleOption:
    def test_off_by_default(self):
        args = colab_mcp.parse_args([])
        assert args.release_after_idle is None
        assert colab_mcp.release_after_idle_seconds(args, {}) is None

    def test_flag_is_minutes(self):
        args = colab_mcp.parse_args(["--release-after-idle", "10"])
        assert colab_mcp.release_after_idle_seconds(args, {}) == 600

    def test_environment_variable(self):
        args = colab_mcp.parse_args([])
        assert colab_mcp.release_after_idle_seconds(args, {"COLAB_MCP_RELEASE_AFTER_IDLE": "2.5"}) == 150

    def test_flag_wins_over_environment(self):
        args = colab_mcp.parse_args(["--release-after-idle", "1"])
        assert colab_mcp.release_after_idle_seconds(args, {"COLAB_MCP_RELEASE_AFTER_IDLE": "9"}) == 60

    @pytest.mark.parametrize("bad", ["abc", "0", "-3", "nan"])
    def test_bad_values_leave_it_off(self, bad):
        args = colab_mcp.parse_args([])
        assert colab_mcp.release_after_idle_seconds(args, {"COLAB_MCP_RELEASE_AFTER_IDLE": bad}) is None
        args = colab_mcp.parse_args(["--release-after-idle", bad]) if bad in ("0", "-3", "nan") else None
        if args is not None:
            assert colab_mcp.release_after_idle_seconds(args, {}) is None


class TestReleaseReasonLabel:
    @pytest.mark.asyncio
    async def test_log_names_the_real_cause(self, caplog):
        calls = []
        with caplog.at_level("INFO"):
            assert await _proxy_with(_tab(calls)).release_runtime(reason="release-after-idle") is True
        assert "release-after-idle: sent the runtime release command" in caplog.text
        assert "release-on-exit" not in caplog.text

    @pytest.mark.asyncio
    async def test_default_label_is_release_on_exit(self, caplog):
        with caplog.at_level("INFO"):
            await _proxy_with(_tab([])).release_runtime()
        assert "release-on-exit: sent the runtime release command" in caplog.text
