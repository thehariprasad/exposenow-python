import os
import stat
import sys
import textwrap

import pytest

import exposenow
from exposenow import TunnelError

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="fake ssh is a shell script")


def fake_ssh(tmp_path, body):
    p = tmp_path / "ssh"
    p.write_text("#!/bin/sh\n" + textwrap.dedent(body))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


HTTP = """
echo "$@" > "$0.args"
echo
echo "exposenow.net - press Ctrl-C to close the tunnel"
echo "Forwarding HTTP traffic from https://abc123.exposenow.net"
echo "This URL is reserved for your SSH key."
exec sleep 30
"""


def test_http_url_and_args(tmp_path):
    ssh = fake_ssh(tmp_path, HTTP)
    with exposenow.tunnel(3000, name="MyApp", ssh=ssh) as t:
        assert t.url == "https://abc123.exposenow.net"
        assert t.address == t.url
        assert "This URL is reserved for your SSH key." in t.messages
        assert t.is_alive()
    args = open(ssh + ".args").read()
    assert "-R myapp:80:localhost:3000 exposenow.net" in args
    assert "ExitOnForwardFailure=yes" in args
    assert t.closed and not t.is_alive()


def test_random_name_and_key(tmp_path):
    ssh = fake_ssh(tmp_path, HTTP)
    with exposenow.tunnel(8080, ssh=ssh, key_path="/k/id") as t:
        pass
    args = open(ssh + ".args").read()
    assert "-R 80:localhost:8080" in args and "-i /k/id" in args


def test_tcp(tmp_path):
    ssh = fake_ssh(tmp_path, """
        echo "$@" > "$0.args"
        echo "Forwarding TCP connections from exposenow.net:23456"
        exec sleep 30
    """)
    with exposenow.tcp(5432, ssh=ssh) as t:
        assert (t.host, t.port, t.url) == ("exposenow.net", 23456, None)
        assert t.address == "exposenow.net:23456"
    assert "-R 5432:localhost:5432" in open(ssh + ".args").read()


def test_ssh_exits_early(tmp_path):
    ssh = fake_ssh(tmp_path, 'echo "Permission denied"; exit 255')
    with pytest.raises(TunnelError, match="Permission denied"):
        exposenow.connect(3000, ssh=ssh)


def test_timeout(tmp_path):
    ssh = fake_ssh(tmp_path, "exec sleep 30")
    with pytest.raises(TunnelError, match="timed out"):
        exposenow.connect(3000, ssh=ssh, timeout=0.5)


def test_missing_ssh():
    with pytest.raises(TunnelError, match="ssh client"):
        exposenow.connect(3000, ssh="definitely-not-ssh")


def test_validation():
    with pytest.raises(ValueError):
        exposenow.tunnel(0)
    with pytest.raises(ValueError):
        exposenow.tunnel(80, name="bad name")
    with pytest.raises(ValueError):
        exposenow.Tunnel(80, kind="tcp", name="x")


def test_reconnects(tmp_path):
    counter = tmp_path / "n"
    ssh = fake_ssh(tmp_path, """
        echo x >> %s
        echo "Forwarding HTTP traffic from https://abc.exposenow.net"
        if [ "$(wc -l < %s)" -lt 2 ]; then exit 1; fi
        exec sleep 30
    """ % (counter, counter))
    import time
    with exposenow.tunnel(3000, ssh=ssh) as t:
        for _ in range(60):
            if counter.exists() and len(counter.read_text().split()) >= 2:
                break
            time.sleep(0.1)
        assert len(counter.read_text().split()) >= 2
        assert t.url == "https://abc.exposenow.net"


def test_no_reconnect_closes(tmp_path):
    ssh = fake_ssh(tmp_path, 'echo "Forwarding HTTP traffic from https://a.exposenow.net"; exit 0')
    t = exposenow.connect(3000, ssh=ssh, reconnect=False)
    t.wait()
    assert t.closed


def test_async(tmp_path):
    import asyncio

    ssh = fake_ssh(tmp_path, HTTP)

    async def go():
        async with exposenow.atunnel(3000, ssh=ssh) as t:
            return t.url

    assert asyncio.run(go()) == "https://abc123.exposenow.net"


def test_cli(tmp_path, capsys, monkeypatch):
    from exposenow import _cli

    ssh = fake_ssh(tmp_path, HTTP)
    monkeypatch.setattr(_cli.Tunnel, "wait", lambda self: None)
    orig = _cli.Tunnel.__init__

    def init(self, *a, **k):
        k["ssh"] = ssh
        orig(self, *a, **k)

    monkeypatch.setattr(_cli.Tunnel, "__init__", init)
    assert _cli.main(["3000"]) == 0
    assert "https://abc123.exposenow.net" in capsys.readouterr().out


def test_makes_its_own_key_when_none(tmp_path, home):
    ssh = fake_ssh(tmp_path, HTTP)
    with exposenow.tunnel(3000, ssh=ssh) as t:
        assert t.generated_key
    key = home / ".config" / "exposenow" / "id_ed25519"
    assert key.is_file() and (home / ".config" / "exposenow" / "id_ed25519.pub").is_file()
    assert "-i %s" % key in open(ssh + ".args").read()
    # second run reuses it
    mtime = key.stat().st_mtime
    with exposenow.tunnel(3000, ssh=ssh):
        pass
    assert key.stat().st_mtime == mtime


def test_uses_existing_default_key(tmp_path, home):
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_ed25519").write_text("x")
    ssh = fake_ssh(tmp_path, HTTP)
    with exposenow.tunnel(3000, ssh=ssh) as t:
        assert not t.generated_key
    assert "-i " not in open(ssh + ".args").read()
    assert not (home / ".config").exists()


def test_auto_key_off(tmp_path, home):
    ssh = fake_ssh(tmp_path, HTTP)
    with exposenow.tunnel(3000, ssh=ssh, auto_key=False):
        pass
    assert "-i " not in open(ssh + ".args").read()
    assert not (home / ".config").exists()
