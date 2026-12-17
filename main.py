#!/usr/bin/env python3
"""Start RouterBro and open it in the browser."""

import sys
import threading
import webbrowser

from routerbro.server import make_server
from routerbro.settings import load_settings


def main():
    settings = load_settings()
    url = f"http://127.0.0.1:{settings['app_port']}"
    try:
        server = make_server(settings)
    except OSError:
        sys.exit(f"Port {settings['app_port']} is busy. RouterBro may already be running: open {url}")
    print(f"RouterBro is running at {url}\nLeave this window open. Press Control-C to quit.")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
