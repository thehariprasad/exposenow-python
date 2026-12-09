"""Run a Flask app with a public URL.

    from exposenow.ext.flask import run_with_tunnel
    run_with_tunnel(app, port=5000)
"""

from __future__ import annotations

from typing import Any, Optional

from .. import tunnel


def run_with_tunnel(app: Any, port: int = 5000, *, name: Optional[str] = None, host: str = "127.0.0.1", **tunnel_kw: Any) -> None:
    """Open a tunnel, print its URL, then run ``app.run`` (blocking). Closes the tunnel on exit."""
    with tunnel(port, name=name, **tunnel_kw) as t:
        print(" * Public URL: %s" % t.url, flush=True)
        app.run(host=host, port=port, use_reloader=False)
