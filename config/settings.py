import random
import threading


class DelayMode:
    FIXED = "fixed"
    RANDOM = "random"
    GAUSSIAN = "gaussian"


class ProxyConfig:
    """Thread-safe container for proxy and delay settings."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

        # Network
        self._host: str = "127.0.0.1"
        self._port: int = 8080

        # Runtime state
        self._enabled: bool = False

        # Delay
        self._delay_mode: str = DelayMode.FIXED
        self._delay_ms: int = 1000          # fixed
        self._delay_min_ms: int = 500       # random lower bound
        self._delay_max_ms: int = 2000      # random upper bound
        self._delay_mean_ms: int = 1000     # gaussian mean
        self._delay_std_ms: int = 200       # gaussian standard deviation

        # Bandwidth throttle
        self._throttle_enabled: bool = False
        self._download_kbps: float = 0.0    # 0 = unlimited
        self._upload_kbps: float = 0.0      # 0 = unlimited

    # ------------------------------------------------------------------ #
    # Properties                                                           #
    # ------------------------------------------------------------------ #

    @property
    def host(self) -> str:
        with self._lock:
            return self._host

    @host.setter
    def host(self, value: str) -> None:
        with self._lock:
            self._host = value.strip()

    @property
    def port(self) -> int:
        with self._lock:
            return self._port

    @port.setter
    def port(self, value) -> None:
        with self._lock:
            self._port = int(value)

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        with self._lock:
            self._enabled = bool(value)

    @property
    def delay_mode(self) -> str:
        with self._lock:
            return self._delay_mode

    @delay_mode.setter
    def delay_mode(self, value: str) -> None:
        with self._lock:
            self._delay_mode = value

    @property
    def delay_ms(self) -> int:
        with self._lock:
            return self._delay_ms

    @delay_ms.setter
    def delay_ms(self, value) -> None:
        with self._lock:
            self._delay_ms = max(0, int(value))

    @property
    def delay_min_ms(self) -> int:
        with self._lock:
            return self._delay_min_ms

    @delay_min_ms.setter
    def delay_min_ms(self, value) -> None:
        with self._lock:
            self._delay_min_ms = max(0, int(value))

    @property
    def delay_max_ms(self) -> int:
        with self._lock:
            return self._delay_max_ms

    @delay_max_ms.setter
    def delay_max_ms(self, value) -> None:
        with self._lock:
            self._delay_max_ms = max(0, int(value))

    @property
    def delay_mean_ms(self) -> int:
        with self._lock:
            return self._delay_mean_ms

    @delay_mean_ms.setter
    def delay_mean_ms(self, value) -> None:
        with self._lock:
            self._delay_mean_ms = max(0, int(value))

    @property
    def delay_std_ms(self) -> int:
        with self._lock:
            return self._delay_std_ms

    @delay_std_ms.setter
    def delay_std_ms(self, value) -> None:
        with self._lock:
            self._delay_std_ms = max(0, int(value))

    # ------------------------------------------------------------------ #
    # Delay sampling                                                        #
    # ------------------------------------------------------------------ #

    def get_delay_seconds(self) -> float:
        """Return a delay in seconds sampled from the configured distribution."""
        with self._lock:
            mode = self._delay_mode
            if mode == DelayMode.FIXED:
                ms = float(self._delay_ms)
            elif mode == DelayMode.RANDOM:
                ms = random.uniform(self._delay_min_ms, self._delay_max_ms)
            elif mode == DelayMode.GAUSSIAN:
                ms = random.gauss(self._delay_mean_ms, self._delay_std_ms)
            else:
                ms = 0.0
        return max(0.0, ms / 1000.0)

    # ------------------------------------------------------------------ #
    # Bandwidth throttle                                                    #
    # ------------------------------------------------------------------ #

    @property
    def throttle_enabled(self) -> bool:
        with self._lock:
            return self._throttle_enabled

    @throttle_enabled.setter
    def throttle_enabled(self, value: bool) -> None:
        with self._lock:
            self._throttle_enabled = bool(value)

    @property
    def download_kbps(self) -> float:
        with self._lock:
            return self._download_kbps

    @download_kbps.setter
    def download_kbps(self, value) -> None:
        with self._lock:
            self._download_kbps = max(0.0, float(value))

    @property
    def upload_kbps(self) -> float:
        with self._lock:
            return self._upload_kbps

    @upload_kbps.setter
    def upload_kbps(self, value) -> None:
        with self._lock:
            self._upload_kbps = max(0.0, float(value))

    def get_throttle_seconds(self, body_bytes: int, direction: str) -> float:
        """Return seconds to sleep to simulate the configured bandwidth limit.

        direction: 'upload' (request body) or 'download' (response body).
        Returns 0.0 if throttling is disabled or the limit is 0 (unlimited).
        """
        with self._lock:
            if not self._throttle_enabled or body_bytes <= 0:
                return 0.0
            kbps = (
                self._upload_kbps if direction == "upload" else self._download_kbps
            )
            if kbps <= 0:
                return 0.0
            # 1 kbps = 1000 bits/s = 125 bytes/s
            bytes_per_sec = kbps * 125.0
        return body_bytes / bytes_per_sec
