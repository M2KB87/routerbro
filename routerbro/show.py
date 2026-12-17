"""The show: names, colours and routes for one router of either brand. No network or UI here.

{ "app": "routerbro", "version": 2, "name": "...", "router": "kumo-3232",
  "sources":      [ {"line1", "line2", "color"} ... ],
  "destinations": [ {"line1", "line2", "color", "route"} ... ] }

A KUMO shows line1 and line2 on its buttons; a Videohub gets one label, "line1 line2".
color (1-9) is RouterBro's own and is never sent to a router.
route is a source number from 1. null means "leave it alone".
router (optional) is the model the show was built for, from ROUTERS in web/app.js. It only
picks the page's menus; a show can still be sent to any router.
KUMO Flow shows (app "kumo-flow", version 1) open as they are.
"""

APP, VERSION = "routerbro", 2
MAX_BUTTONS = 288   # the biggest Videohub
MAX_LINE = 20       # a KUMO name line


class ShowError(ValueError):
    pass


def tidy(text):
    return " ".join(str(text or "").split())


def join_name(line1, line2):
    """Two KUMO lines → one Videohub label."""
    return tidy(f"{line1} {line2}")


def split_name(name):
    """One label → (line1, line2, shortened). Splits at the space that best balances the lines,
    the same way splitName() does in web/drawioImport.js."""
    name = tidy(name).replace('"', "'").replace("\\", "/")
    if len(name) <= MAX_LINE and (len(name) < 8 or " " not in name):
        return name, "", False
    words = name.split(" ")
    if len(words) == 1:
        a, b = name[:MAX_LINE], name[MAX_LINE:]
    else:
        a, b = min(((" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))),
                   key=lambda pair: max(len(pair[0]), len(pair[1])))
    return a[:MAX_LINE], b[:MAX_LINE], len(a) > MAX_LINE or len(b) > MAX_LINE


def router_lines(button, lines):
    """What a router with `lines` name lines per button should show for this button."""
    if lines == 2:
        return [button["line1"], button["line2"]]
    return [join_name(button["line1"], button["line2"])]


def show_lines(texts):
    """A router's name lines → (line1, line2, shortened)."""
    if len(texts) == 1:
        return split_name(texts[0] or "")
    a, b = (tidy(t).replace('"', "'").replace("\\", "/") for t in texts)
    return a[:MAX_LINE], b[:MAX_LINE], len(a) > MAX_LINE or len(b) > MAX_LINE


def _whole_number(value, low, high, what):
    if value is None:
        return None
    if type(value) is not int or not low <= value <= high:
        raise ShowError(f"{what} must be between {low} and {high}.")
    return value


def validate_show(data):
    """Return a clean copy of the show, or raise ShowError."""
    if not isinstance(data, dict) or data.get("app") not in (APP, "kumo-flow"):
        raise ShowError("That isn't a RouterBro show file.")
    clean = {"app": APP, "version": VERSION, "name": str(data.get("name") or "")}
    if isinstance(data.get("router"), str) and data["router"].strip():
        clean["router"] = data["router"].strip()[:40]
    for key, word in (("sources", "Source"), ("destinations", "Destination")):
        buttons = data.get(key)
        if not isinstance(buttons, list) or not 1 <= len(buttons) <= MAX_BUTTONS:
            raise ShowError(f"A show needs 1 to {MAX_BUTTONS} {key}.")
        clean[key] = []
        for number, button in enumerate(buttons, 1):
            if not isinstance(button, dict):
                raise ShowError(f"{word} {number} is damaged.")
            item = {}
            for line in ("line1", "line2"):
                text = tidy(button.get(line))
                if len(text) > MAX_LINE:
                    raise ShowError(f"{word} {number}: \"{text}\" is over {MAX_LINE} characters.")
                if '"' in text or "\\" in text:
                    raise ShowError(f"{word} {number}: a name can't contain \" or \\.")
                item[line] = text
            item["color"] = _whole_number(button.get("color"), 1, 9, f"{word} {number} colour")
            if key == "destinations":
                item["route"] = button.get("route")   # checked below, once sources are known
            clean[key].append(item)
    for number, item in enumerate(clean["destinations"], 1):
        item["route"] = _whole_number(item["route"], 1, len(clean["sources"]),
                                      f"Destination {number} route")
    return clean


def show_from_videohub_text(text, name):
    """Open a Videohub Loader .txt show. Returns (show, warnings)."""
    blocks, header = {}, None
    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            header = None
        elif line.endswith(":") and line[:-1].replace(" ", "").isalpha() and line.isupper():
            header = blocks.setdefault(line, {})
        elif header is not None:
            number, _, value = raw.strip("\n").partition(" ")
            if number.isdigit():
                header[int(number)] = value
    inputs, outputs = blocks.get("INPUT LABELS:", {}), blocks.get("OUTPUT LABELS:", {})
    routing = blocks.get("VIDEO OUTPUT ROUTING:", {})
    if not (inputs or outputs or routing):
        raise ShowError("That file doesn't look like a Videohub show file.")
    n_in = max(inputs, default=-1) + 1 or max((int(v) for v in routing.values() if v.strip().isdigit()),
                                              default=-1) + 1 or 1
    n_out = max([*outputs, *routing], default=-1) + 1 or 1
    if n_in > MAX_BUTTONS or n_out > MAX_BUTTONS:
        raise ShowError(f"That show has more than {MAX_BUTTONS} inputs or outputs.")
    show, warnings = {"app": APP, "version": VERSION, "name": name}, []
    for key, word, labels, count in (("sources", "Source", inputs, n_in),
                                     ("destinations", "Destination", outputs, n_out)):
        show[key] = []
        for i in range(count):
            line1, line2, cut = split_name(labels.get(i, ""))
            if cut:
                warnings.append(f"⚠ {word} {i + 1}: \"{tidy(labels[i])}\" is too long for two "
                                f"{MAX_LINE}-character lines and was shortened.")
            show[key].append({"line1": line1, "line2": line2, "color": None})
    for o, button in enumerate(show["destinations"]):
        value = routing.get(o, "").strip()
        button["route"] = int(value) + 1 if value.isdigit() and int(value) < n_in else None
    return show, warnings
