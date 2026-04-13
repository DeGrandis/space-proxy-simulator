import asyncio
from typing import Callable, Optional

from mitmproxy import http

from config.settings import ProxyConfig


class DelayAddon:
    """mitmproxy addon that injects a one-way propagation delay on both legs.

    Each configured delay value represents a one-way signal travel time.
    The request hook delays the outbound leg; the response hook delays the
    inbound leg — together giving the correct round-trip latency.
    The delay is sampled independently for each leg so that random/gaussian
    modes model each direction realistically.
    """

    def __init__(
        self,
        config: ProxyConfig,
        log_callback: Optional[Callable[..., None]] = None,
    ) -> None:
        self.config = config
        self.log_callback = log_callback

    async def request(self, flow: http.HTTPFlow) -> None:
        """Delay the outbound request leg (Earth → destination), then throttle upload."""
        if not self.config.enabled:
            return

        delay = self.config.get_delay_seconds()
        if delay > 0:
            await asyncio.sleep(delay)

        upload_bytes = len(flow.request.content or b"")
        throttle = self.config.get_throttle_seconds(upload_bytes, "upload")
        if throttle > 0:
            await asyncio.sleep(throttle)

        flow.metadata["request_delay_ms"] = int(delay * 1000)
        flow.metadata["upload_throttle_ms"] = int(throttle * 1000)
        flow.metadata["upload_bytes"] = upload_bytes

    async def response(self, flow: http.HTTPFlow) -> None:
        """Delay the inbound response leg (destination → Earth), then throttle download."""
        if not self.config.enabled:
            return

        delay = self.config.get_delay_seconds()
        if delay > 0:
            await asyncio.sleep(delay)

        download_bytes = len(flow.response.content or b"")
        throttle = self.config.get_throttle_seconds(download_bytes, "download")
        if throttle > 0:
            await asyncio.sleep(throttle)

        if self.log_callback is not None:
            self.log_callback(
                method=flow.request.method,
                url=flow.request.pretty_url,
                req_delay_ms=flow.metadata.get("request_delay_ms", 0),
                upload_throttle_ms=flow.metadata.get("upload_throttle_ms", 0),
                upload_bytes=flow.metadata.get("upload_bytes", 0),
                resp_delay_ms=int(delay * 1000),
                download_throttle_ms=int(throttle * 1000),
                download_bytes=download_bytes,
            )
