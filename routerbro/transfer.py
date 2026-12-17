"""Moves whole shows between the app and a router of either brand.

`client` is a KumoClient or VideohubClient. `report(done, total, text)` shows progress.
A show doesn't have to match the router's size: what fits is sent, the rest is listed.
"""

from .show import APP, VERSION, router_lines, show_lines

KINDS = (("Source", "sources"), ("Destination", "destinations"))


def read_show(client, report=lambda *_: None):
    """Read names and routes from the router. Returns (show, warnings). Colours stay empty."""
    inputs, outputs = client.detect_size()
    counts = {"sources": inputs, "destinations": outputs}
    show = {"app": APP, "version": VERSION, "name": f"{client.BRAND} {client.host}"}
    missing, warnings, done = 0, [], 0
    for kind, key in KINDS:
        show[key] = []
        for n in range(1, counts[key] + 1):
            done += 1
            report(done, inputs + outputs, f"Reading {kind.lower()} {n}")
            texts = [client.get_label(kind, n, line) for line in range(1, client.LINES + 1)]
            missing += texts.count(None)
            line1, line2, cut = show_lines([t or "" for t in texts])
            if cut:
                warnings.append(f"⚠ {kind} {n}: \"{' '.join(t or '' for t in texts).strip()}\" "
                                "is too long for two 20-character lines and was shortened.")
            show[key].append({"line1": line1, "line2": line2, "color": None})
    for button, route in zip(show["destinations"], client.get_routes(outputs)):
        button["route"] = route if route and route <= inputs else None
    if missing:
        warnings.insert(0, f"⚠ The {client.BRAND} didn't return {missing} name(s); they're blank here.")
    return show, warnings


def fit_notes(show, current):
    """What in the show the router has no room for."""
    notes = []
    for kind, key in KINDS:
        have, want = len(current[key]), len(show[key])
        if want > have:
            notes.append(f"⚠ This router has {have} {key}. {kind}s {have + 1}–{want} "
                         "in the show weren't sent.")
    return notes


def plan_changes(show, current, names, routes, lines, locked=()):
    """Only what differs from the router. Returns (changes, notes).

    A change is (type, kind, number, line, value). Routes go last.
    """
    changes, notes = [], []
    if names:
        for kind, key in KINDS:
            for n, (want, have) in enumerate(zip(show[key], current[key]), 1):
                for line, (a, b) in enumerate(zip(router_lines(want, lines), router_lines(have, lines)), 1):
                    if a != b:
                        changes.append(("name", kind, n, line, a))
    if routes:
        inputs = len(current["sources"])
        for n, (want, have) in enumerate(zip(show["destinations"], current["destinations"]), 1):
            if not want["route"] or want["route"] == have["route"]:
                continue
            if want["route"] > inputs:
                notes.append(f"⚠ Destination {n} is fed by source {want['route']}, but this router "
                             f"has only {inputs} sources. Not sent.")
            elif n in locked:
                notes.append(f"⚠ Destination {n} is locked by someone else. Not sent.")
            else:
                changes.append(("route", "Destination", n, None, want["route"]))
    return changes, notes


def describe(change, lines=2):
    what, kind, n, line, value = change
    if what == "name":
        return f"{kind} {n}{f' line {line}' if lines == 2 else ''} → \"{value}\""
    return f"{kind} {n} from source {value}"


def _apply(client, change):
    what, kind, n, line, value = change
    if what == "name":
        return client.set_label(kind, n, line, value)
    return client.set_route(n, value)


def _read_back(client, change):
    what, kind, n, line, _ = change
    if what == "name":
        return client.get_label(kind, n, line)
    return client.get_route(n)


def send_show(client, show, names, routes, save_backup, report=lambda *_: None):
    """Send the differences, then read each one back. Returns log lines."""
    current, log = read_show(client, report)
    log.insert(0, f"Connected to {client.model()} ({len(current['sources'])}×{len(current['destinations'])}).")
    log += fit_notes(show, current)
    changes, notes = plan_changes(show, current, names, routes, client.LINES,
                                  client.locked_outputs() if routes else ())
    log += notes
    if not changes:
        return log + [f"✓ The {client.BRAND} already matches this show. Nothing to send."]
    log.append(f"Backup of the old setup: {save_backup(current)}")
    say = lambda change: describe(change, client.LINES)

    sent = 0
    try:
        for change in changes:
            report(sent, len(changes), "Sending " + say(change))
            if not _apply(client, change):
                log.append("✗ Rejected: " + say(change))
            sent += 1
        report(sent, len(changes), "Checking")
        client.refresh()
        problems = 0
        for i, change in enumerate(changes, 1):
            report(i, len(changes), "Checking " + say(change))
            have = _read_back(client, change)
            if (have.strip() if isinstance(have, str) else have) != change[4]:
                problems += 1
                shown = "nothing" if have is None else f'"{have}"'
                log.append(f"⚠ {say(change)}: the {client.BRAND} shows {shown}")
    except Exception as e:
        raise RuntimeError(f"{e} Stopped after sending {sent} of {len(changes)} changes. "
                           f"{log[-1]}") from e
    counts = {t: sum(c[0] == t for c in changes) for t in ("name", "route")}
    log.append(f"Sent {counts['name']} name(s) and {counts['route']} route(s).")
    log.append(f"✓ Checked: the {client.BRAND} has every change." if not problems
               else f"⚠ {problems} change(s) didn't take. See above.")
    return log
