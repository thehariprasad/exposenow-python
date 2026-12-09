"""Tunnels: run the system ``ssh`` client against exposenow.net and read back the public address."""

from __future__ import annotations

import atexit
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Callable, List, Optional

DEFAULT_HOST = "exposenow.net"

_HTTP_RE = re.compile(r"Forwarding HTTP traffic from (https?://\S+)")
_TCP_RE = re.compile(r"Forwarding TCP connections from (\S+):(\d+)")
_NAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


_DEFAULT_KEYS = ("id_ed25519", "id_ecdsa", "id_rsa", "id_dsa", "id_ecdsa_sk", "id_ed25519_sk")


def _has_default_key() -> bool:
    d = os.path.join(os.path.expanduser("~"), ".ssh")
    return any(os.path.isfile(os.path.join(d, n)) for n in _DEFAULT_KEYS)


def _own_key(ssh: str) -> str:
    """The package's own key, made on first use, for machines that have none (notebooks, containers)."""
    d = os.path.join(os.path.expanduser("~"), ".config", "exposenow")
    path = os.path.join(d, "id_ed25519")
    if os.path.isfile(path):
        return path
    keygen = os.path.join(os.path.dirname(shutil.which(ssh) or ssh), "ssh-keygen")
    if not (os.path.isfile(keygen) or os.path.isfile(keygen + ".exe")):
        keygen = "ssh-keygen"
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        subprocess.run(
            [keygen, "-q", "-t", "ed25519", "-N", "", "-C", "exposenow", "-f", path],
            check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, universal_newlines=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise TunnelError(
            "no ssh key was found and one could not be created (%s). Create one with: ssh-keygen -t ed25519" % exc
        ) from None
    return path


class TunnelError(RuntimeError):
    """The tunnel could not be opened."""


class Tunnel:
    """A running tunnel. Use :func:`tunnel` / :func:`connect` / :func:`tcp` to create one.

    Attributes:
        url: public https address (HTTP tunnels), else ``None``.
        host, port: public address of a TCP tunnel, else ``None``.
        address: ``url`` for HTTP, ``host:port`` for TCP.
        messages: lines the server printed (for example plan notes).
    """

    def __init__(
        self,
        local_port: int,
        *,
        kind: str = "http",
        name: Optional[str] = None,
        local_host: str = "localhost",
        remote_port: Optional[int] = None,
        host: str = DEFAULT_HOST,
        key_path: Optional[str] = None,
        ssh: str = "ssh",
        auto_key: bool = True,
        ssh_port: Optional[int] = None,
        reconnect: bool = True,
        timeout: float = 30.0,
        extra_args: Optional[List[str]] = None,
        on_reconnect: Optional[Callable[["Tunnel"], None]] = None,
    ) -> None:
        if kind not in ("http", "tcp"):
            raise ValueError("kind must be 'http' or 'tcp'")
        if not (isinstance(local_port, int) and 0 < local_port < 65536):
            raise ValueError("local_port must be an integer between 1 and 65535")
        if name is not None:
            name = name.lower()
            if kind != "http":
                raise ValueError("name only applies to HTTP tunnels")
            if not _NAME_RE.match(name):
                raise ValueError("name may use letters, digits and hyphens only")
        self.local_port = local_port
        self.kind = kind
        self.name = name
        self.local_host = local_host
        self.remote_port = remote_port or local_port
        self.server = host
        self.key_path = key_path
        self.ssh = ssh
        self.auto_key = auto_key
        self.generated_key = False
        self.ssh_port = ssh_port
        self.reconnect = reconnect
        self.timeout = timeout
        self.extra_args = list(extra_args or [])
        self.on_reconnect = on_reconnect

        self.url: Optional[str] = None
        self.host: Optional[str] = None
        self.port: Optional[int] = None
        self.messages: List[str] = []

        self._proc: Optional[subprocess.Popen] = None
        self._ready = threading.Event()
        self._error: Optional[str] = None
        self._closing = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._started = False

    # ----------------------------------------------------------------- public

    @property
    def address(self) -> Optional[str]:
        if self.url:
            return self.url
        if self.host and self.port:
            return "%s:%d" % (self.host, self.port)
        return None

    @property
    def closed(self) -> bool:
        return self._closing.is_set()

    def is_alive(self) -> bool:
        p = self._proc
        return p is not None and p.poll() is None

    def start(self) -> "Tunnel":
        """Open the tunnel and wait until the public address is known."""
        if self._started:
            return self
        self._started = True
        if shutil.which(self.ssh) is None and not os.path.isfile(self.ssh):
            raise TunnelError(
                "the ssh client was not found. Install OpenSSH (Windows: Settings > Optional features > OpenSSH Client; "
                "Debian/Ubuntu: apt install openssh-client)."
            )
        if not self.key_path and self.auto_key and not _has_default_key():
            self.key_path = _own_key(self.ssh)
            self.generated_key = True
        self._thread = threading.Thread(target=self._run, name="exposenow-tunnel", daemon=True)
        self._thread.start()
        atexit.register(self.close)
        if not self._ready.wait(self.timeout):
            self.close()
            raise TunnelError("timed out waiting for the tunnel to open" + self._tail())
        if self._error:
            self.close()
            raise TunnelError(self._error)
        return self

    def close(self) -> None:
        """Close the tunnel. Safe to call more than once."""
        self._closing.set()
        self._ready.set()
        self._stop_proc()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=5)
        try:
            atexit.unregister(self.close)
        except Exception:  # pragma: no cover
            pass

    def wait(self) -> None:
        """Block until the tunnel is closed (Ctrl+C closes it)."""
        try:
            while not self._closing.wait(0.5):
                pass
        except KeyboardInterrupt:
            self.close()

    def __enter__(self) -> "Tunnel":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return "<Tunnel %s -> localhost:%d%s>" % (self.address or "connecting", self.local_port, " closed" if self.closed else "")

    # ---------------------------------------------------------------- internal

    def _command(self) -> List[str]:
        if self.kind == "tcp":
            spec = "%d:%s:%d" % (self.remote_port, self.local_host, self.local_port)
        elif self.name:
            spec = "%s:80:%s:%d" % (self.name, self.local_host, self.local_port)
        else:
            spec = "80:%s:%d" % (self.local_host, self.local_port)
        cmd = [
            self.ssh,
            "-T",
            "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=3",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "BatchMode=yes",
        ]
        if self.key_path:
            cmd += ["-i", os.path.expanduser(self.key_path), "-o", "IdentitiesOnly=yes"]
        if self.ssh_port:
            cmd += ["-p", str(self.ssh_port)]
        cmd += self.extra_args
        cmd += ["-R", spec, self.server]
        return cmd

    def _tail(self) -> str:
        text = "\n".join(self.messages[-5:]).strip()
        return (": " + text) if text else ""

    def _stop_proc(self) -> None:
        with self._lock:
            p = self._proc
        if p is None:
            return
        try:
            if p.stdin:
                p.stdin.close()
        except Exception:
            pass
        if p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass

    def _run(self) -> None:
        delay = 1.0
        first = True
        while not self._closing.is_set():
            began = time.monotonic()
            try:
                proc = subprocess.Popen(
                    self._command(),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    universal_newlines=True,
                    bufsize=1,
                )
            except OSError as exc:
                self._fail("could not start ssh: %s" % exc)
                return
            with self._lock:
                self._proc = proc
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                self._line(line, first)
            proc.wait()
            if self._closing.is_set():
                return
            if first and not self.address:
                hint = " (the server needs an SSH key: pass key_path=, or leave auto_key=True)" if "Permission denied" in self._tail() else ""
                self._fail("ssh exited (code %s) before the tunnel opened%s%s" % (proc.returncode, self._tail(), hint))
                return
            first = False
            if not self.reconnect:
                self._closing.set()
                return
            if time.monotonic() - began > 60:
                delay = 1.0
            self._closing.wait(delay)
            delay = min(delay * 2, 30.0)
            if self.on_reconnect and not self._closing.is_set():
                try:
                    self.on_reconnect(self)
                except Exception:
                    pass

    def _line(self, line: str, first: bool) -> None:
        m = _HTTP_RE.search(line)
        if m:
            self.url = m.group(1)
            self._ready.set()
            return
        m = _TCP_RE.search(line)
        if m:
            self.host, self.port = m.group(1), int(m.group(2))
            self._ready.set()
            return
        if line not in self.messages:
            self.messages.append(line)
            del self.messages[:-50]

    def _fail(self, msg: str) -> None:
        self._error = msg
        self._closing.set()
        self._ready.set()


