// The page: shows the current show, edits it, and asks the Python side to talk to the router.
// Colours are RouterBro's own: saved in the show, never sent to a router.

const $ = id => document.getElementById(id);
const FITS = 8;   // about how many characters show on a real KUMO button

// Routers a show can be built for, without one plugged in. size is [inputs, outputs].
// owned: one we have, so it can be tested on the real thing.
const ROUTERS = [
  {id: "kumo-1616", brand: "KUMO", name: "KUMO 1616", size: [16, 16], owned: true},
  {id: "kumo-3232", brand: "KUMO", name: "KUMO 3232", size: [32, 32], owned: true},
  {id: "kumo-1604", brand: "KUMO", name: "KUMO 1604", size: [16, 4], unsupported: true},
  {id: "kumo-6464", brand: "KUMO", name: "KUMO 6464", size: [64, 64], unsupported: true},
  {id: "vh-mini-4x2", brand: "Videohub", name: "Videohub Mini 4x2", size: [4, 2]},
  {id: "vh-mini-6x2", brand: "Videohub", name: "Videohub Mini 6x2", size: [6, 2]},
  {id: "vh-mini-8x4", brand: "Videohub", name: "Videohub Mini 8x4", size: [8, 4]},
  {id: "vh-10x10", brand: "Videohub", name: "Videohub 10x10 12G", size: [10, 10], owned: true},
  {id: "vh-micro-16", brand: "Videohub", name: "Micro Videohub 16x16", size: [16, 16]},
  {id: "vh-20x20", brand: "Videohub", name: "Videohub 20x20", size: [20, 20]},
  {id: "vh-40x40", brand: "Videohub", name: "Videohub 40x40", size: [40, 40]},
  {id: "vh-80x80", brand: "Videohub", name: "Videohub 80x80", size: [80, 80]},
  {id: "vh-120x120", brand: "Videohub", name: "Videohub 120x120", size: [120, 120]},
];
const BRANDS = {KUMO: "AJA KUMO", Videohub: "Blackmagic Videohub"};
const ioText = ([a, b]) => `${a} in, ${b} out`;

let show = blankShow(16, 16, "kumo-1616");
let dirty = false;
let lastMap = null;   // last imported map, so another router in it can be picked

function blankShow(inputs, outputs, router = null) {
  const button = (word, i) => ({line1: word, line2: String(i + 1), color: null});
  return {
    app: "routerbro", version: 2, name: "New Show", ...(router && {router}),
    sources: Array.from({length: inputs}, (_, i) => button("Source", i)),
    destinations: Array.from({length: outputs}, (_, i) => ({...button("Dest", i), route: null})),
  };
}

const counts = () => [show.sources.length, show.destinations.length];
const sizeText = ([a, b]) => `${a}×${b}`;

// ----- Drawing -----

function render() {
  $("showName").value = show.name;
  drawModelPick();
  drawTable($("sourceTable"), show.sources, "Source");
  drawTable($("destinationTable"), show.destinations, "Destination");
  refreshRouteMenus();
  drawPads();
}

// ----- Buttons view: plan routes by pressing buttons, like on the router. Nothing is sent. -----

let picked = null;   // the destination chosen in the Buttons view

function drawPads() {
  if ($("padsView").hidden) return;
  const name = n => n ? fullName(show.sources[n - 1]) || `Source ${n}` : "(don't change)";
  const route = picked === null ? null : show.destinations[picked].route;
  drawButtons($("buildPads"), {
    sources: show.sources,
    destinations: show.destinations.map(d => ({...d, sub: "← " + name(d.route)})),
    selected: picked, lit: picked === null ? null : route ? route - 1 : "extra",
    extra: {line1: "Don't", line2: "change", title: "Leave this destination's route as it is on the router."},
  }, {
    destination: i => { picked = picked === i ? null : i; drawPads(); },
    source: i => {
      if (picked === null) return say("Choose a destination first, then its source.");
      const d = show.destinations[picked];
      d.route = i === "extra" || d.route === i + 1 ? null : i + 1;   // pressing the lit source again clears it
      dirty = true;
      refreshRouteMenus();
      drawPads();
    },
  });
}

