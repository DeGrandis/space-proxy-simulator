import os
import platform
import queue
import shutil
import subprocess
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from typing import Optional

from config.settings import DelayMode, ProxyConfig
from proxy.server import ProxyServer

# ------------------------------------------------------------------ #
# Chrome discovery                                                     #
# ------------------------------------------------------------------ #

_CHROME_CANDIDATE_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.join(
        os.path.expanduser("~"),
        r"AppData\Local\Google\Chrome\Application\chrome.exe",
    ),
    "/usr/bin/google-chrome",
    "/usr/bin/chromium-browser",
    "/usr/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]

_CHROME_PROFILE_DIR = os.path.join(
    os.path.expanduser("~"), ".space-proxy-chrome-profile"
)

_MITMPROXY_CERT_PATH = os.path.join(
    os.path.expanduser("~"), ".mitmproxy", "mitmproxy-ca-cert.pem"
)


def _find_chrome() -> Optional[str]:
    for path in _CHROME_CANDIDATE_PATHS:
        if os.path.exists(path):
            return path
    return (
        shutil.which("google-chrome")
        or shutil.which("chromium-browser")
        or shutil.which("chromium")
    )


# ------------------------------------------------------------------ #
# Preset delays (one-way light time, in ms)                           #
# ------------------------------------------------------------------ #

_PRESETS = {
    "No Delay": 0,
    "Low Earth Orbit (~20 ms)": 20,
    "Geostationary Orbit (~250 ms)": 250,
    "Moon (~1 250 ms)": 1250,
    "Mars (min ~182 000 ms)": 182_000,
    "Mars (max ~1 342 000 ms)": 1_342_000,
}

# ------------------------------------------------------------------ #
# Preset bandwidths (down_kbps, up_kbps) — 0 = unlimited              #
# ------------------------------------------------------------------ #

_BW_PRESETS: dict[str, tuple[float, float]] = {
    "Unlimited": (0, 0),
    "Deep Space / Voyager (~1 Kbps)": (1, 1),
    "Lunar Gateway (~64 Kbps / 32 Kbps)": (64, 32),
    "GEO Satellite (~500 Kbps / 128 Kbps)": (500, 128),
    "LEO Satellite (~10 Mbps / 3 Mbps)": (10_000, 3_000),
    "Artemis II O2O Laser — avg (~80 Mbps / 20 Mbps)": (80_000, 20_000),
    "Artemis II O2O Laser — peak (260 Mbps / 20 Mbps)": (260_000, 20_000),
    "Dial-up Modem (56 Kbps)": (56, 33),
    "ISDN (128 Kbps)": (128, 64),
    "3G Mobile (~1.5 Mbps / 384 Kbps)": (1_500, 384),
    "4G LTE (~20 Mbps / 5 Mbps)": (20_000, 5_000),
}


# ------------------------------------------------------------------ #
# Main application                                                     #
# ------------------------------------------------------------------ #


class MainApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Space Proxy Simulator")
        self.root.minsize(640, 620)
        self.root.resizable(True, True)

        self.config = ProxyConfig()
        self.server: Optional[ProxyServer] = None
        self.log_queue: queue.Queue = queue.Queue()
        self.request_count: int = 0

        self._build_ui()
        self._poll_log_queue()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ #
    # UI construction                                                      #
    # ------------------------------------------------------------------ #

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")

        outer = ttk.Frame(self.root, padding=10)
        outer.pack(fill=tk.BOTH, expand=True)

        # Title
        ttk.Label(
            outer,
            text="Space Proxy Simulator",
            font=("Helvetica", 16, "bold"),
        ).pack(pady=(0, 8))

        # ---- Proxy network settings ------------------------------------ #
        net_frame = ttk.LabelFrame(outer, text="Proxy Settings", padding=8)
        net_frame.pack(fill=tk.X, pady=(0, 6))

        row = ttk.Frame(net_frame)
        row.pack(fill=tk.X)

        ttk.Label(row, text="Listen host:").pack(side=tk.LEFT)
        self.host_var = tk.StringVar(value="127.0.0.1")
        ttk.Entry(row, textvariable=self.host_var, width=16).pack(
            side=tk.LEFT, padx=(4, 18)
        )

        ttk.Label(row, text="Port:").pack(side=tk.LEFT)
        self.port_var = tk.StringVar(value="8080")
        ttk.Entry(row, textvariable=self.port_var, width=7).pack(
            side=tk.LEFT, padx=(4, 0)
        )

        # ---- Delay configuration --------------------------------------- #
        delay_frame = ttk.LabelFrame(outer, text="Delay Configuration", padding=8)
        delay_frame.pack(fill=tk.X, pady=(0, 6))

        # Presets row
        preset_row = ttk.Frame(delay_frame)
        preset_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(preset_row, text="Preset:").pack(side=tk.LEFT)
        self.preset_var = tk.StringVar(value=list(_PRESETS.keys())[0])
        preset_menu = ttk.Combobox(
            preset_row,
            textvariable=self.preset_var,
            values=list(_PRESETS.keys()),
            state="readonly",
            width=30,
        )
        preset_menu.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(preset_row, text="Apply Preset", command=self._apply_preset).pack(
            side=tk.LEFT, padx=(8, 0)
        )

        # Mode selector row
        mode_row = ttk.Frame(delay_frame)
        mode_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(mode_row, text="Mode:").pack(side=tk.LEFT)
        self.mode_var = tk.StringVar(value=DelayMode.FIXED)
        for mode, label in (
            (DelayMode.FIXED, "Fixed"),
            (DelayMode.RANDOM, "Random"),
            (DelayMode.GAUSSIAN, "Gaussian"),
        ):
            ttk.Radiobutton(
                mode_row,
                text=label,
                variable=self.mode_var,
                value=mode,
                command=self._on_mode_change,
            ).pack(side=tk.LEFT, padx=8)

        # Fixed delay input
        self._fixed_frame = ttk.Frame(delay_frame)
        ttk.Label(self._fixed_frame, text="Delay (ms):").pack(side=tk.LEFT)
        self.fixed_delay_var = tk.IntVar(value=1000)
        ttk.Spinbox(
            self._fixed_frame,
            from_=0,
            to=3_600_000,
            increment=100,
            textvariable=self.fixed_delay_var,
            width=10,
        ).pack(side=tk.LEFT, padx=(6, 0))

        # Random delay inputs
        self._random_frame = ttk.Frame(delay_frame)
        ttk.Label(self._random_frame, text="Min (ms):").pack(side=tk.LEFT)
        self.rand_min_var = tk.IntVar(value=500)
        ttk.Spinbox(
            self._random_frame,
            from_=0,
            to=3_600_000,
            increment=100,
            textvariable=self.rand_min_var,
            width=10,
        ).pack(side=tk.LEFT, padx=(6, 16))
        ttk.Label(self._random_frame, text="Max (ms):").pack(side=tk.LEFT)
        self.rand_max_var = tk.IntVar(value=2000)
        ttk.Spinbox(
            self._random_frame,
            from_=0,
            to=3_600_000,
            increment=100,
            textvariable=self.rand_max_var,
            width=10,
        ).pack(side=tk.LEFT, padx=(6, 0))

        # Gaussian delay inputs
        self._gauss_frame = ttk.Frame(delay_frame)
        ttk.Label(self._gauss_frame, text="Mean (ms):").pack(side=tk.LEFT)
        self.gauss_mean_var = tk.IntVar(value=1000)
        ttk.Spinbox(
            self._gauss_frame,
            from_=0,
            to=3_600_000,
            increment=100,
            textvariable=self.gauss_mean_var,
            width=10,
        ).pack(side=tk.LEFT, padx=(6, 16))
        ttk.Label(self._gauss_frame, text="Std Dev (ms):").pack(side=tk.LEFT)
        self.gauss_std_var = tk.IntVar(value=200)
        ttk.Spinbox(
            self._gauss_frame,
            from_=0,
            to=3_600_000,
            increment=50,
            textvariable=self.gauss_std_var,
            width=10,
        ).pack(side=tk.LEFT, padx=(6, 0))

        self._on_mode_change()  # show the correct sub-frame

        # ---- Bandwidth throttle ---------------------------------------- #
        bw_frame = ttk.LabelFrame(outer, text="Bandwidth Throttle", padding=8)
        bw_frame.pack(fill=tk.X, pady=(0, 6))

        # Enable checkbox
        self.throttle_enabled_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            bw_frame,
            text="Enable bandwidth throttling",
            variable=self.throttle_enabled_var,
        ).pack(anchor=tk.W, pady=(0, 4))

        # Preset row
        bw_preset_row = ttk.Frame(bw_frame)
        bw_preset_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(bw_preset_row, text="Preset:").pack(side=tk.LEFT)
        self.bw_preset_var = tk.StringVar(value=list(_BW_PRESETS.keys())[0])
        ttk.Combobox(
            bw_preset_row,
            textvariable=self.bw_preset_var,
            values=list(_BW_PRESETS.keys()),
            state="readonly",
            width=36,
        ).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(
            bw_preset_row, text="Apply Preset", command=self._apply_bw_preset
        ).pack(side=tk.LEFT, padx=(8, 0))

        # Down / up inputs
        bw_input_row = ttk.Frame(bw_frame)
        bw_input_row.pack(fill=tk.X)
        ttk.Label(bw_input_row, text="Download (Kbps):").pack(side=tk.LEFT)
        self.download_kbps_var = tk.DoubleVar(value=0.0)
        ttk.Spinbox(
            bw_input_row,
            from_=0,
            to=1_000_000,
            increment=100,
            textvariable=self.download_kbps_var,
            width=10,
        ).pack(side=tk.LEFT, padx=(6, 18))
        ttk.Label(bw_input_row, text="Upload (Kbps):").pack(side=tk.LEFT)
        self.upload_kbps_var = tk.DoubleVar(value=0.0)
        ttk.Spinbox(
            bw_input_row,
            from_=0,
            to=1_000_000,
            increment=100,
            textvariable=self.upload_kbps_var,
            width=10,
        ).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(
            bw_frame,
            text="0 = unlimited  |  1 Kbps = 125 bytes/s",
            foreground="gray",
            font=("Helvetica", 8),
        ).pack(anchor=tk.W, pady=(4, 0))
        btn_frame = ttk.Frame(outer)
        btn_frame.pack(fill=tk.X, pady=(0, 6))

        self.toggle_btn = ttk.Button(
            btn_frame, text="Start Proxy", command=self._toggle_proxy, width=14
        )
        self.toggle_btn.pack(side=tk.LEFT, padx=(0, 6))

        ttk.Button(
            btn_frame, text="Apply Settings", command=self._apply_settings, width=14
        ).pack(side=tk.LEFT, padx=(0, 6))

        ttk.Button(
            btn_frame, text="Launch Chrome", command=self._launch_chrome, width=14
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.cert_btn = ttk.Button(
            btn_frame, text="Install CA Cert", command=self._install_cert, width=14
        )
        self.cert_btn.pack(side=tk.LEFT)

        # Disable the cert button immediately if already installed.
        self._refresh_cert_button()

        # ---- Request log ----------------------------------------------- #
        log_frame = ttk.LabelFrame(outer, text="Request Log", padding=4)
        log_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

        log_header = ttk.Frame(log_frame)
        log_header.pack(fill=tk.X)
        ttk.Label(
            log_header,
            text=f"{'#':<5}  {'Method':<8}  {'Req→':>8}ms  {'Up↑':>8}ms  {'Resp←':>8}ms  {'Dn↓':>8}ms  {'RTT':>8}ms  {'Dn':>7}B   URL",
            font=("Courier", 9, "bold"),
        ).pack(side=tk.LEFT)
        ttk.Button(
            log_header, text="Clear", command=self._clear_log, width=6
        ).pack(side=tk.RIGHT)

        self.log_text = scrolledtext.ScrolledText(
            log_frame,
            height=14,
            wrap=tk.NONE,
            font=("Courier", 9),
            state=tk.DISABLED,
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # ---- Status bar ------------------------------------------------ #
        self.status_var = tk.StringVar(value="Ready — proxy is stopped.")
        ttk.Label(
            outer,
            textvariable=self.status_var,
            relief=tk.SUNKEN,
            anchor=tk.W,
            padding=(4, 2),
        ).pack(fill=tk.X, side=tk.BOTTOM)

    # ------------------------------------------------------------------ #
    # Mode switching                                                        #
    # ------------------------------------------------------------------ #

    def _on_mode_change(self) -> None:
        self._fixed_frame.pack_forget()
        self._random_frame.pack_forget()
        self._gauss_frame.pack_forget()
        mode = self.mode_var.get()
        if mode == DelayMode.FIXED:
            self._fixed_frame.pack(fill=tk.X)
        elif mode == DelayMode.RANDOM:
            self._random_frame.pack(fill=tk.X)
        elif mode == DelayMode.GAUSSIAN:
            self._gauss_frame.pack(fill=tk.X)

    # ------------------------------------------------------------------ #
    # Settings                                                             #
    # ------------------------------------------------------------------ #

    def _apply_preset(self) -> None:
        name = self.preset_var.get()
        ms = _PRESETS.get(name, 0)
        self.mode_var.set(DelayMode.FIXED)
        self._on_mode_change()
        self.fixed_delay_var.set(ms)
        self.status_var.set(f"Preset applied: {name}")

    def _apply_bw_preset(self) -> None:
        name = self.bw_preset_var.get()
        down, up = _BW_PRESETS.get(name, (0, 0))
        self.download_kbps_var.set(down)
        self.upload_kbps_var.set(up)
        if down > 0 or up > 0:
            self.throttle_enabled_var.set(True)
        self.status_var.set(f"Bandwidth preset applied: {name}")

    def _apply_settings(self) -> None:
        try:
            host = self.host_var.get().strip()
            port = int(self.port_var.get().strip())
            if not (1 <= port <= 65535):
                raise ValueError("Port out of range")
        except ValueError as exc:
            messagebox.showerror("Invalid Settings", f"Invalid host/port: {exc}")
            return

        proxy_running = self.server is not None and self.server.running
        host_port_changed = (
            host != self.config.host or port != self.config.port
        )

        if proxy_running and host_port_changed:
            messagebox.showwarning(
                "Restart Required",
                "Host/port changes require stopping and restarting the proxy.\n"
                "Stop the proxy, then click Apply Settings, then Start again.",
            )
            # Revert the UI fields to the currently active values.
            self.host_var.set(self.config.host)
            self.port_var.set(str(self.config.port))
            return

        self.config.host = host
        self.config.port = port
        self.config.delay_mode = self.mode_var.get()

        try:
            self.config.delay_ms = self.fixed_delay_var.get()
            self.config.delay_min_ms = self.rand_min_var.get()
            self.config.delay_max_ms = self.rand_max_var.get()
            self.config.delay_mean_ms = self.gauss_mean_var.get()
            self.config.delay_std_ms = self.gauss_std_var.get()
        except (tk.TclError, ValueError) as exc:
            messagebox.showerror("Invalid Settings", f"Invalid delay value: {exc}")
            return

        try:
            self.config.throttle_enabled = self.throttle_enabled_var.get()
            self.config.download_kbps = self.download_kbps_var.get()
            self.config.upload_kbps = self.upload_kbps_var.get()
        except (tk.TclError, ValueError) as exc:
            messagebox.showerror("Invalid Settings", f"Invalid bandwidth value: {exc}")
            return

        status = (
            f"Settings applied — mode: {self.config.delay_mode}  "
            f"host: {self.config.host}:{self.config.port}"
        )
        if proxy_running:
            status += "  (delay changes active immediately)"
        self.status_var.set(status)

    # ------------------------------------------------------------------ #
    # Proxy lifecycle                                                       #
    # ------------------------------------------------------------------ #

    def _toggle_proxy(self) -> None:
        if self.server and self.server.running:
            self._stop_proxy()
        else:
            self._apply_settings()
            self._start_proxy()

    def _start_proxy(self) -> None:
        self.config.enabled = True
        self.server = ProxyServer(self.config, log_callback=self._on_request_logged)
        self.server.start()
        self.status_var.set(
            f"Starting proxy on {self.config.host}:{self.config.port} …"
        )
        self.toggle_btn.config(state=tk.DISABLED)
        self.root.after(400, lambda: self._check_startup(retries=0))

    def _check_startup(self, retries: int = 0) -> None:
        if self.server is None:
            return

        if self.server.error:
            self.config.enabled = False
            self.toggle_btn.config(text="Start Proxy", state=tk.NORMAL)
            self.status_var.set(f"Error: {self.server.error}")
            messagebox.showerror(
                "Proxy Failed to Start",
                f"Could not start proxy:\n\n{self.server.error}",
            )
            return

        if self.server.running:
            self.toggle_btn.config(text="Stop Proxy", state=tk.NORMAL)
            self.root.title(
                f"Space Proxy Simulator — {self.config.host}:{self.config.port}"
            )
            self.status_var.set(
                f"Proxy running on {self.config.host}:{self.config.port}"
                f"  |  delay mode: {self.config.delay_mode}"
            )
            return

        if retries >= 30:  # ~6 seconds
            self.config.enabled = False
            self.toggle_btn.config(text="Start Proxy", state=tk.NORMAL)
            self.status_var.set("Timed out waiting for proxy to start.")
            messagebox.showerror("Proxy Timeout", "Proxy did not start within 6 seconds.")
            return

        self.root.after(200, lambda: self._check_startup(retries + 1))

    def _stop_proxy(self) -> None:
        if self.server:
            self.server.stop()
        self.config.enabled = False
        self.toggle_btn.config(text="Stopping…", state=tk.DISABLED)
        self.root.title("Space Proxy Simulator")
        self.status_var.set("Stopping proxy…")
        self.root.after(200, self._poll_until_stopped)

    def _poll_until_stopped(self, retries: int = 0) -> None:
        if self.server is None or not self.server.running:
            # Thread may still be alive for a moment; join with a short wait.
            if self.server is not None:
                self.server.wait_stopped(timeout=0.1)
            self.server = None
            self.toggle_btn.config(text="Start Proxy", state=tk.NORMAL)
            self.status_var.set("Proxy stopped.")
            return
        if retries >= 40:  # 8 seconds max
            self.server = None
            self.toggle_btn.config(text="Start Proxy", state=tk.NORMAL)
            self.status_var.set("Warning: proxy may not have stopped cleanly.")
            return
        self.root.after(200, lambda: self._poll_until_stopped(retries + 1))

    # ------------------------------------------------------------------ #
    # Request logging (cross-thread)                                        #
    # ------------------------------------------------------------------ #

    def _on_request_logged(
        self,
        method: str,
        url: str,
        req_delay_ms: int,
        upload_throttle_ms: int,
        upload_bytes: int,
        resp_delay_ms: int,
        download_throttle_ms: int,
        download_bytes: int,
    ) -> None:
        """Called from the proxy thread — enqueue only, never touch widgets."""
        self.log_queue.put(
            (method, url, req_delay_ms, upload_throttle_ms, upload_bytes,
             resp_delay_ms, download_throttle_ms, download_bytes)
        )

    def _poll_log_queue(self) -> None:
        try:
            while True:
                (
                    method, url,
                    req_ms, up_ms, up_b,
                    resp_ms, dn_ms, dn_b,
                ) = self.log_queue.get_nowait()
                self.request_count += 1
                rtt = req_ms + up_ms + resp_ms + dn_ms
                line = (
                    f"{self.request_count:<5}  {method:<8}  "
                    f"{req_ms:>8}   {up_ms:>8}   {resp_ms:>8}   "
                    f"{dn_ms:>8}   {rtt:>8}   {dn_b:>7}   {url}\n"
                )
                self._append_log(line)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_log_queue)

    def _append_log(self, text: str) -> None:
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, text)
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self.log_text.config(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state=tk.DISABLED)
        self.request_count = 0

    # ------------------------------------------------------------------ #
    # Chrome launcher                                                       #
    # ------------------------------------------------------------------ #

    def _launch_chrome(self) -> None:
        chrome = _find_chrome()
        if not chrome:
            messagebox.showerror(
                "Chrome Not Found",
                "Could not locate Google Chrome.\n"
                "Please ensure Chrome is installed and on PATH.",
            )
            return

        host = self.host_var.get().strip()
        port = self.port_var.get().strip()

        try:
            subprocess.Popen(
                [
                    chrome,
                    f"--proxy-server=http://{host}:{port}",
                    f"--user-data-dir={_CHROME_PROFILE_DIR}",
                ]
            )
        except OSError as exc:
            messagebox.showerror("Launch Error", str(exc))
            return

        self.status_var.set(
            f"Chrome launched  →  proxy http://{host}:{port}  "
            f"(profile: {_CHROME_PROFILE_DIR})"
        )

    # ------------------------------------------------------------------ #
    # CA certificate installer                                              #
    # ------------------------------------------------------------------ #

    def _is_cert_installed(self) -> bool:
        """Return True if the mitmproxy CA is already trusted on this system."""
        if platform.system() != "Windows":
            return False  # fallback: always show button on non-Windows
        try:
            result = subprocess.run(
                ["certutil", "-store", "-user", "Root"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return "mitmproxy" in result.stdout.lower()
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _refresh_cert_button(self) -> None:
        if self._is_cert_installed():
            self.cert_btn.config(state=tk.DISABLED)
            self.cert_btn.config(text="CA Cert Installed")
        else:
            self.cert_btn.config(state=tk.NORMAL)
            self.cert_btn.config(text="Install CA Cert")

    def _install_cert(self) -> None:
        if not os.path.exists(_MITMPROXY_CERT_PATH):
            # Generate the CA certificate without needing to start the proxy.
            try:
                from pathlib import Path
                from mitmproxy.certs import CertStore

                cert_dir = Path(_MITMPROXY_CERT_PATH).parent
                cert_dir.mkdir(parents=True, exist_ok=True)
                CertStore.create_store(cert_dir, "mitmproxy", 2048)
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror(
                    "Certificate Generation Failed",
                    f"Could not generate mitmproxy CA certificate:\n\n{exc}",
                )
                return

        system = platform.system()
        try:
            if system == "Windows":
                result = subprocess.run(
                    ["certutil", "-addstore", "-user", "Root", _MITMPROXY_CERT_PATH],
                    check=True,
                    capture_output=True,
                )
                messagebox.showinfo(
                    "Certificate Installed",
                    "mitmproxy CA certificate added to the current user's "
                    "Trusted Root store.\n\nRestart Chrome to pick up the change.",
                )
                self._refresh_cert_button()
            elif system == "Darwin":
                subprocess.run(
                    [
                        "security",
                        "add-trusted-cert",
                        "-d",
                        "-r",
                        "trustRoot",
                        "-k",
                        os.path.expanduser("~/Library/Keychains/login.keychain"),
                        _MITMPROXY_CERT_PATH,
                    ],
                    check=True,
                    capture_output=True,
                )
                messagebox.showinfo(
                    "Certificate Installed",
                    "mitmproxy CA certificate installed.\n\nRestart Chrome.",
                )
            else:
                messagebox.showinfo(
                    "Manual Installation Required",
                    f"Linux detected.\n\n"
                    f"Install the certificate manually:\n\n"
                    f"  {_MITMPROXY_CERT_PATH}\n\n"
                    "In Chrome: Settings → Privacy → Manage Certificates → Authorities → Import",
                )
        except subprocess.CalledProcessError as exc:
            stderr = exc.stderr.decode(errors="replace") if exc.stderr else str(exc)
            messagebox.showerror("Installation Failed", stderr)
        except FileNotFoundError as exc:
            messagebox.showerror(
                "Installation Failed",
                f"Required system tool not found: {exc}\n\nPlease install manually.",
            )

    # ------------------------------------------------------------------ #
    # Shutdown                                                             #
    # ------------------------------------------------------------------ #

    def _on_close(self) -> None:
        if self.server and self.server.running:
            self.server.stop()
        self.root.destroy()
