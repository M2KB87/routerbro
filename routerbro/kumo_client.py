"""Talks to an AJA KUMO router over its REST API. No UI or show-file logic here.

Parameter names come from AJA's examples in ../restapi. Numbers start at 1.
Same methods as VideohubClient, so transfer.py works with either.
"""

import http.client
import json
import re
import time
from urllib.parse import quote, urlencode

from .net import RouterError, link_local_source, no_answer, split_address

SUPPORTED_SIZES = (16, 32)
SET_DELAY = 0.1   # AJA's examples pause this long so they don't overdrive the router


def label_param(kind, number, line):
    return f"eParamID_XPT_{kind}{number}_Line_{line}"


def route_param(destination):
    return f"eParamID_XPT_Destination{destination}_Status"


class KumoClient:
    BRAND = "KUMO"
    LINES = 2   # name lines per button

    def __init__(self, address, default_port=80, timeout=4.0, set_delay=SET_DELAY):
        self.host, port = split_address(address, default_port, self.BRAND)
        self.conn = http.client.HTTPConnection(self.host, port, timeout=timeout,
                                               source_address=link_local_source(self.host))
        self.set_delay = set_delay
        self._model = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.conn.close()

    def _request(self, params):
        """One call to /config. Returns (http_status, body)."""
        path = "/config?" + urlencode(params, quote_via=quote)
        for attempt in (1, 2):
            try:
                self.conn.request("GET", path)
                response = self.conn.getresponse()
                body = response.read().decode("utf-8", errors="replace")
                break
            except TimeoutError:
                self.conn.close()
                raise no_answer(self.BRAND, self.host, self.conn.source_address)
            except ConnectionRefusedError:
                raise RouterError("Something is at that IP, but it isn't answering like a KUMO.")
            except (http.client.HTTPException, OSError) as e:
                # The router may drop an idle connection. Reconnect once.
                self.conn.close()
                if attempt == 2:
                    raise RouterError(f"Network problem: {e}")
        if response.status in (301, 302, 303, 307, 401, 403) or body.lstrip().startswith("<") \
                and response.status == 200:
            raise RouterError("Got a web page instead of data. This KUMO may have a login "
                              "password set, or this isn't a KUMO.")
        return response.status, body

    def get(self, param_id, field="value"):
        """A parameter's value as text, or None if this router doesn't have it.

        field="value_name" gives the readable form, like "KUMO 16x16 Matrix".
        """
        status, body = self._request(
            {"action": "get", "configid": 0, "paramid": param_id, "alt": "json"})
        if status != 200:
            return None
        try:
            data = json.loads(body)
        except ValueError:
            # The KUMO doesn't escape quotes itself, so a badly stored value breaks its reply.
            return None if body.lstrip().startswith("{") else body.strip()
        value = data.get(field) if isinstance(data, dict) else data
        if value is None:
            return None
        return value if isinstance(value, str) else json.dumps(value)

    def set(self, param_id, value):
        """Change a parameter. Returns False if the router rejected it."""
        status, _ = self._request(
            {"action": "set", "configid": 0, "paramid": param_id, "value": value, "alt": "json"})
        time.sleep(self.set_delay)
        return status == 200

    # ----- the methods transfer.py uses -----

    def detect_size(self):
        """(inputs, outputs): (16, 16) or (32, 32). A real KUMO 1616 names itself "KUMO 16x16 Matrix"."""
        name = self.get("eParamID_KumoProductID", "value_name") or ""
        match = re.search(r"(\d+)\s*x\s*(\d+)", name)
        if match:
            size = int(match.group(1)) if match.group(1) == match.group(2) else None
        else:
            # No model name: see which destinations exist. Missing ones answer -1.
            if self.get_route(1) is None:
                raise RouterError("That device answered, but it doesn't look like a KUMO.")
            size = next((n for n in (64, 32, 16) if self.get_route(n) is not None), None)
        if size not in SUPPORTED_SIZES:
            raise RouterError("RouterBro supports the 16x16 and 32x32 KUMO only.")
        self._model = name if match else f"KUMO {size}x{size}"
        return size, size

    def model(self):
        return self._model or "KUMO"

    def locked_now(self):
        return []

    def locked_outputs(self):
        return []

    def refresh(self):
        """Every get asks the router, so there is nothing to refresh."""

    def get_route(self, destination):
        value = (self.get(route_param(destination)) or "").strip()
        return int(value) if value.isdigit() else None

    def get_routes(self, count):
        numbers = re.findall(r"\d+", self.get("eParamID_XPT_DestinationAll_Status") or "")
        if len(numbers) >= count:
            return [int(n) for n in numbers[:count]]
        return [self.get_route(d) for d in range(1, count + 1)]

    def set_route(self, destination, source):
        return self.set(route_param(destination), source)

    def get_label(self, kind, number, line):
        return self.get(label_param(kind, number, line))

    def set_label(self, kind, number, line, text):
        return self.set(label_param(kind, number, line), text)
