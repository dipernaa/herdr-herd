# Herdr's socket API, for what the 0.9.5 CLI can't do: `herdr plugin pane open` has no
# popup placement, and a flight hands its keystrokes on to the pane underneath.
import json
import os
import socket

DEFAULT_SOCKET_PATH = os.path.expanduser("~/.config/herdr/herdr.sock")


def callHerdr(method, params):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(3)
        connection.connect(os.environ.get("HERDR_SOCKET_PATH") or DEFAULT_SOCKET_PATH)
        connection.sendall(json.dumps({"id": f"herd:{method}", "method": method, "params": params}).encode() + b"\n")
        reply = json.loads(connection.makefile("rb").readline())
    if "error" in reply:
        raise RuntimeError(f"{method}: {reply['error']}")
    return reply.get("result") or {}


def openPopup(entrypoint, **popupSettings):
    callHerdr("plugin.pane.open", {
        "plugin_id": os.environ.get("HERDR_PLUGIN_ID") or "herd",
        "entrypoint": entrypoint,
        "placement": "popup",
        **popupSettings,
    })