def tunnel(port: int, *, name: Optional[str] = None, **kw: object) -> Tunnel:
    """Open an HTTPS tunnel to a local port. Use as a context manager or call ``.close()``.

    >>> with exposenow.tunnel(3000) as t:
    ...     print(t.url)
    """
    return Tunnel(port, kind="http", name=name, **kw)  # type: ignore[arg-type]


def connect(port: int, *, name: Optional[str] = None, **kw: object) -> Tunnel:
    """Like :func:`tunnel` but already started."""
    return tunnel(port, name=name, **kw).start()


def tcp(port: int, *, remote_port: Optional[int] = None, **kw: object) -> Tunnel:
    """A raw TCP tunnel (needs an SSH key; the server picks a public port).

    >>> with exposenow.tcp(5432) as t:
    ...     print(t.host, t.port)
    """
    return Tunnel(port, kind="tcp", remote_port=remote_port, **kw)  # type: ignore[arg-type]


class _AsyncTunnel:
    def __init__(self, t: Tunnel) -> None:
        self._t = t

    async def __aenter__(self) -> Tunnel:
        import asyncio

        await asyncio.get_event_loop().run_in_executor(None, self._t.start)
        return self._t

    async def __aexit__(self, *exc: object) -> None:
        import asyncio

        await asyncio.get_event_loop().run_in_executor(None, self._t.close)


def atunnel(port: int, *, name: Optional[str] = None, **kw: object) -> _AsyncTunnel:
    """Async context manager version of :func:`tunnel`.

    >>> async with exposenow.atunnel(8000) as t:
    ...     print(t.url)
    """
    return _AsyncTunnel(tunnel(port, name=name, **kw))


def atcp(port: int, **kw: object) -> _AsyncTunnel:
    """Async context manager version of :func:`tcp`."""
    return _AsyncTunnel(tcp(port, **kw))