function setView(view) {
  localStorage.setItem("buildView", view);
  $("tablesView").hidden = view !== "table";
  $("padsView").hidden = view !== "buttons";
  $("viewTable").classList.toggle("on", view === "table");
  $("viewButtons").classList.toggle("on", view === "buttons");
  drawPads();
}
$("viewTable").onclick = () => setView("table");
$("viewButtons").onclick = () => setView("buttons");
document.addEventListener("keydown", e => { if (e.key === "Escape" && picked !== null) { picked = null; drawPads(); } });

function drawTable(table, buttons, word) {
  const isDest = word === "Destination";
  table.innerHTML = `<tr><th class="numCol">#</th><th class="keyCol">Button</th><th>Line 1</th><th>Line 2</th>
    <th class="colorCol">Colour</th>${isDest ? "<th>Fed by source</th>" : ""}</tr>`;
  buttons.forEach((button, i) => {
    const row = table.insertRow();
    row.innerHTML = `<td>${i + 1}</td><td><div class="key"><span></span><span></span></div></td>
      <td><input type="text" maxlength="20" data-line="line1" aria-label="${word} ${i + 1} line 1"></td>
      <td><input type="text" maxlength="20" data-line="line2" aria-label="${word} ${i + 1} line 2"></td>
      <td><select class="color" aria-label="${word} ${i + 1} colour" title="For RouterBro only. Not sent to the router."><option value="">(none)</option>${
        Object.entries(COLORS).map(([n, [name]]) => `<option value="${n}">${name}</option>`).join("")}</select></td>
      ${isDest ? `<td><select class="route" aria-label="Source for destination ${i + 1}"></select></td>` : ""}`;

    const drawKey = () => {
      const key = row.querySelector(".key");
      key.children[0].textContent = button.line1;
      key.children[1].textContent = button.line2;
      key.style.setProperty("--c", COLORS[button.color || 4][1]);
    };
    row.querySelectorAll("input").forEach(box => {
      const line = box.dataset.line;
      const mark = () => {
        const long = button[line].length > FITS;
        box.classList.toggle("long", long);
        box.title = long ? `Over ${FITS} characters: the end may not show on a KUMO button.` : "";
      };
      box.value = button[line];
      mark();
      box.oninput = () => {
        button[line] = box.value;
        dirty = true; mark(); drawKey();
        if (!isDest) refreshRouteMenus();
      };
      // Enter moves down to the same box in the next row.
      box.onkeydown = e => {
        if (e.key !== "Enter") return;
        const next = row.nextElementSibling;
        if (next) next.querySelector(`[data-line=${line}]`).select();
      };
    });
    const color = row.querySelector(".color");
    color.value = button.color || "";
    color.onchange = () => { button.color = Number(color.value) || null; dirty = true; drawKey(); };
    const route = row.querySelector(".route");
    if (route) route.onchange = () => { button.route = Number(route.value) || null; dirty = true; drawPads(); };
    drawKey();
  });
}

function refreshRouteMenus() {
  const options = `<option value="">(don't change)</option>` + show.sources.map((s, i) =>
    `<option value="${i + 1}">${i + 1}: ${escapeHtml(fullName(s))}</option>`).join("");
  document.querySelectorAll(".route").forEach((menu, i) => {
    menu.innerHTML = options;
    menu.value = show.destinations[i].route || "";
  });
}

function say(lines) {
  $("log").innerHTML = [].concat(lines).map(l =>
    `<div class="${l.startsWith("✓") ? "ok" : /^\s*[✗⚠]/.test(l) ? "bad" : ""}">${escapeHtml(l)}</div>`).join("");
}

