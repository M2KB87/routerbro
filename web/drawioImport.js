// Carried over from the Videohub Loader (videohub_loader.py). Plain functions, no page code.
// ----- Import a draw.io signal-flow map -----
// How it reads the map:
//  * Each grouped shape is a device (PC1, NOVA, Fiber Tx...). Small boxes inside it are its ports.
//  * The device with the most cables going in AND out is treated as the router.
//  * Ports on the router's left side are inputs, right side are outputs (top to bottom).
//  * Input names come from tracing each cable back to its source device;
//    output names from tracing forward to the destination. Unnamed boxes (like
//    converters) and numbered In/Out boxes (like fiber Tx/Rx) are passed through.
//  * Routing: give a router OUTPUT cable a label with the input it should
//    carry, like "In 3" (can share a label with a length: "100' In 3"),
//    or the input's exact name ("P80 SDI1").

async function readDrawioXml(fileText) {
  // Returns every page of the map as {name, root}.
  const doc = new DOMParser().parseFromString(fileText, "text/xml");
  const diagrams = Array.from(doc.getElementsByTagName("diagram"));
  if (!diagrams.length) {
    if (doc.getElementsByTagName("mxGraphModel").length) return [{name: "Page-1", root: doc.documentElement}];
    throw new Error("That doesn't look like a draw.io file.");
  }
  const pages = [];
  for (const d of diagrams) {
    const name = d.getAttribute("name") || `Page-${pages.length + 1}`;
    if (d.getElementsByTagName("mxGraphModel").length) { pages.push({name, root: d}); continue; }
    // Older draw.io files store each page compressed. Unpack it.
    const bytes = Uint8Array.from(atob(d.textContent.trim()), c => c.charCodeAt(0));
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
    const xml = decodeURIComponent(await new Response(stream).text());
    pages.push({name, root: new DOMParser().parseFromString(xml, "text/xml").documentElement});
  }
  return pages;
}

// Import from whichever page has the most router-like device.
function pagesToShow(pages, maxIn, maxOut, routerId) {
  let best = null, lastError = null;
  for (const page of pages) {
    try {
      const r = drawioToShow(page.root, maxIn, maxOut, routerId);
      if (routerId && r.routerId !== routerId) continue;
      const score = r.candidates.length ? r.candidates[0].score : 0;
      if (!best || score > best.score) best = Object.assign(r, {score, page: page.name});
    } catch (e) { lastError = e; }
  }
  if (!best) throw lastError || new Error("Couldn't find a router on any page of the map.");
  if (pages.length > 1) best.notes.unshift(`Read page "${best.page}" (map has ${pages.length} pages).`);
  return best;
}

