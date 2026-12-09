"""Run a FastAPI / ASGI app with a public URL.

    from exposenow.ext.fastapi import run_with_tunnel
    run_with_tunnel(app, port=8000)
"""

from __future__ import annotations

from typing import Any, Optional

from .. import tunnel


def run_with_tunnel(app: Any, port: int = 8000, *, name: Optional[str] = None, host: str = "127.0.0.1", **tunnel_kw: Any) -> None:
    """Open a tunnel, print its URL, then serve ``app`` with uvicorn (blocking). Closes the tunnel on exit."""
    import uvicorn

    with tunnel(port, name=name, **tunnel_kw) as t:
        print("Public URL: %s" % t.url, flush=True)
        uvicorn.run(app, host=host, port=port)
