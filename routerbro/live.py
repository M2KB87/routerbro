"""Live control: one connection to one router, kept open, with its names, routes and locks
kept up to date. No HTTP or UI here: server.py passes requests in and streams snapshots out.

A Videohub reports every change itself. A KUMO has to be asked, so its routes are checked
about once a second and a few names at a time. Numbers start at 1. Router names are kept as
the router has them: two lines per button for a KUMO, one label for a Videohub.
"""

import threading
import time
from collections import deque
from datetime import datetime

from .net import RouterError
from .show import APP, VERSION, show_lines
from .transfer import describe, plan_changes

KUMO_POLL = 0.7         # seconds between KUMO route checks
NAMES_PER_POLL = 8      # KUMO name lines read per check, so a renamed button shows up soon
PING_EVERY = 5          # seconds between Videohub pings, to notice a pulled cable
RETRY_EVERY = 3         # seconds between tries after the connection is lost
LOG_KEEP = 300          # log lines kept for the page


class LiveSession:
    def __init__(self, make_client, save_backup=None, log_dir=None):
        self._make_client = make_client        # (brand, ip) → client
        self._save_backup = save_backup
        self._log_dir = log_dir
        self._io = threading.RLock()            # one request to the router at a time
        self._changed = threading.Condition()   # guards everything below; tells pages to redraw
        self._version = 0
        self._thread, self._stop, self._client = None, threading.Event(), None
        self._expect = {}                       # destination → source we just routed
        self._renaming = set()                  # (kind, number) we just renamed ourselves
        self._log = deque(maxlen=LOG_KEEP)
        self._state = self._idle()

    @staticmethod
    def _idle(message=""):
        return {"status": "off", "message": message, "brand": None, "ip": None, "model": None,
                "lines": 2, "sources": [], "destinations": [], "routes": [], "locked": []}

    # ----- what the page sees -----

    def snapshot(self):
        with self._changed:
            return {**self._state, "version": self._version, "log": list(self._log),
                    "sources": [list(n) for n in self._state["sources"]],
                    "destinations": [list(n) for n in self._state["destinations"]],
                    "routes": list(self._state["routes"]), "locked": list(self._state["locked"])}

    def wait(self, version, timeout):
        """A snapshot once something differs from `version`, or None after `timeout` seconds."""
        with self._changed:
            if not self._changed.wait_for(lambda: self._version != version, timeout):
                return None
        return self.snapshot()

    def _update(self, **changes):
        with self._changed:
            self._state.update(changes)
            self._version += 1
            self._changed.notify_all()

    def _note(self, text):
        now = datetime.now()
        with self._changed:
            self._log.append({"time": f"{now:%H:%M:%S}", "text": text})
            self._version += 1
            self._changed.notify_all()
        if self._log_dir:
            try:
                self._log_dir.mkdir(parents=True, exist_ok=True)
                with open(self._log_dir / f"live {now:%Y-%m-%d}.txt", "a") as f:
                    f.write(f"{now:%H:%M:%S}  {text}\n")
            except OSError:
                pass   # the log file is a nice-to-have; never stop routing over it

    def _name(self, kind, number):
        names = self._state["sources" if kind == "Source" else "destinations"]
        text = " ".join(names[number - 1]).strip() if number and number <= len(names) else ""
        return f"{kind} {number}" + (f" ({text})" if text else "")

    # ----- connecting -----

    def connect(self, brand, ip):
        """Start a live connection. Raises at once if the address is no good; anything else
        shows up in the snapshot, because reading a whole router takes a few seconds."""
        client = self._make_client(brand, ip)
        self.disconnect(quiet=True)
        self._stop = threading.Event()
        self._update(**{**self._idle(f"Connecting to the {brand} at {ip}…"),
                        "status": "connecting", "brand": brand, "ip": ip})
        self._thread = threading.Thread(target=self._run, args=(client, brand, ip, self._stop),
                                        daemon=True)
        self._thread.start()

    def disconnect(self, quiet=False):
        thread, self._thread = self._thread, None
        self._stop.set()
        if thread:
            thread.join(timeout=10)
        was = self._state["status"]
        self._update(**self._idle())
        if not quiet and was != "off":
            self._note("Disconnected.")

    def _run(self, client, brand, ip, stop):
        been_live = said_lost = False
        while not stop.is_set():
            try:
                with self._io:
                    self._client = client
                self._read_everything(client, stop)
                been_live, said_lost = True, False
                self._follow(client, stop)
            except (RouterError, OSError) as e:
                if stop.is_set():
                    break
                if not been_live:   # never got in: wrong IP or not a router. Don't keep trying.
                    self._update(**{**self._idle(str(e)), "brand": brand, "ip": ip})
                    self._note(f"✗ Couldn't connect to the {brand} at {ip}: {e}")
                    break
                self._update(status="lost", message=f"{e} Trying again every {RETRY_EVERY} seconds…")
                if not said_lost:
                    self._note(f"✗ Connection lost: {e}")
                    said_lost = True
                if stop.wait(RETRY_EVERY):
                    break
                with self._io:
                    client.close()
                    client = self._make_client(brand, ip)
        with self._io:
            client.close()
            self._client = None

    def _read_everything(self, client, stop):
        with self._io:
            inputs, outputs = client.detect_size()
            model = client.model()
        names = {"sources": [], "destinations": []}
        total = (inputs + outputs) * client.LINES
        for kind, key, count in (("Source", "sources", inputs), ("Destination", "destinations", outputs)):
            for n in range(1, count + 1):
                if stop.is_set():
                    return
                line_texts = []
                for line in range(1, client.LINES + 1):
                    with self._io:
                        line_texts.append(client.get_label(kind, n, line) or "")
                names[key].append(line_texts)
                done = (len(names["sources"]) + len(names["destinations"])) * client.LINES
                if done % 16 == 0:
                    self._update(message=f"Reading names: {done} of {total}…")
        with self._io:
            routes = [client.get_route(d) for d in range(1, outputs + 1)]
            locked = client.locked_now()
        back = self._state["status"] == "lost"
        self._update(status="live", message="", model=model, lines=client.LINES,
                     sources=names["sources"], destinations=names["destinations"],
                     routes=routes, locked=locked)
        self._note(f"✓ {'Back online with' if back else 'Connected to'} {model} at {client.host} "
                   f"({inputs}×{outputs}).")

    # ----- keeping up with the router -----

    def _follow(self, client, stop):
        if hasattr(client, "watch"):
            self._follow_videohub(client, stop)
        else:
            self._follow_kumo(client, stop)

    def _follow_videohub(self, client, stop):
        last_ping = time.time()
        inputs, outputs = len(self._state["sources"]), len(self._state["destinations"])
        while not stop.is_set():
            with self._io:
                client.watch(0.25)
                if time.time() - last_ping > PING_EVERY:
                    client.ping()
                    last_ping = time.time()
                names = {"sources": [[client.get_label("Source", n) or ""] for n in range(1, inputs + 1)],
                         "destinations": [[client.get_label("Destination", n) or ""]
                                          for n in range(1, outputs + 1)]}
                routes = [client.get_route(d) for d in range(1, outputs + 1)]
                locked = client.locked_now()
            self._take_reading(routes, names, locked)
            time.sleep(0.02)   # let a route request in

    def _follow_kumo(self, client, stop):
        inputs, outputs = len(self._state["sources"]), len(self._state["destinations"])
        every_line = [(kind, n, line) for kind, count in (("Source", inputs), ("Destination", outputs))
                      for n in range(1, count + 1) for line in (1, 2)]
        cursor = 0
        while not stop.is_set():
            routes = []
            for d in range(1, outputs + 1):
                with self._io:
                    routes.append(client.get_route(d))
            fresh = []
            for kind, n, line in every_line[cursor:cursor + NAMES_PER_POLL]:
                with self._io:
                    text = client.get_label(kind, n, line)
                if text is not None:
                    fresh.append(("sources" if kind == "Source" else "destinations", n, line, text))
            cursor = (cursor + NAMES_PER_POLL) % len(every_line)
            self._take_reading(routes, None, [], fresh)
            stop.wait(KUMO_POLL)

    def _take_reading(self, routes, names, locked, fresh=()):
        """Compare with what we had, log what someone else changed, and update the page.
        names=None keeps the names we have, except the (key, number, line, text) in `fresh`."""
        with self._changed:
            old = self._state
            if names is None:
                names = {k: [list(t) for t in old[k]] for k in ("sources", "destinations")}
                for key, n, line, text in fresh:
                    names[key][n - 1][line - 1] = text
            if routes == old["routes"] and names["sources"] == old["sources"] \
                    and names["destinations"] == old["destinations"] and locked == old["locked"]:
                return
            notes = []
            for d, (was, now) in enumerate(zip(old["routes"], routes), 1):
                if was == now or now is None:
                    continue
                if self._expect.get(d) == now:
                    del self._expect[d]
                    continue
                notes.append(("route", d, now))
            for kind, key in (("Source", "sources"), ("Destination", "destinations")):
                for n, (was, now) in enumerate(zip(old[key], names[key]), 1):
                    if [t.strip() for t in was] != [t.strip() for t in now]:
                        if (kind, n) in self._renaming:
                            self._renaming.discard((kind, n))
                            continue
                        notes.append(("name", kind, n, " ".join(now).strip(), " ".join(was).strip()))
            for d in set(locked) - set(old["locked"]):
                notes.append(("locked", d))
            self._update(routes=routes, sources=names["sources"], destinations=names["destinations"],
                         locked=locked)
            texts = []
            for note in notes:
                if note[0] == "route":
                    texts.append(f"{self._name('Destination', note[1])} ← {self._name('Source', note[2])}"
                                 "  · changed outside RouterBro")
                elif note[0] == "name":
                    texts.append(f"{note[1]} {note[2]} renamed on the router: \"{note[4]}\" → \"{note[3]}\"")
                else:
                    texts.append(f"🔒 {self._name('Destination', note[1])} was locked by someone else.")
        for text in texts:
            self._note(text)

    # ----- what the page asks for -----

    def _live_client(self):
        if self._state["status"] != "live" or not self._client:
            raise RouterError("Not connected to a router. Press Connect first.")
        return self._client

    def route(self, destination, source, undo=False, names=None):
        """Route now and read it back. Returns the router's route for that destination.
        names: the {"destination", "source"} names the page shows, for the log."""
        client = self._live_client()
        inputs, outputs = len(self._state["sources"]), len(self._state["destinations"])
        if type(destination) is not int or type(source) is not int \
                or not (1 <= destination <= outputs and 1 <= source <= inputs):
            raise RouterError("That button isn't on this router.")
        if destination in self._state["locked"]:
            raise RouterError(f"{self._name('Destination', destination)} is locked by someone else.")
        with self._io:
            self._expect[destination] = source
            ok = client.set_route(destination, source)
            got = client.get_route(destination)
            deadline = time.time() + 1.5
            while got != source and hasattr(client, "watch") and time.time() < deadline:
                client.watch(0.1)   # a Videohub confirms with the new route a moment after ACK
                got = client.get_route(destination)
        what = f"{self._name('Destination', destination)} ← {self._name('Source', source)}"
        if isinstance(names, dict):
            shown = {k: " ".join(str(names.get(k) or "").split())[:45] for k in ("destination", "source")}
            what = (f"Destination {destination}" + (f" ({shown['destination']})" if shown["destination"] else "") +
                    f" ← Source {source}" + (f" ({shown['source']})" if shown["source"] else ""))
        if got == source:
            self._expect.pop(destination, None)
            with self._changed:
                routes = list(self._state["routes"])
                routes[destination - 1] = got
            self._update(routes=routes)
            self._note(("↶ Undo: " if undo else "") + what)
        else:
            self._expect.pop(destination, None)
            self._note(f"✗ {what} didn't take" + ("" if ok else ": the router refused it") +
                       (f". It still shows source {got}." if got else "."))
            raise RouterError(f"The router didn't take that route{'' if ok else ' (it refused it)'}.")
        return got

    def as_show(self):
        """The router's names and routes in show form, for plan_changes()."""
        snap = self.snapshot()
        show = {"app": APP, "version": VERSION, "name": ""}
        for key in ("sources", "destinations"):
            show[key] = []
            for texts in snap[key]:
                line1, line2, _ = show_lines(texts)
                show[key].append({"line1": line1, "line2": line2, "color": None})
        for button, route in zip(show["destinations"], snap["routes"]):
            button["route"] = route
        return show

    def send_names(self, show):
        """Put the show's names on the router, changing only the ones that differ. Returns how many."""
        client = self._live_client()
        current = self.as_show()
        changes, _ = plan_changes(show, current, True, False, client.LINES)
        if not changes:
            return 0
        if self._save_backup:
            current["name"] = f"{client.BRAND} {client.host} before live rename"
            self._save_backup(current)
        failed = 0
        self._renaming = {(c[1], c[2]) for c in changes}
        for change in changes:
            _, kind, n, line, value = change
            with self._io:
                if not client.set_label(kind, n, line, value):
                    failed += 1
                    self._note("✗ Rejected: " + describe(change, client.LINES))
                    continue
                if not hasattr(client, "watch"):   # a KUMO doesn't tell us; put it in ourselves
                    with self._changed:
                        key = "sources" if kind == "Source" else "destinations"
                        self._state[key][n - 1][line - 1] = client.get_label(kind, n, line) or ""
        if not hasattr(client, "watch"):
            self._renaming.clear()
        self._update()
        self._note(f"Sent {len(changes) - failed} name(s) from the show to the router."
                   + (f" {failed} were refused." if failed else ""))
        return len(changes) - failed
