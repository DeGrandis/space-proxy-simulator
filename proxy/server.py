import asyncio
import threading
from typing import Callable, Optional

from config.settings import ProxyConfig


class _ReadySignal:
    """Tiny addon that sets server.running=True only once mitmproxy is bound."""

    def __init__(self, server: "ProxyServer") -> None:
        self._server = server

    def running(self) -> None:  # mitmproxy calls this when the proxy is listening
        self._server.running = True


class ProxyServer:
    """Runs a mitmproxy instance in a background daemon thread.

    Tkinter owns the main thread; this class bridges the async mitmproxy
    event loop so it can run concurrently without blocking the GUI.
    """

    def __init__(
        self,
        config: ProxyConfig,
        log_callback: Optional[Callable[..., None]] = None,
    ) -> None:
        self.config = config
        self.log_callback = log_callback

        self._master = None
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

        self.running: bool = False
        self.error: Optional[str] = None

    # ------------------------------------------------------------------ #
    # Public interface                                                     #
    # ------------------------------------------------------------------ #

    def start(self) -> None:
        if self.running:
            return
        self.error = None
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="ProxyServerThread"
        )
        self._thread.start()

    def stop(self) -> None:
        if self._master is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self._master.shutdown)

    def wait_stopped(self, timeout: float = 6.0) -> bool:
        """Block until the background thread exits. Returns True if clean."""
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
            return not self._thread.is_alive()
        return True

    # ------------------------------------------------------------------ #
    # Internal                                                             #
    # ------------------------------------------------------------------ #

    def _run(self) -> None:
        # Lazy import so the GUI can start without waiting for mitmproxy's
        # heavy import chain.
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)

        try:
            self._loop.run_until_complete(self._run_master())
        except OSError as exc:
            self.error = str(exc)
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)
        finally:
            self.running = False
            self._loop.close()

    async def _run_master(self) -> None:
        # DumpMaster must be created while the event loop is already running.
        from mitmproxy import options
        from mitmproxy.tools import dump

        from proxy.addon import DelayAddon

        opts = options.Options(
            listen_host=self.config.host,
            listen_port=self.config.port,
        )
        self._master = dump.DumpMaster(
            opts, with_termlog=False, with_dumper=False
        )
        # _ReadySignal sets self.running=True only after the port is bound.
        self._master.addons.add(_ReadySignal(self))
        self._master.addons.add(DelayAddon(self.config, self.log_callback))
        await self._master.run()
