"""Talks to a Blackmagic Videohub over its text protocol (port 9990). No UI or show-file logic here.

Carried over from the Videohub Loader (videohub_loader.py). Same methods as KumoClient,
so transfer.py works with either. Numbers start at 1 here; the router counts from 0.

The router sends and receives "blocks" of text. Each block starts with a header line
like "INPUT LABELS:" and ends with an empty line. A change is answered with ACK
(accepted) or NAK (rejected), then the router sends the changed block back.
"""

import socket
import time

from .net import RouterError, link_local_source, no_answer, split_address

LABELS = {"Source": "INPUT LABELS:", "Destination": "OUTPUT LABELS:"}
ROUTING = "VIDEO OUTPUT ROUTING:"
LOCKS = "VIDEO OUTPUT LOCKS:"
NUMBERED = (*LABELS.values(), ROUTING, LOCKS)


def parse_numbered(lines):
    """Turn lines like '3 CAM 4' into {3: 'CAM 4'}."""
    result = {}
    for line in lines:
        number, _, value = line.partition(" ")
        if number.isdigit():
            result[int(number)] = value
    return result


class VideohubClient:
    BRAND = "Videohub"
    LINES = 1   # one label per button

    def __init__(self, address, default_port=9990, timeout=4.0):
        self.host, self.port = split_address(address, default_port, self.BRAND)
        self.timeout = timeout
        self.sock = None
        self.buffer = ""
        self.info = {}                                # the "VIDEOHUB DEVICE:" block
        self.state = {header: {} for header in NUMBERED}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    # ----- the connection -----

    def _connect(self):
        """Connect and collect the whole state the router sends first."""
        if self.sock:
            return
        source = link_local_source(self.host)
        try:
            self.sock = socket.create_connection((self.host, self.port), self.timeout,
                                                 source_address=source)
        except (socket.timeout, TimeoutError):
            raise no_answer(self.BRAND, self.host, source)
        except ConnectionRefusedError:
            raise RouterError(f"Something is at that IP, but it isn't answering on port {self.port}. "
                              "Is it a Videohub?")
        except OSError as e:
            raise RouterError(f"Network problem: {e}")
        got = False
        deadline = time.time() + 6
        while time.time() < deadline:
            # Newer routers end the first dump with END PRELUDE; older ones just go quiet.
            block = self._next_block(2.0 if not got else 0.4)
            if block is None:
                if got:
                    break
                continue
            got = True
            if block[0] == "END PRELUDE:":
                break
        if not got:
            self.close()
            raise RouterError("Connected, but the router never sent anything. Is it a Videohub?")

    def _read_more(self, wait):
        self.sock.settimeout(max(wait, 0.01))
        try:
            data = self.sock.recv(65536)
        except (socket.timeout, TimeoutError):
            return
        except OSError as e:
            raise RouterError(f"Network problem: {e}")
        if not data:
            raise RouterError("The Videohub closed the connection.")
        self.buffer += data.decode("utf-8", errors="replace").replace("\r", "")

    def _next_block(self, wait):
        """The next block (header, lines), stored as it passes, or None if nothing came in time."""
        deadline = time.time() + wait
        while True:
            while "\n\n" in self.buffer:
                raw, self.buffer = self.buffer.split("\n\n", 1)
                lines = raw.strip("\n").split("\n")
                if lines[0].strip():
                    block = (lines[0].strip(), lines[1:])
                    self._store(block)
                    return block
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            self._read_more(min(0.5, remaining))

    def _store(self, block):
        header, lines = block
        if header in self.state:
            self.state[header].update(parse_numbered(lines))
        elif header == "VIDEOHUB DEVICE:":
            for line in lines:
                key, sep, value = line.partition(":")
                if sep:
                    self.info[key.strip()] = value.strip()

    def _send_block(self, header, lines):
        """Send one block. True on ACK, False on NAK."""
        self._connect()
        text = header + "\n" + "".join(line + "\n" for line in lines) + "\n"
        try:
            self.sock.sendall(text.encode("utf-8"))
        except OSError as e:
            raise RouterError(f"Network problem: {e}")
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            block = self._next_block(deadline - time.time())
            if block and block[0] in ("ACK", "NAK"):
                return block[0] == "ACK"
        raise RouterError(f"The Videohub didn't answer after {header.rstrip(':').lower()}.")

    def _request_block(self, header):
        """Ask the router to send one whole block again, to see what it really has now."""
        if not self._send_block(header, []):
            raise RouterError(f"The Videohub wouldn't send its {header.rstrip(':').lower()}.")
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            block = self._next_block(deadline - time.time())
            if block and block[0] == header:
                return
        raise RouterError(f"The Videohub didn't send its {header.rstrip(':').lower()}.")

    # ----- for live control (live.py) -----

    def watch(self, wait):
        """Take in whatever the router sends during `wait` seconds. It reports every change
        anyone makes, so this keeps names, routes and locks up to date."""
        self._connect()
        deadline = time.time() + wait
        while self._next_block(max(deadline - time.time(), 0)) is not None:
            pass

    def ping(self):
        """Check the router is still there. Raises RouterError if it isn't."""
        if not self._send_block("PING:", []):
            raise RouterError("The Videohub didn't answer a ping.")

    def locked_now(self):
        """locked_outputs() without connecting: for a loop that is already connected."""
        return sorted(o + 1 for o, s in self.state[LOCKS].items() if s.strip() == "L")

    # ----- the methods transfer.py uses -----

    def detect_size(self):
        """(inputs, outputs), like (10, 10) for a Videohub 10x10 12G."""
        self._connect()
        if not self.info:
            raise RouterError("That device answered, but it doesn't look like a Videohub.")
        present = self.info.get("Device present", "true")
        if present != "true":
            raise RouterError(f"The Videohub reports \"Device present: {present}\".")
        try:
            inputs, outputs = int(self.info["Video inputs"]), int(self.info["Video outputs"])
        except (KeyError, ValueError):
            raise RouterError("The Videohub didn't say how many inputs and outputs it has.")
        if not (inputs and outputs):
            raise RouterError("The Videohub reports no video inputs or outputs.")
        return inputs, outputs

    def model(self):
        return self.info.get("Model name") or "Videohub"

    def locked_outputs(self):
        """Outputs locked by someone else ("L"). Ours show as "O" and can still change."""
        self._connect()
        return sorted(o + 1 for o, s in self.state[LOCKS].items() if s.strip() == "L")

    def refresh(self):
        for header in (*LABELS.values(), ROUTING):
            self._request_block(header)

    def get_route(self, destination):
        self._connect()
        value = self.state[ROUTING].get(destination - 1, "").strip()
        return int(value) + 1 if value.isdigit() else None

    def get_routes(self, count):
        return [self.get_route(d) for d in range(1, count + 1)]

    def set_route(self, destination, source):
        return self._send_block(ROUTING, [f"{destination - 1} {source - 1}"])

    def get_label(self, kind, number, line=1):
        self._connect()
        return self.state[LABELS[kind]].get(number - 1)

    def set_label(self, kind, number, line, text):
        return self._send_block(LABELS[kind], [f"{number - 1} {text}"])