function loadShow(next, isDirty) {
  show = next;
  dirty = isDirty;
  picked = null;
  render();
  remember();
}

// The working show is kept in the browser, so the Live page can use it and a reload keeps it.
const remember = () => saveWorking(show, dirty);
addEventListener("pagehide", remember);
document.addEventListener("visibilitychange", () => { if (document.hidden) remember(); });
addEventListener("storage", e => {   // the Live page changed it (opened a show or took the router's names)
  if (e.key !== WORKING) return;
  const saved = loadWorking();
  if (saved) { show = saved.show; dirty = saved.dirty; render(); say("The show was changed on the Live page."); }
});

const okToReplace = () => !dirty || confirm("Replace the current show? Unsaved changes will be lost.");

// ----- Show files -----

$("showName").oninput = () => { show.name = $("showName").value; dirty = true; };
$("newBtn").onclick = () => {
  if (!okToReplace()) return;
  forgetMap();
  loadShow(blankShow(...counts(), show.router), false);
};

// ----- Which router the show is for -----

// The show's router, or (for shows without one) the first model of the chosen brand with the show's size.
function showModel() {
  const sameSize = r => r.size.join("x") === counts().join("x");
  return ROUTERS.find(r => r.id === show.router && sameSize(r)) ||
    (!show.router && (ROUTERS.find(r => r.brand === brandName() && sameSize(r) && !r.unsupported) ||
                      ROUTERS.find(r => sameSize(r) && !r.unsupported)));
}

function drawModelPick() {
  const pick = $("modelPick");
  pick.innerHTML = Object.entries(BRANDS).map(([brand, label]) =>
    `<optgroup label="${label}">` + ROUTERS.filter(r => r.brand === brand).map(r =>
      `<option value="${r.id}"${r.unsupported ? " disabled" : ""}>${escapeHtml(r.name)} (${ioText(r.size)})` +
      `${r.unsupported ? " not supported yet" : ""}${r.owned ? " · You own this" : ""}</option>`).join("") + "</optgroup>").join("") +
    `<optgroup label="Other"><option value="other">Other size…</option></optgroup>`;
  const model = showModel();
  if (model) return void (pick.value = model.id);
  pick.querySelector('[value="other"]').before(new Option(`Other (${ioText(counts())})`, "custom"));
  pick.value = "custom";
}

function resizeShow(inputs, outputs, router) {
  const [haveIn, haveOut] = counts();
  if ((inputs < haveIn || outputs < haveOut) &&
      !confirm(`Make this show ${ioText([inputs, outputs])}? Sources above ${inputs} and destinations above ${outputs} will be dropped.`))
    return false;
  const blank = blankShow(inputs, outputs, router);
  for (const key of ["sources", "destinations"]) blank[key] = blank[key].map((b, i) => show[key][i] || b);
  blank.destinations.forEach(d => { if (d.route > inputs) d.route = null; });
  blank.name = show.name;
  loadShow(blank, true);
  return true;
}

$("modelPick").onchange = () => {
  const value = $("modelPick").value;
  if (value === "custom") return;
  if (value === "other") {
    const answer = prompt("Inputs × outputs, e.g. 12x6:", counts().join("x"));
    const match = /^\s*(\d+)\s*[x×*,\s]\s*(\d+)\s*$/i.exec(answer || "");
    const [inputs, outputs] = match ? [+match[1], +match[2]] : [];
    if (!match || !(inputs >= 1 && inputs <= 288 && outputs >= 1 && outputs <= 288)) {
      if (answer !== null) say("⚠ Type a size like 12x6 (1 to 288 each).");
      return drawModelPick();
    }
    if (!resizeShow(inputs, outputs, null)) drawModelPick();
    return;
  }
  const model = ROUTERS.find(r => r.id === value);
  if (!resizeShow(...model.size, model.id)) return drawModelPick();
  if (brandName() !== model.brand) { $("brand").value = model.brand; $("brand").onchange(); }
  say(`✓ This show is for a ${BRANDS[model.brand].split(" ")[0]} ${model.name}: ${ioText(model.size)}.`);
};

