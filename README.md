# exposenow

Expose a local port to the internet from Python, with [exposenow.net](https://exposenow.net).

- **HTTPS tunnels**: a public `https://` address for your local web app, webhook receiver or model server.
- **TCP tunnels**: reach a database or game server through a public port (needs an SSH key).
- **Fleet API client**: manage devices on a Fleet plan from code.
- **No dependencies.** It runs the `ssh` client that is already on your machine. Python 3.8 or newer.

```
pip install exposenow
```

## Quick start

```python
import exposenow

with exposenow.tunnel(3000) as t:
    print(t.url)            # https://k3x9q2.tunneling.now
    run_my_app(port=3000)   # the tunnel closes when the block ends
```

Without a `with` block:

```python
t = exposenow.connect(3000, name="myapp")   # custom names need a paid plan
print(t.url)
...
t.close()
```

The tunnel reconnects by itself if the connection drops, and closes when your program exits.

### Async

```python
async with exposenow.atunnel(8000) as t:
    print(t.url)
```

### TCP

```python
with exposenow.tcp(5432, key_path="~/.ssh/id_ed25519") as t:
    print(t.host, t.port)   # exposenow.net 23456
```

### Options

| Argument | Meaning |
| --- | --- |
| `name` | Custom subdomain (paid plans). |
| `key_path` | SSH private key. Default: your normal ssh keys. A key gives you a stable address. |
| `local_host` | Host to forward to. Default `localhost`. |
| `reconnect` | Reopen the tunnel if it drops. Default `True`. |
| `timeout` | Seconds to wait for the address. Default 30. |
| `ssh` | Path of the ssh client. Default `ssh`. |
| `auto_key` | If you have no SSH key (notebooks such as Colab, containers), create one at `~/.config/exposenow/id_ed25519`. Default `True`. |

`t.messages` holds anything else the server printed (plan notes, for example).
`exposenow.TunnelError` is raised if the tunnel cannot be opened.

## Flask and FastAPI

```python
from exposenow.ext.flask import run_with_tunnel      # pip install "exposenow[flask]"
run_with_tunnel(app, port=5000)

from exposenow.ext.fastapi import run_with_tunnel    # pip install "exposenow[fastapi]"
run_with_tunnel(app, port=8000)
```

## Command line

```
exposenow 3000                    # HTTPS tunnel to localhost:3000
exposenow http 3000 -n myapp
exposenow tcp 5432 -i ~/.ssh/id_ed25519
```

## Fleet API

Needs an API key from your account page on a plan with API access.

```python
c = exposenow.Client("enx_live_...")      # or set EXPOSENOW_API_KEY
c.account().plan                          # 'fleet'
dev = c.devices.create("garage-pi")
print(dev.enroll_command)                 # run this on the device
for d in c.devices.list():
    print(d.name, d.status)               # online / offline / pending
c.devices.delete("garage-pi")
```

```
exposenow account
exposenow devices list
exposenow devices create garage-pi
```

Errors raise `exposenow.APIError` with `.status` and `.message`. See the [API reference](https://exposenow.net/docs/api).

## Notes

- Anything you publish is reachable by everyone, so put authentication in front of it.
- On Windows you need the OpenSSH Client (Settings, Optional features). It is installed by default on recent versions.

MIT licensed.
