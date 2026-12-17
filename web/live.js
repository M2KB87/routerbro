// The Live page: the router's buttons, switching the real router. Shared parts are in shared.js.
// The Python side keeps one connection open and sends the whole live state each time it changes.

const $ = id => document.getElementById(id);
const UNDO_KEEP = 10;

let snap = {status: "off", sources: [], destinations: [], routes: [], locked: [], log: [], lines: 2};
let working = loadWorking();   // {show, dirty} from Build, or null
let selected = null;           // destination index
let pending = null;            // source chosen in Take mode, waiting for Take
let undoStack = [];            // {d, from, to}: destination index, source numbers
let busy = false;

const post = async (path, body) => {
  let reply;
  try {
    reply = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  } catch { throw new Error("RouterBro isn't running. Start it again."); }
  const data = await reply.json();
  if (data.error) throw new Error(data.error);
  return data;
};

function note(text, bad = false) {
  $("note").textContent = text;
  $("note").className = "note" + (bad ? " bad" : text.startsWith("✓") ? " ok" : "");
}

// ----- Names: the show's names win; the router's fill in where the show has none -----

const show = () => working?.show || null;

function button(key, i) {
  const ours = show()?.[key][i];
  const theirs = showLines(snap[key][i] || [""]);
  const b = ours ? {...ours} : {line1: theirs[0], line2: theirs[1], color: null};
  if (ours && differs(key, i)) {
    b.mark = true;
    b.title = `The router has "${tidy((snap[key][i] || []).join(" "))}". Our show says "${fullName(ours)}".`;
  }
  return b;
}

function differs(key, i) {
  const ours = show()?.[key][i];
  if (!ours || !snap[key][i]) return false;
  const a = routerLines(ours, snap.lines), b = snap[key][i].map(tidy);
  return a.some((t, n) => t !== b[n]);
}

const mismatches = () => ["sources", "destinations"].reduce(
  (count, key) => count + snap[key].filter((_, i) => differs(key, i)).length, 0);

const sourceName = n => n ? fullName(button("sources", n - 1)) || `Source ${n}` : "?";
const destName = i => fullName(button("destinations", i)) || `Destination ${i + 1}`;

// ----- Drawing -----

function draw() {
  const live = snap.status === "live", connected = snap.status !== "off";
  document.body.className = "livePage " + snap.status;
  $("status").textContent = {
    off: snap.message ? "✗ " + snap.message : "Not connected",
    connecting: snap.message || "Connecting…",
    live: `● LIVE: ${snap.model} at ${snap.ip}`,
    lost: "✗ Connection lost",
  }[snap.status];
  $("connectBtn").textContent = connected ? "Disconnect" : "Connect";
  $("connectBtn").classList.toggle("primary", !connected);
  $("brand").disabled = $("ip").disabled = connected;
  if (connected && snap.ip) { $("brand").value = snap.brand; $("ip").value = snap.ip; }   // what it's really on
  $("lostBar").hidden = snap.status !== "lost";
  $("lostBar").textContent = "Connection lost. Buttons are locked until the router is back. " + (snap.message || "");
  $("offline").hidden = snap.sources.length > 0;
  $("livePads").hidden = snap.sources.length === 0;
  $("livePads").classList.toggle("frozen", !live);

  const s = show();
  $("showLine").innerHTML = s
    ? `Show: <b>${escapeHtml(s.name || "Untitled")}</b> <span class="dim">(the show open in Build${working.dirty ? ", not saved yet" : ""})</span>`
    : `<span class="dim">No show open: using the router's names.</span>`;
  const count = live ? mismatches() : 0;
  $("namesBar").hidden = count === 0;
  $("namesText").textContent = `⚠ ${count} name(s) on the router differ from the show. They're marked with ≠.`;

  if (selected !== null && selected >= snap.destinations.length) selected = null;
  const route = selected === null ? null : snap.routes[selected];
  drawButtons($("livePads"), {
    sources: snap.sources.map((_, i) => button("sources", i)),
    destinations: snap.destinations.map((_, i) => ({
      ...button("destinations", i),
      locked: snap.locked.includes(i + 1),
      sub: (snap.locked.includes(i + 1) ? "🔒 " : "") + "← " + sourceName(snap.routes[i]),
    })),
    selected, lit: route ? route - 1 : null, pending,
  }, {destination: chooseDestination, source: chooseSource});

  const take = $("takeMode").checked;
  $("takeBtn").hidden = !take;
  $("takeBtn").disabled = pending === null || !live;
  $("takeBtn").classList.toggle("armed", pending !== null && live);
  $("undoBtn").disabled = !undoStack.length || !live;
  $("liveLog").innerHTML = snap.log.slice().reverse().map(l =>
    `<div class="${l.text.startsWith("✓") ? "ok" : /^[✗⚠]/.test(l.text) ? "bad" : ""}"><span class="dim">${l.time}</span> ${escapeHtml(l.text)}</div>`).join("");
}

// ----- Routing -----