$("saveBtn").onclick = async () => {
  const fileName = (show.name.replace(/[^\w\-. ]+/g, "").trim() || "RouterBro show") + ".json";
  const text = JSON.stringify(show, null, 2);
  if (window.routerbroDesktop) {   // the desktop app: a real Save dialog
    const saved = await window.routerbroDesktop.saveFile(fileName, text);
    if (!saved) return;
    dirty = false;
    remember();
    return say(`✓ Saved ${saved}.`);
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], {type: "application/json"}));
  link.download = fileName;
  link.click();
  URL.revokeObjectURL(link.href);
  dirty = false;
  remember();
  say(`✓ Saved ${link.download} to your Downloads folder.`);
};

$("openBtn").onclick = () => $("fileInput").click();
$("fileInput").onchange = async e => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file || !okToReplace()) return;
  try {
    const body = await openShowFile(file);   // .json, or a Videohub Loader .txt
    forgetMap();
    loadShow(body.show, false);
    say([`✓ Opened ${file.name} (${sizeText(counts())})`, ...body.log]);
  } catch (err) { say("✗ " + err.message); }
};


// ----- draw.io import -----

function forgetMap() { lastMap = null; $("routerPickWrap").hidden = true; }

function applyMap(map, routerId) {
  const result = pagesToShow(map.pages, ...counts(), routerId);
  const next = blankShow(...counts(), show.router);
  next.name = map.name;
  const named = (b, name, i, word) => {
    if (name === `${word} ${i + 1}`) return;   // not in the map
    [b.line1, b.line2] = splitName(name);
  };
  next.sources.forEach((b, i) => named(b, result.show.inputs[i], i, "Input"));
  next.destinations.forEach((b, i) => {
    named(b, result.show.outputs[i], i, "Output");
    const source = result.show.routes[i];
    b.route = source === null ? null : source + 1;
  });
  lastMap = {...map, routerId: result.routerId};
  loadShow(next, true);
  $("routerPick").innerHTML = result.candidates.map(c => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`).join("");
  $("routerPick").value = result.routerId;
  $("routerPickWrap").hidden = false;
  const long = [...next.sources, ...next.destinations].filter(b => b.line1.length > FITS || b.line2.length > FITS).length;
  say([`Imported ${map.fileName}`, ...result.notes,
    ...(long ? [`⚠ ${long} name(s) may be too long for a KUMO button. They're outlined in orange.`] : [])]);
}

$("drawioBtn").onclick = () => $("drawioInput").click();
$("drawioInput").onchange = async e => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file || !okToReplace()) return;
  try {
    applyMap({pages: await readDrawioXml(await file.text()), fileName: file.name,
              name: file.name.replace(/\.(drawio|xml)$/i, "")}, null);
  } catch (err) { say("✗ " + err.message); }
};
$("routerPick").onchange = () => {
  if (!confirm("Import again using this router? Edits made since the import will be lost.")) {
    $("routerPick").value = lastMap.routerId;
    return;
  }
  try { applyMap(lastMap, $("routerPick").value); } catch (err) { say("✗ " + err.message); }
};

// ----- Routes -----

$("oneToOneBtn").onclick = () => {
  show.destinations.forEach((d, i) => { d.route = i < show.sources.length ? i + 1 : null; });
  dirty = true; refreshRouteMenus(); drawPads();
};
$("clearRoutesBtn").onclick = () => { show.destinations.forEach(d => { d.route = null; }); dirty = true; refreshRouteMenus(); drawPads(); };

// ----- Talking to the router (through the Python side) -----

