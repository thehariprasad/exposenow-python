"""Client for the exposenow fleet API (https://exposenow.net/docs/api). Standard library only."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

DEFAULT_BASE_URL = "https://exposenow.net"


class APIError(Exception):
    """The API answered with an error."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__("%d: %s" % (status, message))
        self.status = status
        self.message = message


@dataclass
class Account:
    plan: str
    email: str
    email_verified: bool
    devices_used: int
    devices_limit: int


@dataclass
class Device:
    name: str
    status: str  # "online", "offline" or "pending"
    last_seen: Optional[str]
    created: Optional[str]


@dataclass
class Enrollment:
    name: str
    enroll_code: str
    expires_in: int
    enroll_command: str


def _device(d: Dict[str, Any]) -> Device:
    return Device(d["name"], d.get("status", ""), d.get("last_seen"), d.get("created"))


def _enroll(d: Dict[str, Any]) -> Enrollment:
    return Enrollment(d["name"], d["enroll_code"], int(d["expires_in"]), d["enroll_command"])


class Devices:
    def __init__(self, client: "Client") -> None:
        self._c = client

    def list(self) -> List[Device]:
        return [_device(d) for d in self._c._request("GET", "/api/v1/devices")["devices"]]

    def get(self, name: str) -> Device:
        return _device(self._c._request("GET", "/api/v1/devices/" + urllib.parse.quote(name, safe="")))

    def create(self, name: str) -> Enrollment:
        """Add a device. Returns the one-time enrol code and the command to run on the device."""
        return _enroll(self._c._request("POST", "/api/v1/devices", {"name": name}))

    def enroll_code(self, name: str) -> Enrollment:
        """A fresh enrol code for a device that has not enrolled yet."""
        return _enroll(self._c._request("POST", "/api/v1/devices/%s/enroll-code" % urllib.parse.quote(name, safe="")))

    def delete(self, name: str) -> None:
        self._c._request("DELETE", "/api/v1/devices/" + urllib.parse.quote(name, safe=""))


class Client:
    """>>> c = exposenow.Client("enx_live_...")   # or set EXPOSENOW_API_KEY
    >>> c.account().plan
    'fleet'
    >>> c.devices.create("garage-pi").enroll_command
    """

    def __init__(self, api_key: Optional[str] = None, *, base_url: str = DEFAULT_BASE_URL, timeout: float = 20.0) -> None:
        key = api_key or os.environ.get("EXPOSENOW_API_KEY")
        if not key:
            raise ValueError("pass an API key or set EXPOSENOW_API_KEY")
        self.api_key = key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.devices = Devices(self)

    def account(self) -> Account:
        d = self._request("GET", "/api/v1/account")
        dev = d.get("devices", {})
        return Account(d["plan"], d["email"], bool(d.get("email_verified")), int(dev.get("used", 0)), int(dev.get("limit", 0)))

    def _request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method)
        req.add_header("Authorization", "Bearer " + self.api_key)
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "exposenow-python/0.1.1")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                msg = json.loads(raw).get("error") or e.reason
            except Exception:
                msg = e.reason or "request failed"
            raise APIError(e.code, str(msg)) from None
        except urllib.error.URLError as e:
            raise APIError(0, "cannot reach %s: %s" % (self.base_url, e.reason)) from None
        return json.loads(raw) if raw else None
