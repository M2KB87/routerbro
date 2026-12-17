// Shared by the Build page (app.js) and the Live page (live.js): colours, the router buttons,
// and the working show both pages use.

// Names from AJA's KUMO examples. RouterBro's own: never sent to a router. Shows store the number,
// so these can be retuned without touching saved shows. Same brightness, so none shouts louder.
const COLORS = {1: ["Red", "#e5484d"], 2: ["Orange", "#f76b15"], 3: ["Gold", "#ffc53d"], 4: ["Default", "#8b93a1"],
  5: ["Green", "#30a46c"], 6: ["Mint", "#12a594"], 7: ["Blue", "#3e63dd"], 8: ["Purple", "#8e4ec6"], 9: ["Pink", "#d6409f"]};

// ----- Themes (style.css). The page's <head> sets data-theme before drawing, so there's no flash. -----
const THEMES = {broadcast: "Broadcast", neon: "Neon", glass: "Frosted glass"};

function setupThemePicker(select) {
  const current = THEMES[localStorage.getItem("theme")] ? localStorage.getItem("theme") : "broadcast";
  select.innerHTML = Object.entries(THEMES).map(([key, name]) => `<option value="${key}">${name}</option>`).join("");
  select.value = current;
  document.documentElement.dataset.theme = current;
  select.onchange = () => {
    localStorage.setItem("theme", select.value);
    document.documentElement.dataset.theme = select.value;
  };
  addEventListener("storage", e => {   // changed on the other page
    if (e.key === "theme" && THEMES[e.newValue]) { select.value = e.newValue; document.documentElement.dataset.theme = e.newValue; }
  });
}

function escapeHtml(s) { return String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c])); }

const tidy = text => String(text || "").replace(/\s+/g, " ").trim();
const fullName = b => tidy(`${b.line1} ${b.line2}`);

// What a router with `lines` name lines per button shows for a show button (show.py router_lines).
const routerLines = (button, lines) => lines === 2 ? [tidy(button.line1), tidy(button.line2)] : [fullName(button)];

// A router's name lines → [line1, line2] (show.py show_lines / split_name).
function showLines(texts) {
  if (texts.length > 1) return texts.slice(0, 2).map(t => tidy(t).slice(0, 20));
  const name = tidy(texts[0]).replace(/"/g, "'").replace(/\\/g, "/");
  if (name.length <= 20 && (name.length < 8 || !name.includes(" "))) return [name, ""];
  const words = name.split(" ");
  if (words.length === 1) return [name.slice(0, 20), name.slice(20, 40)];
  let best = null;
  for (let i = 1; i < words.length; i++) {
    const a = words.slice(0, i).join(" "), b = words.slice(i).join(" ");
    if (!best || Math.max(a.length, b.length) < best.longest) best = {a, b, longest: Math.max(a.length, b.length)};
  }
  return [best.a.slice(0, 20), best.b.slice(0, 20)];
}

// ----- The router buttons: sources on top, destinations below, like a KUMO panel -----
// sources: [{line1, line2, color, mark?}]   destinations: [{line1, line2, color, sub, locked?, mark?}]
// selected: destination index or null. lit / pending: source index, "extra" or null.
// extra: an added last source button, like {line1: "Don't", line2: "change"}.
// on.source(i) / on.destination(i), with i counted from 0 (or "extra").
function drawButtons(box, {sources, destinations, selected = null, lit = null, pending = null, extra = null}, on) {
  const pad = (kind, i, b, classes, sub) =>
    `<button type="button" class="pad ${classes}" data-kind="${kind}" data-i="${i}"
      style="--c:${COLORS[b.color || 4][1]}" title="${escapeHtml(b.title || "")}">
      <i>${i === "extra" ? "" : i + 1}</i><span>${escapeHtml(b.line1)}</span><span>${escapeHtml(b.line2)}</span>
      ${sub == null ? "" : `<small>${escapeHtml(sub)}</small>`}</button>`;
  const sourcePads = sources.map((b, i) => pad("source", i, b,
    [lit === i && "lit", pending === i && "pending", b.mark && "mark"].filter(Boolean).join(" ")));
  if (extra) sourcePads.push(pad("source", "extra", {...extra, color: null},
    ["extra", lit === "extra" && "lit", pending === "extra" && "pending"].filter(Boolean).join(" ")));
  box.innerHTML = `<div class="padLabel">Sources</div><div class="pads">${sourcePads.join("")}</div>
    <div class="padLabel">Destinations</div><div class="pads">${destinations.map((b, i) => pad("destination", i, b,
      [selected === i && "selected", b.locked && "locked", b.mark && "mark"].filter(Boolean).join(" "), b.sub)).join("")}</div>`;
  box.onclick = e => {
    const button = e.target.closest(".pad");
    if (!button) return;
    const i = button.dataset.i === "extra" ? "extra" : Number(button.dataset.i);
    (button.dataset.kind === "source" ? on.source : on.destination)(i);
  };
}

// ----- The working show: whatever is open in Build, kept in the browser so Live can use it -----
const WORKING = "routerbro.working";

function loadWorking() {
  try {
    const saved = JSON.parse(localStorage.getItem(WORKING));
    return saved && Array.isArray(saved.show?.sources) && Array.isArray(saved.show?.destinations) ? saved : null;
  } catch { return null; }
}

function saveWorking(show, dirty) {
  try { localStorage.setItem(WORKING, JSON.stringify({show, dirty})); } catch { /* full: not worth stopping for */ }
}

// Open a .json show or a Videohub Loader .txt through the Python side. Returns {show, log}.
async function openShowFile(file) {
  const text = await file.text();
  let reply;
  const post = (path, body) => fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  if (/\.txt$/i.test(file.name)) {
    reply = await post("/api/open-videohub-text", {text, name: file.name.replace(/\.txt$/i, "")});
  } else {
    let data;
    try { data = JSON.parse(text); } catch { throw new Error("That isn't a RouterBro show file."); }
    reply = await post("/api/validate", {show: data});
  }
  const body = await reply.json();
  if (body.error) throw new Error(body.error);
  return body;
}
