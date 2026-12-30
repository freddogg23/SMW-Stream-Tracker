"""Start and recover the local SNI bridge for Windows RetroArch tracking."""
from __future__ import annotations

from dataclasses import dataclass
from ipaddress import ip_address
import os
from pathlib import Path
import subprocess
import threading
import time
from urllib.parse import urlsplit

try:
    import psutil
except ImportError:  # Source installs without Windows process support.
    psutil = None

from smw_rom_identity import retroarch_content


# Help > Test Selected Platform may be probing at the same time as the worker.
_service_lock = threading.Lock()
_last_start: dict[Path, float] = {}
_last_restart: dict[Path, float] = {}
_LOCAL = {"127.0.0.1", "localhost", "::1"}
BRIDGE_PORT = 23074


@dataclass(frozen=True)
class Target:
    executable: Path
    retroarch_port: int


def local_target(config, bridge_url, candidates) -> Target | None:
    """Only manage an installed local SNI on the standard connection service."""
    if psutil is None or config.get("selected_platform") != "RetroArch":
        return None
    try:
        url = urlsplit(bridge_url)
        port = int(config.get("retroarch_port", 55355))
        if (url.scheme != "ws" or url.hostname not in _LOCAL or url.port != BRIDGE_PORT
                or url.path not in ("", "/") or url.username is not None
                or not 0 < port <= 65535):
            return None
    except (TypeError, ValueError):
        return None
    if (str(config.get("retroarch_host") or "127.0.0.1").strip().lower() not in _LOCAL
            or config.get("connection_service_preference") == "QUsb2Snes"):
        return None
    for name, value in candidates:
        path = Path(value)
        if (name == "SNI" and path.name.lower() == "sni.exe"
                and path.is_absolute() and path.is_file()):
            return Target(path, port)
    return None


def _instance(target: Target):
    """Never take over a different SNI installation or another user's process."""
    user = psutil.Process().username()
    for proc in psutil.process_iter(["name"]):
        if (proc.info.get("name") or "").lower() != "sni.exe":
            continue
        try:
            if proc.username() != user:
                continue
            if not target.executable.samefile(proc.exe()):
                raise RuntimeError("Another copy of SNI is running. Check the SNI path in Settings > Platform.")
            return proc
        except psutil.NoSuchProcess:
            continue
    return None


def _launch(target: Target) -> None:
    env = os.environ.copy()
    env.setdefault("SNI_RETROARCH_HOSTS", f"127.0.0.1:{target.retroarch_port}")
    subprocess.Popen(
        [str(target.executable)], cwd=str(target.executable.parent), env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    _last_start[target.executable] = time.monotonic()


def ensure_running(target: Target, wanted) -> bool:
    with _service_lock:
        if time.monotonic() - _last_start.get(target.executable, -float("inf")) < 10:
            return False
        if _instance(target) is not None or not wanted():
            return False
        _launch(target)
        return True


def _endpoint(address):
    ip = ip_address(address[0])
    return (getattr(ip, "ipv4_mapped", None) or ip, address[1])


def _exclusive_owner(proc, ws) -> bool:
    # Match the server half of this exact loopback socket. A process name
    # or an open port alone cannot tell us which bridge answered DeviceList.
    peer = _endpoint(ws.sock.getpeername())
    client = _endpoint(ws.sock.getsockname())
    if peer[1] != BRIDGE_PORT or not peer[0].is_loopback or not client[0].is_loopback:
        return False
    connections = proc.net_connections(kind="tcp")
    listening = {c.laddr[1] for c in connections if c.status == psutil.CONN_LISTEN}
    clients = [(_endpoint(c.laddr), _endpoint(c.raddr)) for c in connections
               if c.status == psutil.CONN_ESTABLISHED and c.laddr[1] in listening]
    if (peer, client) not in clients:
        return False
    if len(clients) != 1:
        raise RuntimeError("Another client is using SNI. Waiting for RetroArch without restarting SNI.")
    return True


class Recovery:
    """Debounce device discovery and attempt one restart per missing game."""
    def __init__(self):
        self.missing = None
        self.attempted = None

    def connected(self):
        self.missing = None
        self.attempted = None

    def restart_if_needed(self, target: Target, status: str, ws, wanted, log) -> bool:
        name, crc, empty = retroarch_content(status)
        if not name:
            self.missing = None
            if empty:
                self.attempted = None
            return False
        key = target, name, crc
        if self.missing != key:
            self.missing = key
            return False
        if self.attempted == key:
            return False
        with _service_lock:
            path = target.executable
            if time.monotonic() - _last_restart.get(path, -float("inf")) < 60:
                return False
            try:
                proc = _instance(target)
                if proc is None or not _exclusive_owner(proc, ws):
                    raise RuntimeError(
                        "RetroArch is running, but the connection could not be matched to SNI. "
                        "If QUsb2Snes is running, exit it and try Refresh."
                    )
                if not proc.is_running() or not wanted():
                    return False
                self.attempted = key
                _last_restart[path] = time.monotonic()
                log("RetroArch is running but missing from SNI. Restarting SNI…")
                proc.terminate()
                proc.wait(timeout=4)
            except psutil.AccessDenied as exc:
                raise RuntimeError("Windows denied access to SNI. Quit SNI from the tray and try Refresh.") from exc
            except psutil.TimeoutExpired as exc:
                raise RuntimeError("SNI is still closing. Waiting to reconnect…") from exc
            # Restore the bridge even if tracking stopped during the wait.
            if _instance(target) is None:
                _launch(target)
            return True
