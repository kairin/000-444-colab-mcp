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

import argparse
import asyncio
import contextlib
import datetime
import logging
import os
import signal
import sys
import tempfile

# fastmcp asks PyPI for a newer version at every start. An stdio server gains nothing
# from that, and it raises when a SOCKS proxy is set without socksio (upstream #124).
# Set before fastmcp is imported; a value the user already set wins.
os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")

# isort: split

from fastmcp import FastMCP
from fastmcp.utilities import logging as fastmcp_logger

from colab_mcp.session import ColabSessionProxy


mcp = FastMCP(name="ColabMCP")


def init_logger(logdir):
    log_filename = datetime.datetime.now().strftime(
        f"{logdir}/colab-mcp.%Y-%m-%d_%H-%M-%S.log"
    )
    logging.basicConfig(
        format="%(asctime)s %(levelname)s:%(message)s",
        datefmt="%m/%d/%Y %I:%M:%S %p",
        filename=log_filename,
        level=logging.INFO,  # Set the minimum logging level to capture
    )
    fastmcp_logger.get_logger("colab-mcp").info("logging to %s" % log_filename)


def parse_args(v):
    parser = argparse.ArgumentParser(
        description="ColabMCP is an MCP server that lets you interact with Colab."
    )
    parser.add_argument(
        "-l",
        "--log",
        help="if set, use this directory as a location for logfiles (if unset, will log to %s/colab-mcp-logs/)"
        % tempfile.gettempdir(),
        action="store",
        default=tempfile.mkdtemp(prefix="colab-mcp-logs-"),
    )
    parser.add_argument(
        "-p",
        "--enable-proxy",
        help="if set, enable the runtime proxy (enabled by default).",
        action="store_true",
        default=True,
    )
    parser.add_argument(
        "--release-on-exit",
        help="off by default. If set, ask the connected Colab tab to release its runtime when this "
        "server exits because the MCP client disconnected. Also enabled by COLAB_MCP_RELEASE_ON_EXIT=1. "
        "A disconnect does not always mean the work is finished, so leave this off for long jobs.",
        action="store_true",
        default=False,
    )
    parser.add_argument(
        "--release-after-idle",
        metavar="MINUTES",
        type=float,
        default=None,
        help="off by default. If set, ask the connected Colab tab to release its runtime after this many "
        "minutes with no Colab tool call, counted from the last run_code_cell. Also set by "
        "COLAB_MCP_RELEASE_AFTER_IDLE=<minutes>. Work the runtime keeps doing in the background after a "
        "cell returns is not visible to this server and is ended by the release, so do not use it for long "
        "background jobs.",
    )
    return parser.parse_args(v)


def release_after_idle_seconds(args, environ=os.environ) -> float | None:
    """Idle limit in seconds, or None when the option is off or its value is not a positive number."""
    value = args.release_after_idle
    if value is None:
        raw = (environ.get("COLAB_MCP_RELEASE_AFTER_IDLE") or "").strip()
        if not raw:
            return None
        try:
            value = float(raw)
        except ValueError:
            logging.warning("COLAB_MCP_RELEASE_AFTER_IDLE is not a number; idle release stays off")
            return None
    if not value > 0:
        logging.warning("release-after-idle must be a positive number of minutes; idle release stays off")
        return None
    return value * 60


def release_on_exit_enabled(args, environ=os.environ) -> bool:
    value = environ.get("COLAB_MCP_RELEASE_ON_EXIT", "").strip().lower()
    return bool(args.release_on_exit) or value in ("1", "true", "yes", "on")


def graceful_signals(session_mcp, release: bool) -> None:
    """Make SIGTERM and SIGINT run the normal shutdown (so --release-on-exit can run), then exit.

    Cancelling the main task does not work: the stdio server reads stdin in a worker thread that
    cannot be interrupted, so the cancel waits until stdin closes. The handler runs the shutdown
    itself and then exits the process. Not available on Windows.
    """
    loop = asyncio.get_running_loop()

    async def stop():
        try:
            await shutdown(session_mcp, release)
        except BaseException:
            logging.exception("shutdown after SIGTERM failed")
        finally:
            logging.shutdown()
            os._exit(0)

    def on_sigterm():
        loop.create_task(stop())

    with contextlib.suppress(NotImplementedError, ValueError, RuntimeError):
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, on_sigterm)


async def shutdown(session_mcp, release: bool) -> None:
    """Release the runtime first (only if asked to), then always clean up."""
    try:
        if release:
            await session_mcp.release_runtime()
    finally:
        await session_mcp.cleanup()


async def main_async():
    args = parse_args(sys.argv[1:])
    init_logger(args.log)

    release = release_on_exit_enabled(args)

    if args.enable_proxy:
        logging.info("enabling session proxy tools")
        session_mcp = ColabSessionProxy(idle_release_seconds=release_after_idle_seconds(args))
        await session_mcp.start_proxy_server()
        mcp.mount(session_mcp.proxy_server)
        if release:
            graceful_signals(session_mcp, release)
        for middleware in session_mcp.middleware:
            mcp.add_middleware(middleware)

    try:
        await mcp.run_async()

    finally:
        if args.enable_proxy:
            await shutdown(session_mcp, release)


def main() -> None:
    asyncio.run(main_async())
