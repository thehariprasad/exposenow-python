import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import exposenow
from exposenow import APIError

DEVICE = {"name": "pi", "status": "online", "last_seen": None, "created": "2026-01-01T00:00:00Z"}
ENROLL = {"name": "pi", "enroll_code": "ABC", "expires_in": 600, "enroll_command": "ssh x enroll ABC"}


class H(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if obj is not None:
            self.wfile.write(json.dumps(obj).encode())

    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode() if n else ""
        H.seen.append((self.command, self.path, self.headers.get("Authorization"), body))
        if self.headers.get("Authorization") != "Bearer good":
            return self._send(401, {"error": "invalid API key"})
        r = (self.command, self.path)
        if r == ("GET", "/api/v1/account"):
            self._send(200, {"plan": "fleet", "email": "a@b.c", "email_verified": True, "devices": {"used": 1, "limit": 10}})
        elif r == ("GET", "/api/v1/devices"):
            self._send(200, {"devices": [DEVICE]})
        elif r == ("GET", "/api/v1/devices/pi"):
            self._send(200, DEVICE)
        elif r == ("POST", "/api/v1/devices"):
            self._send(409 if '"dup"' in body else 201, {"error": "taken"} if '"dup"' in body else ENROLL)
        elif r == ("POST", "/api/v1/devices/pi/enroll-code"):
            self._send(200, ENROLL)
        elif r == ("DELETE", "/api/v1/devices/pi"):
            self.send_response(204)
            self.end_headers()
        else:
            self._send(404, {"error": "no such endpoint"})

    do_GET = do_POST = do_DELETE = _go


@pytest.fixture
def base():
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % s.server_port
    s.shutdown()


def test_account_and_devices(base):
    c = exposenow.Client("good", base_url=base)
    a = c.account()
    assert (a.plan, a.devices_used, a.devices_limit) == ("fleet", 1, 10)
    assert c.devices.list()[0].name == "pi"
    assert c.devices.get("pi").status == "online"
    assert c.devices.create("pi").enroll_code == "ABC"
    assert c.devices.enroll_code("pi").expires_in == 600
    assert c.devices.delete("pi") is None


def test_errors(base):
    with pytest.raises(APIError) as e:
        exposenow.Client("bad", base_url=base).account()
    assert e.value.status == 401 and "invalid API key" in str(e.value)
    with pytest.raises(APIError) as e:
        exposenow.Client("good", base_url=base).devices.create("dup")
    assert e.value.status == 409


def test_env_key(monkeypatch, base):
    monkeypatch.delenv("EXPOSENOW_API_KEY", raising=False)
    with pytest.raises(ValueError):
        exposenow.Client(base_url=base)
    monkeypatch.setenv("EXPOSENOW_API_KEY", "good")
    assert exposenow.Client(base_url=base).account().plan == "fleet"


def test_unreachable():
    with pytest.raises(APIError) as e:
        exposenow.Client("good", base_url="http://127.0.0.1:1", timeout=2).account()
    assert e.value.status == 0