function drawioToShow(doc, maxIn, maxOut, routerId) {
  const notes = [];
  const list = Array.from(doc.getElementsByTagName("mxCell"));
  const cells = {};
  list.forEach(c => { cells[c.getAttribute("id")] = c; });
  const id = c => c.getAttribute("id");
  const isVertex = c => !!c && c.getAttribute("vertex") === "1";
  const isEdge = c => !!c && c.getAttribute("edge") === "1";
  const style = c => c.getAttribute("style") || "";

  // Shape text without the HTML formatting draw.io adds.
  const text = c => (c && c.getAttribute("value") || "")
    .replace(/<br\s*\/?>/gi, " ").replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"').replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();

  const geo = c => {
    const g = Array.from(c.childNodes).find(n => n.nodeName === "mxGeometry");
    const n = k => Number(g && g.getAttribute(k)) || 0;
    return {x: n("x"), y: n("y"), w: n("width"), h: n("height")};
  };
  // Position on the page (shapes inside a group are positioned relative to the group).
  const absPos = c => {
    let x = 0, y = 0, cur = c;
    while (isVertex(cur)) { const g = geo(cur); x += g.x; y += g.y; cur = cells[cur.getAttribute("parent")]; }
    return {x, y, w: geo(c).w, h: geo(c).h};
  };
  // The device a shape belongs to = its outermost group.
  const deviceOf = c => {
    let cur = c;
    while (isVertex(cells[cur.getAttribute("parent")])) cur = cells[cur.getAttribute("parent")];
    return cur;
  };

  // Text typed on a cable is either on the cable itself or in a small
  // label shape attached to it. Collect both.
  const cableLabels = {};   // a cable can carry several labels (length, "Fiber", "In 1"...)
  list.forEach(c => {
    const parent = cells[c.getAttribute("parent")];
    if (isVertex(c) && isEdge(parent) && text(c)) (cableLabels[id(parent)] = cableLabels[id(parent)] || []).push(text(c));
  });
  const labelsOf = e => [text(e), ...(cableLabels[id(e)] || [])].filter(Boolean);

  const members = {};   // device id -> every shape inside it (and itself)
  list.filter(c => isVertex(c) && !isEdge(cells[c.getAttribute("parent")])).forEach(c => {
    const d = id(deviceOf(c));
    (members[d] = members[d] || []).push(c);
  });
  const membersOf = dev => members[id(dev)] || [dev];

  const nameCache = {};
  const nameOf = dev => {
    if (id(dev) in nameCache) return nameCache[id(dev)];
    const kids = membersOf(dev);
    const label = kids.find(k => /^text;/.test(style(k)) && text(k));
    let best = label || null;
    if (!best) {
      // The name is on the device's main body: a shape covering more than half
      // the device. Small boxes (ports like "SDI", "HDMI") don't count.
      const dg = geo(dev), devArea = dg.w * dg.h;
      let bestArea = -1;
      kids.forEach(k => {
        const g = geo(k), a = g.w * g.h;
        if (text(k) && a > devArea * 0.5 && a > bestArea) { best = k; bestArea = a; }
      });
    }
    return (nameCache[id(dev)] = best ? text(best) : "");
  };
  const nameCell = dev => {
    const kids = membersOf(dev), name = nameOf(dev);
    return kids.find(k => /^text;/.test(style(k)) && text(k) === name) ||
           kids.filter(k => text(k) === name).sort((a, b) => geo(b).w * geo(b).h - geo(a).w * geo(a).h)[0];
  };

  // Cables, indexed by the shape they start and end at.
  const outgoing = {}, incoming = {};
  list.filter(isEdge).forEach(e => {
    const s = e.getAttribute("source"), t = e.getAttribute("target");
    if (s) (outgoing[s] = outgoing[s] || []).push(e);
    if (t) (incoming[t] = incoming[t] || []).push(e);
  });

  const numbered = (s, word) => { const m = s.match(new RegExp("^" + word + "(?:put)?\\s*(\\d+)$", "i")); return m ? m[1] : null; };

  // Follow a cable forward until it reaches a named destination.
  function traceForward(cell, depth) {
    const dev = deviceOf(cell), name = nameOf(dev);
    if (depth < 10) {
      let next = null;
      const n = numbered(text(cell), "in");
      if (n) next = membersOf(dev).find(k => numbered(text(k), "out") === n && outgoing[id(k)]);
      else if (!name) {
        const outs = membersOf(dev).filter(k => k !== cell && outgoing[id(k)]);
        if (outs.length === 1) next = outs[0];
      }
      if (next) {
        const t = cells[outgoing[id(next)][0].getAttribute("target")];
        if (t) return traceForward(t, depth + 1);
      }
    }
    return {name: name || text(cell), dev: id(dev)};
  }
  // Follow a cable backward until it reaches a named source.
  function traceBackward(cell, depth) {
    const dev = deviceOf(cell), name = nameOf(dev);
    if (depth < 10) {
      let prev = null;
      const n = numbered(text(cell), "out");
      if (n) prev = membersOf(dev).find(k => numbered(text(k), "in") === n && incoming[id(k)]);
      else if (!name) {
        const ins = membersOf(dev).filter(k => k !== cell && incoming[id(k)]);
        if (ins.length === 1) prev = ins[0];
      }
      if (prev) {
        const s = cells[incoming[id(prev)][0].getAttribute("source")];
        if (s) return traceBackward(s, depth + 1);
      }
    }
    // Name the input after the device AND the port it comes from, e.g. "P80 SDI1".
    const port = text(cell);
    const full = name && port && port !== name ? `${name} ${port}` : (name || port);
    return {name: full, dev: id(dev)};
  }

  // Find the router. Every device with cables both in and out is a candidate.
  // A name like "Videohub", "Router", "12x12" or "16x16" wins; otherwise the
  // device with the most connected ports. The app lets you pick a different one.
  const devices = Object.keys(members).map(k => cells[k]);
  const candidates = [];
  devices.forEach(dev => {
    const kids = membersOf(dev);
    const ins = kids.filter(k => incoming[id(k)]).length, outs = kids.filter(k => outgoing[id(k)]).length;
    if (!ins || !outs) return;
    let score = ins + outs;
    if (/kumo|videohub|router|matrix|\bhub\b|\b\d+\s*x\s*\d+\b/i.test(nameOf(dev))) score += 1000;
    candidates.push({id: id(dev), name: nameOf(dev) || "(unnamed device)", score});
  });
  candidates.sort((a, b) => b.score - a.score);
  let router = null;
  if (routerId && cells[routerId] && candidates.some(c => c.id === routerId)) router = cells[routerId];
  else if (candidates.length) router = cells[candidates[0].id];
  if (!router) throw new Error("Couldn't find a router in the map (a device with cables both in and out).");

  // Split the router's ports into inputs (left side) and outputs (right side).
  const rPos = absPos(router), centerX = rPos.x + rPos.w / 2;
  const skip = new Set([id(router), nameCell(router) && id(nameCell(router))]);
  const ports = membersOf(router).filter(k => !skip.has(id(k)) && text(k) && !/^text;/.test(style(k)));
  const byY = (a, b) => absPos(a).y - absPos(b).y;
  const leftSide = ports.filter(p => { const g = absPos(p); return g.x + g.w / 2 < centerX; }).sort(byY);
  const rightSide = ports.filter(p => { const g = absPos(p); return g.x + g.w / 2 >= centerX; }).sort(byY);

  // Port numbers: use the numbers in the names if they're clean (In1..In10),
  // otherwise number the connected ports in order, top to bottom.
  function numberPorts(side, isConnected, sideName) {
    const nums = side.map(p => { const m = text(p).match(/(\d+)\s*$/); return m ? Number(m[1]) : null; });
    const clean = nums.every(n => n && n >= 1) && new Set(nums).size === nums.length;
    if (clean) return {map: side.map((p, i) => [p, nums[i] - 1]), packed: false};
    const used = side.filter(isConnected);
    return {map: used.map((p, i) => [p, i]), packed: true};
  }
  const inPorts = numberPorts(leftSide, p => !!incoming[id(p)], "input");
  const outPorts = numberPorts(rightSide, p => !!outgoing[id(p)], "output");

  notes.push(`Router in map: "${nameOf(router) || "unnamed"}" (${leftSide.length} inputs / ${rightSide.length} outputs drawn).`);
  if (inPorts.packed || outPorts.packed)
    notes.push("Its port names repeat, so connected ports were numbered in order, top to bottom.");

  const s = {
    inputs: Array.from({length: maxIn}, (_, i) => `Input ${i + 1}`),
    outputs: Array.from({length: maxOut}, (_, i) => `Output ${i + 1}`),
    routes: Array.from({length: maxOut}, () => null),
  };

  // Input names
  const inFound = [];   // [index, name, device, portLabel]
  inPorts.map.forEach(([p, idx]) => {
    const e = (incoming[id(p)] || [])[0];
    if (!e) return;
    if (idx >= maxIn) { notes.push(`⚠ Router port ${text(p)} would be input ${idx + 1}; this router only has ${maxIn}. Skipped.`); return; }
    const src = cells[e.getAttribute("source")];
    if (!src) { notes.push(`⚠ Input ${idx + 1} (${text(p)}): cable isn't attached to anything at the far end.`); return; }
    const r = traceBackward(src, 0);
    inFound.push([idx, r.name, r.dev]);
  });
  // Output names
  const outFound = [];
  outPorts.map.forEach(([p, idx]) => {
    const e = (outgoing[id(p)] || [])[0];
    if (!e) return;
    if (idx >= maxOut) { notes.push(`⚠ Router port ${text(p)} would be output ${idx + 1}; this router only has ${maxOut}. Skipped.`); return; }
    const dst = cells[e.getAttribute("target")];
    if (!dst) { notes.push(`⚠ Output ${idx + 1} (${text(p)}): cable isn't attached to anything at the far end.`); return; }
    const r = traceForward(dst, 0);
    outFound.push([idx, r.name, r.dev, labelsOf(e)]);
  });

  // Same name more than once: one device feeding two inputs gets A/B, different devices get 1/2/3.
  function dedupe(found) {
    const groups = {};
    found.forEach(f => (groups[f[1]] = groups[f[1]] || []).push(f));
    Object.values(groups).forEach(g => {
      if (g.length < 2) return;
      const oneDevice = g.every(f => f[2] === g[0][2]);
      g.sort((a, b) => a[0] - b[0]).forEach((f, i) => {
        f[1] = oneDevice ? `${f[1]} ${String.fromCharCode(65 + i)}` : `${f[1]} ${i + 1}`;
      });
    });
  }
  dedupe(inFound); dedupe(outFound);
  inFound.forEach(([i, n]) => { if (n) s.inputs[i] = n.slice(0, 40); });
  outFound.forEach(([o, n]) => { if (n) s.outputs[o] = n.slice(0, 40); });

  // Routes from labels on the router's output cables. Any label containing
  // "In 3" / "Input 3" (e.g. "In 1" or "100' In 1"), or exactly an input's
  // name, sets the route. Lengths like 100' and notes like "Fiber" are ignored.
  let routeCount = 0;
  outFound.forEach(([o, , , labels]) => {
    for (const label of labels) {
      const num = label.match(/\bin(?:put)?\s*(\d+)\b/i);
      const src = num ? Number(num[1]) - 1 : s.inputs.findIndex(n => n.toLowerCase() === label.toLowerCase());
      if (src >= 0 && src < maxIn) { s.routes[o] = src; routeCount++; return; }
      if (num) { notes.push(`⚠ Output ${o + 1} cable says "${label}", but this router has no input ${num[1]}.`); return; }
    }
  });

  notes.push(`✓ Named ${inFound.length} inputs and ${outFound.length} outputs.`);
  notes.push(routeCount
    ? `✓ Set ${routeCount} route(s) from cable labels.`
    : "No routes in the map. Pick them in the 'Fed by source' column, or label a router output cable \"In 3\" (or an input's name).");
  return {show: s, notes, candidates, routerId: id(router)};
}

// ----- Fit an imported name onto a KUMO button: two lines, about 8 characters each -----
function splitName(name) {
  name = name.replace(/\s+/g, " ").trim();
  if (name.length < 8) return [name, ""];
  const words = name.split(" ");
  if (words.length === 1) return [name.slice(0, 20), name.slice(20, 40)];
  let best = null;
  for (let i = 1; i < words.length; i++) {
    const a = words.slice(0, i).join(" "), b = words.slice(i).join(" ");
    const longest = Math.max(a.length, b.length);
    if (!best || longest < best.longest) best = {a, b, longest};
  }
  return [best.a.slice(0, 20), best.b.slice(0, 20)];
}
