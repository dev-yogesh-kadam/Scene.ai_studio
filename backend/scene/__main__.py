"""Run the app:  python -m scene  (from the backend folder).

One server listens on two ports: the studio's, and the admin console's (main.Doors sends each request to its site).
"""

import errno
import socket
import sys

import uvicorn

from .config import load_settings
from .logs import configure as configure_logs
from .main import Doors, create_app


def listen(host, port, optional=False):
    """optional: an extra console address (a Tailscale one, say) that isn't on this PC right now is skipped with a
    warning instead of stopping the studio: Tailscale may be down, or have given this PC a new address."""
    try:
        return socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET)
    except OSError as e:
        if optional and (e.errno == errno.EADDRNOTAVAIL or getattr(e, "winerror", None) == 10049):
            print("The admin console can't listen on {}: this PC has no such address now (is Tailscale on, or has its "
                  "address changed?). Skipped; fix console_host in config.json.".format(host), flush=True)
            return None
        sys.exit("Scene.ai can't listen on {}:{} ({}). Is it running already?".format(host, port, e.strerror or e))


settings = load_settings()
configure_logs(settings.log_format)
app = create_app(settings)
sockets = [listen(settings.host, settings.port)]
print("Scene.ai is running at http://localhost:{}".format(settings.port))
if app.state.console is not None:
    # console_host may name several addresses, comma-separated: this PC's own and its Tailscale one, say.
    hosts = [h.strip() for h in settings.console_host.split(",") if h.strip()]
    for i, host in enumerate(hosts):
        sock = listen(host, settings.console_port, optional=len(hosts) > 1 and i > 0)
        if sock is None:
            continue
        sockets.append(sock)
        shown = "localhost" if host in ("127.0.0.1", "::1", "0.0.0.0", "::") else host
        print("The admin console is at http://{}:{}".format(shown, settings.console_port))
try:
    # Ctrl+C stops at once: open browser tabs keep a live connection that would otherwise hold the stop forever.
    uvicorn.Server(uvicorn.Config(Doors(app), log_level="warning", timeout_graceful_shutdown=3)).run(sockets=sockets)
except KeyboardInterrupt:
    pass   # Ctrl+C is how the studio is stopped: no traceback for it
