"""Network helpers shared by the KUMO and Videohub clients. No UI or show logic here."""

import re
import subprocess


class RouterError(Exception):
    """A problem worth showing to the user as is."""


def split_address(address, default_port, brand):
    """'192.168.10.50' or '192.168.10.50:8099' → (host, port)."""
    host, _, port = address.strip().partition(":")
    if not re.fullmatch(r"[A-Za-z0-9.\-]+", host) or (port and not port.isdigit()):
        raise RouterError(f"Enter the {brand}'s IP address, like 192.168.10.50.")
    return host, int(port or default_port)


def link_local_source(host):
    """This Mac's own 169.254 address, needed to reach a router on a 169.254 address.

    With a normal address as well, macOS sends from that one and the router can't reply.
    """
    if not host.startswith("169.254."):
        return None
    try:
        text = subprocess.run(["/sbin/ifconfig"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"\binet (169\.254\.\d+\.\d+)", text)
    return (match.group(1), 0) if match else None


def no_answer(brand, host, source):
    if host.startswith("169.254.") and not source:
        return RouterError(f"The {brand} is on a 169.254 address and this Mac isn't. Add one in "
                           "Terminal (see \"Router on a 169.254 address\" in README.md).")
    return RouterError(f"The {brand} didn't answer. Check the IP, the cable, and that "
                       "this Mac is on the same network.")
