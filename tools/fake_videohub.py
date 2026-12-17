#!/usr/bin/env python3
"""A pretend Blackmagic Videohub for trying the app without a router.

Speaks the port-9990 text protocol: sends its whole state on connect, answers each block
with ACK or NAK, then sends what changed to every connected app, like a real one.
Answers PING. Locked outputs ("L") refuse new routes. server.change(header, n, value)
makes a change as if someone else did, for tests.

    python3 tools/fake_videohub.py 10 9991     then pick Videohub and use 127.0.0.1:9991 as the IP
"""

import socketserver
import sys
import threading

HEADERS = ("INPUT LABELS:", "OUTPUT LABELS:", "VIDEO OUTPUT LOCKS:", "VIDEO OUTPUT ROUTING:")


def make_fake_videohub(inputs=10, outputs=None, port=0):
    outputs = outputs or inputs
    state = {
        "INPUT LABELS:": {i: f"Input {i + 1}" for i in range(inputs)},
        "OUTPUT LABELS:": {o: f"Output {o + 1}" for o in range(outputs)},
        "VIDEO OUTPUT LOCKS:": {o: "U" for o in range(outputs)},
        "VIDEO OUTPUT ROUTING:": {o: str(o % inputs) for o in range(outputs)},
    }
    lock = threading.RLock()
    clients = set()

    def tell_everyone(text):
        for handler in list(clients):
            try:
                handler.send(text)
            except OSError:
                clients.discard(handler)

    def block(header, items=None):
        items = state[header] if items is None else items
        return header + "\n" + "".join(f"{n} {v}\n" for n, v in sorted(items.items())) + "\n"

    class Handler(socketserver.StreamRequestHandler):
        def send(self, text):
            self.wfile.write(text.encode())

        def handle(self):
            self.send("PROTOCOL PREAMBLE:\nVersion: 2.8\n\n")
            self.send(f"VIDEOHUB DEVICE:\nDevice present: true\nModel name: Blackmagic Videohub "
                      f"{inputs}x{outputs} 12G\nFriendly name: Fake\nVideo inputs: {inputs}\n"
                      f"Video processing units: 0\nVideo outputs: {outputs}\nVideo monitoring outputs: 0\n"
                      f"Serial ports: 0\n\n")
            with lock:
                for header in HEADERS:
                    self.send(block(header))
                self.send("END PRELUDE:\n\n")
                clients.add(self)
            lines = []
            for raw in self.rfile:
                line = raw.decode().rstrip("\r\n")
                if line:
                    lines.append(line)
                    continue
                if lines:
                    self.answer(lines[0], lines[1:])
                lines = []
            clients.discard(self)

        def answer(self, header, body):
            if header == "PING:":
                with lock:
                    return self.send("ACK\n\n")
            if header not in HEADERS:
                return self.send("NAK\n\n")
            with lock:
                if not body:
                    return self.send("ACK\n\n" + block(header))
                changed = {}
                for line in body:
                    number, _, value = line.partition(" ")
                    limit = inputs if header == "INPUT LABELS:" else outputs
                    if not number.isdigit() or int(number) >= limit:
                        return self.send("NAK\n\n")
                    n = int(number)
                    if header == "VIDEO OUTPUT ROUTING:":
                        if not value.isdigit() or int(value) >= inputs:
                            return self.send("NAK\n\n")
                        if state["VIDEO OUTPUT LOCKS:"][n] == "L":
                            continue   # a real Videohub ignores routes to outputs others locked
                    changed[n] = value
                state[header].update(changed)
                self.server.writes.extend((header, n, v) for n, v in changed.items())
                self.send("ACK\n\n")
                if changed:
                    tell_everyone(block(header, changed))

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True
        allow_reuse_address = True

    server = Server(("127.0.0.1", port), Handler)

    def change(header, n, value):
        with lock:
            state[header][n] = value
            tell_everyone(block(header, {n: value}))

    def drop_everyone():
        for handler in list(clients):
            try:
                handler.connection.shutdown(2)
            except OSError:
                pass

    server.state, server.writes, server.change, server.drop_everyone = state, [], change, drop_everyone
    return server


if __name__ == "__main__":
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 9991
    print(f"Fake {size}x{size} Videohub at 127.0.0.1:{port}. Press Control-C to stop.")
    try:
        make_fake_videohub(size, port=port).serve_forever()
    except KeyboardInterrupt:
        pass
