"""Command line: ``exposenow 3000``, ``exposenow tcp 5432``, ``exposenow devices list``."""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import __version__
from ._client import APIError, Client
from ._tunnel import Tunnel, TunnelError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="exposenow", description="Expose a local port with exposenow.net.")
    p.add_argument("--version", action="version", version="exposenow " + __version__)
    sub = p.add_subparsers(dest="cmd")

    def tun(name: str, help: str) -> argparse.ArgumentParser:
        s = sub.add_parser(name, help=help)
        s.add_argument("port", type=int, help="local port")
        s.add_argument("-i", "--key", help="ssh private key to use")
        s.add_argument("--host", default="exposenow.net", help="server (default exposenow.net)")
        s.add_argument("--local-host", default="localhost")
        s.add_argument("--no-reconnect", action="store_true")
        return s

    h = tun("http", "HTTPS tunnel (also: exposenow PORT)")
    h.add_argument("-n", "--name", help="custom subdomain (paid plans)")
    t = tun("tcp", "raw TCP tunnel (needs an ssh key)")
    t.add_argument("--remote-port", type=int)

    for cmd in ("account", "devices"):
        s = sub.add_parser(cmd, help="fleet API: " + cmd)
        s.add_argument("--api-key", help="or set EXPOSENOW_API_KEY")
        s.add_argument("--base-url", default="https://exposenow.net")
        if cmd == "devices":
            s.add_argument("action", choices=["list", "create", "get", "delete", "enroll-code"])
            s.add_argument("name", nargs="?")
    return p


def _tunnel(a: argparse.Namespace) -> int:
    kw = dict(key_path=a.key, host=a.host, local_host=a.local_host, reconnect=not a.no_reconnect)
    if a.cmd == "tcp":
        t = Tunnel(a.port, kind="tcp", remote_port=a.remote_port, **kw)
    else:
        t = Tunnel(a.port, kind="http", name=a.name, **kw)
    try:
        t.start()
    except TunnelError as e:
        print("exposenow: %s" % e, file=sys.stderr)
        return 1
    print("Forwarding %s -> %s:%d" % (t.address, a.local_host, a.port))
    for m in t.messages:
        print(m)
    print("Press Ctrl+C to close the tunnel.")
    t.wait()
    return 0


def _api(a: argparse.Namespace) -> int:
    try:
        c = Client(a.api_key, base_url=a.base_url)
        if a.cmd == "account":
            x = c.account()
            print("%s  plan=%s  devices=%d/%d" % (x.email, x.plan, x.devices_used, x.devices_limit))
            return 0
        if a.action == "list":
            for d in c.devices.list():
                print("%-24s %s" % (d.name, d.status))
            return 0
        if not a.name:
            print("exposenow: a device name is required", file=sys.stderr)
            return 2
        if a.action == "get":
            d = c.devices.get(a.name)
            print("%s  %s  last_seen=%s" % (d.name, d.status, d.last_seen))
        elif a.action == "delete":
            c.devices.delete(a.name)
            print("deleted %s" % a.name)
        else:
            e = c.devices.create(a.name) if a.action == "create" else c.devices.enroll_code(a.name)
            print("Run on the device (code valid %d s):\n  %s" % (e.expires_in, e.enroll_command))
        return 0
    except (APIError, ValueError) as e:
        print("exposenow: %s" % e, file=sys.stderr)
        return 1


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0].isdigit():
        argv.insert(0, "http")
    p = _parser()
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 2
    try:
        return _tunnel(a) if a.cmd in ("http", "tcp") else _api(a)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
