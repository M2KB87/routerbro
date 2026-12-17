#!/usr/bin/env python3
"""A pretend KUMO for trying the app without a router.

Answers like a real KUMO 1616 (checked 2026-12-16): parameters exist for 64x64 on every
model, values are stored and repeated without escaping quotes, missing destinations report -1, and DestinationAll_Status returns {}.

    python3 tools/fake_kumo.py 32 8099     then use 127.0.0.1:8099 as the KUMO's IP
"""

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def make_fake_kumo(size=16, port=0, login=False):
    params = {"eParamID_KumoProductID": "1"}
    for n in range(1, 65):
        params[f"eParamID_XPT_Destination{n}_Status"] = str(n) if n <= size else "-1"
        for kind in ("Source", "Destination"):
            params[f"eParamID_XPT_{kind}{n}_Line_1"] = kind[:6]
            params[f"eParamID_XPT_{kind}{n}_Line_2"] = str(n)
    for n in range(1, 129):
        params[f"eParamID_Button_Settings_{n}"] = r'{\"classes\":\"color_4\"}'

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def reply(self, code, body):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body.encode())))
            if code == 302:
                self.send_header("Location", "/authenticator/login")
            self.end_headers()
            self.wfile.write(body.encode())

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
            if login:
                return self.reply(302, "")
            param = q.get("paramid")
            if url.path == "/config" and param == "eParamID_XPT_DestinationAll_Status":
                return self.reply(200, "{}")
            if url.path != "/config" or param not in params:
                return self.reply(404, "")
            if q.get("action") == "set":
                params[param] = q["value"]
                self.server.writes.append((param, q["value"]))
            name = f"KUMO {size}x{size} Matrix" if param == "eParamID_KumoProductID" else params[param]
            self.reply(200, f'{{"paramid":"1","name":"{param}","value":"{params[param]}","value_name":"{name}"}}')

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.params, server.writes = params, []
    return server


if __name__ == "__main__":
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 16
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8099
    print(f"Fake {size}x{size} KUMO at 127.0.0.1:{port}. Press Control-C to stop.")
    try:
        make_fake_kumo(size, port).serve_forever()
    except KeyboardInterrupt:
        pass