function chooseDestination(i) {
  selected = selected === i ? null : i;
  pending = null;
  note(selected === null ? "" : snap.locked.includes(i + 1)
    ? `🔒 ${destName(i)} is locked by someone else.` : `${destName(i)}: choose a source.`);
  draw();
}

function chooseSource(i) {
  if (snap.status !== "live") return;
  if (selected === null) return note("Choose a destination first, then a source.");
  if (snap.locked.includes(selected + 1)) return note(`🔒 ${destName(selected)} is locked by someone else.`, true);
  if ($("takeMode").checked) {
    pending = pending === i || snap.routes[selected] === i + 1 ? null : i;
    note(pending === null ? "" : `Press Take to put ${sourceName(i + 1)} on ${destName(selected)}.`);
    return draw();
  }
  routeNow(selected, i + 1);
}

async function routeNow(d, source, undo = false) {
  if (busy) return;
  const from = snap.routes[d];
  if (from === source && !undo) return;
  busy = true;
  try {
    await post("/api/live/route", {destination: d + 1, source, undo,
                                   names: {destination: destName(d), source: sourceName(source)}});
    if (!undo) undoStack = [...undoStack, {d, from, to: source}].slice(-UNDO_KEEP);
    note(`✓ ${destName(d)} ← ${sourceName(source)}`);
  } catch (err) { note("✗ " + err.message, true); }
  finally { busy = false; pending = null; draw(); }
}

$("takeBtn").onclick = () => { if (pending !== null && selected !== null) routeNow(selected, pending + 1); };
$("takeMode").checked = localStorage.getItem("takeMode") === "on";
$("takeMode").onchange = () => {
  localStorage.setItem("takeMode", $("takeMode").checked ? "on" : "off");
  pending = null;
  draw();
};

$("undoBtn").onclick = () => {
  const last = undoStack[undoStack.length - 1];
  if (!last) return;
  if (!last.from) { undoStack.pop(); draw(); return note("✗ RouterBro doesn't know what that destination had before.", true); }
  const now = snap.routes[last.d];
  if (now !== last.to && !confirm(`${destName(last.d)} has changed since (it's on ${sourceName(now)} now). ` +
      `Put ${sourceName(last.from)} back anyway?`)) return;
  undoStack.pop();
  routeNow(last.d, last.from, true);
};

document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  if (pending !== null) pending = null; else selected = null;
  note("");
  draw();
});

// ----- Connecting. Router type and IP are shared with Build. -----

const ipKey = () => "ip:" + $("brand").value;
$("brand").value = localStorage.getItem("brand") || "KUMO";
$("ip").value = localStorage.getItem(ipKey()) || "";
$("brand").onchange = () => {
  localStorage.setItem("brand", $("brand").value);
  $("ip").value = localStorage.getItem(ipKey()) || "";
};

$("connectBtn").onclick = async () => {
  try {
    if (snap.status !== "off") {
      if (!confirm("Disconnect from the router? Its routes stay as they are.")) return;
      await post("/api/live/disconnect", {});
    } else {
      localStorage.setItem(ipKey(), $("ip").value.trim());
      localStorage.setItem("brand", $("brand").value);
      undoStack = [];
      await post("/api/live/connect", {brand: $("brand").value, ip: $("ip").value.trim()});
    }
    note("");
  } catch (err) { note("✗ " + err.message, true); }
};

// The live state, pushed by the Python side whenever anything changes.
const events = new EventSource("/api/live/events");
events.onmessage = e => { snap = JSON.parse(e.data); draw(); };
events.onerror = () => note("✗ Lost touch with RouterBro. Is it still running? Retrying…", true);
events.onopen = () => { if ($("note").textContent.includes("Lost touch")) note(""); };

// ----- The show -----

addEventListener("storage", e => { if (e.key === WORKING) { working = loadWorking(); draw(); } });

$("openBtn").onclick = () => $("fileInput").click();
$("fileInput").onchange = async e => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  if (working?.dirty && !confirm("Replace the show open in Build? Its unsaved changes will be lost.")) return;
  try {
    const body = await openShowFile(file);
    working = {show: body.show, dirty: false};
    saveWorking(working.show, false);
    note(`✓ Opened ${file.name}. Build has it too.`);
    draw();
  } catch (err) { note("✗ " + err.message, true); }
};

$("sendNamesBtn").onclick = async () => {
  if (!confirm(`Put the show's names on the ${snap.brand}? Only the ones that differ are changed. ` +
      "A backup of the router's names is saved first.")) return;
  try {
    const {sent} = await post("/api/live/names", {show: show()});
    note(`✓ Sent ${sent} name(s) to the router.`);
  } catch (err) { note("✗ " + err.message, true); }
};

$("useRouterNamesBtn").onclick = () => {
  const s = show();
  let changed = 0;
  for (const key of ["sources", "destinations"])
    snap[key].forEach((texts, i) => {
      if (!differs(key, i)) return;
      [s[key][i].line1, s[key][i].line2] = showLines(texts);
      changed++;
    });
  working.dirty = true;
  saveWorking(s, true);
  note(`✓ Took ${changed} name(s) from the router. Save the show on the Build page to keep them.`);
  draw();
};

setupThemePicker($("themePick"));
draw();