// Each router type remembers its own IP. "kumoIP" is from KUMO Flow.
const brandName = () => $("brand").value;
const ipKey = () => "ip:" + brandName();
$("brand").value = localStorage.getItem("brand") || "KUMO";
$("ip").value = localStorage.getItem(ipKey()) || (brandName() === "KUMO" && localStorage.getItem("kumoIP")) || "";
$("brand").onchange = () => {
  localStorage.setItem("brand", brandName());
  $("ip").value = localStorage.getItem(ipKey()) || "";
  drawModelPick();   // a show with no router follows the brand picked here
};

const post = (path, body) => fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});

async function routerJob(path, body) {
  localStorage.setItem(ipKey(), $("ip").value.trim());
  const controls = document.querySelectorAll("button, input, select");
  controls.forEach(c => { c.disabled = true; });   // the show must not change mid-job
  const bar = $("progress");
  bar.hidden = false;
  bar.removeAttribute("value");
  say("Connecting…");
  try {
    let reply;
    try { reply = await post(path, {brand: brandName(), ip: $("ip").value, ...body}); }
    catch { throw new Error("RouterBro isn't running. Start it again, then retry."); }
    const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
    let text = "", result = null;
    for (;;) {
      const {value, done} = await reader.read();
      text += value || "";
      if (done) text += "\n";
      const lines = text.split("\n");
      text = lines.pop();
      for (const line of lines.filter(Boolean)) {
        const message = JSON.parse(line);
        if (message.error) throw new Error(message.error);
        if (message.result) result = message.result;
        else { bar.max = message.total; bar.value = message.done; say(message.text); }
      }
      if (done) break;
    }
    if (!result) throw new Error("The connection ended early. Read from the router to see what it has now.");
    return result;
  } finally {
    bar.hidden = true;
    controls.forEach(c => { c.disabled = false; });
  }
}

$("testBtn").onclick = async () => {
  try {
    const {inputs, outputs, model} = await routerJob("/api/test", {});
    const [haveIn, haveOut] = counts();
    say([`✓ Found ${model} (${sizeText([inputs, outputs])}).`,
      ...(haveIn > inputs || haveOut > outputs ? [`⚠ This show is ${sizeText(counts())}. Only what fits will be sent.`]
        : haveIn < inputs || haveOut < outputs ? [`This show is ${sizeText(counts())}. The rest of the router is left as it is.`] : [])]);
  } catch (err) { say("✗ " + err.message); }
};

$("readBtn").onclick = async () => {
  if (!okToReplace()) return;
  try {
    const result = await routerJob("/api/read", {});
    // Colours aren't on the router: keep the ones on screen.
    for (const key of ["sources", "destinations"])
      result.show[key].forEach((b, i) => { b.color = show[key][i]?.color || null; });
    forgetMap();
    loadShow(result.show, true);
    say([`✓ Read the ${brandName()}'s names and routes (${sizeText(counts())}). Colours were kept. Save the show to keep a copy.`,
      ...result.log]);
  } catch (err) { say("✗ " + err.message); }
};

$("sendBtn").onclick = async () => {
  const names = $("sendNames").checked, routes = $("sendRoutes").checked;
  if (!names && !routes) return say("⚠ Tick Names or Routes first.");
  const count = show.destinations.filter(d => d.route).length;
  const parts = [names && "names", routes && `${count} route(s)`].filter(Boolean).join(" and ");
  if (!confirm(`Send ${parts} to the ${brandName()} at ${$("ip").value}?` +
    (routes && count ? "\n\nRoutes go live right away. Outputs will switch." : ""))) return;
  try { say((await routerJob("/api/send", {show, names, routes})).log); }
  catch (err) { say("✗ " + err.message); }
};

const saved = loadWorking();
if (saved) [show, dirty] = [saved.show, saved.dirty];
else if (brandName() === "Videohub") show = blankShow(10, 10, "vh-10x10");
render();
setView(localStorage.getItem("buildView") || "table");
setupThemePicker($("themePick"));
say(saved ? `Picked up where you left off: ${show.name || "the show"}.` : "Pick the router a show is for and build it here, open one, or import a map. With a router connected, enter its IP and read what it has now.");
