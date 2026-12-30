/* The online portfolio: a password opens your own view, a link opens the
   guest view. Both are decrypted here, in the browser (see lockbox.py).
   Every value is written as text, never as HTML. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const app = $("onApp");
  if (!app) return;
  if (window.top !== window.self) return;      // never inside another site's frame
  const say = (text) => { $("onMsg").textContent = text; $("onMsg").hidden = !text; };

  // ── unlocking ──────────────────────────────────────────────────────────
  const bytes = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const load = async () => {
    const r = await fetch(app.dataset.src, { cache: "no-store" });
    if (r.status === 404) return {};
    if (!r.ok) throw new Error("load");
    return r.json();
  };
  const unseal = async (blob, key) => {
    const plain = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: bytes(blob.nonce) }, key, bytes(blob.ciphertext));
    return JSON.parse(new TextDecoder().decode(plain));
  };
  const ownerKey = async (password, blob) => crypto.subtle.deriveKey(
    { name: "PBKDF2", hash: "SHA-256", salt: bytes(blob.salt), iterations: blob.iterations },
    await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveKey"]),
    { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
  // Staying signed in keeps the key, not the password, in this browser. The
  // browser can use that key but never hands out its bytes.
  const kept = (mode, act) => new Promise((done, fail) => {
    const open = indexedDB.open("bricko-portfolio", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("keys");
    open.onerror = () => fail(open.error);
    open.onsuccess = () => {
      const t = open.result.transaction("keys", mode), r = act(t.objectStore("keys"));
      t.oncomplete = () => { open.result.close(); done(r.result); };
      t.onabort = () => { open.result.close(); fail(t.error); };
    };
  });
  const keep = (key, salt) => kept("readwrite", (s) => s.put({ key, salt }, "owner"));
  const forget = () => kept("readwrite", (s) => s.delete("owner")).catch(() => {});
  const guestKey = (text) => crypto.subtle.importKey("raw",
    bytes(text.replace(/-/g, "+").replace(/_/g, "/")), "AES-GCM", false, ["decrypt"]);

  // ── drawing ────────────────────────────────────────────────────────────
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  };
  const picture = (i) => {
    const img = el("img", "cutout");
    const id = encodeURIComponent(i.id);
    img.src = i.id.startsWith("fig-") ? `https://cdn.rebrickable.com/media/sets/${id}.jpg`
      : i.type === "M" ? `https://img.bricklink.com/ItemImage/MN/0/${id}.png`
      : `https://img.bricklink.com/ItemImage/SN/0/${id.includes("-") ? id : `${id}-1`}.png`;
    img.alt = "";
    img.loading = "lazy";
    img.referrerPolicy = "no-referrer";
    img.addEventListener("error", () => { img.style.visibility = "hidden"; });
    return img;
  };
  let data = null, kind = "";
  const cash = (v) => new Intl.NumberFormat("en-IL", {
    style: "currency", currency: data.currency, currencyDisplay: "narrowSymbol",
    maximumFractionDigits: v >= 100 ? 0 : 2 }).format(v);
  // Only the owner's version says what was paid; a guest's has no such field.
  const gained = (cost, worth) => {
    const up = worth >= cost, sum = cash(Math.abs(worth - cost));
    const pct = Math.abs(worth - cost) / cost * 100;      // no percent of a gift
    return el("span", `delta ${up ? "up" : "down"}`,
      `${up ? "+" : "−"}${sum}${cost ? ` (${up ? "+" : "−"}${pct.toFixed(pct < 10 ? 1 : 0)}%)` : ""}`);
  };
  const tile = (label, items) => {
    const t = el("div", "tile");
    const total = items.reduce((n, i) => n + (i.value || 0) * i.qty, 0);
    const count = items.reduce((n, i) => n + i.qty, 0);
    const open = items.filter((i) => !i.value).length;
    t.append(el("div", "label", label), el("div", "value", total ? cash(total) : "—"),
      el("div", "delta", `${count} item${count === 1 ? "" : "s"}${open ? `, ${open} not priced` : ""}`));
    // Items without a purchase price would count as pure profit, so leave them out.
    const both = items.filter((i) => typeof i.paid === "number" && i.value);
    if (both.length) {
      const sum = (key) => both.reduce((n, i) => n + i[key] * i.qty, 0);
      const line = el("div", "delta", `Paid ${cash(sum("paid"))}, now ${cash(sum("value"))}: `);
      line.append(gained(sum("paid"), sum("value")),
        ` for the ${both.length} of ${items.length} with a purchase price`);
      t.append(line);
    }
    return t;
  };
  const card = (i) => {
    const t = el("div", "figtile");
    const box = el("div", "figtile-img");
    box.append(picture(i));
    const name = el("div", "figtile-name");
    if (i.qty > 1) name.append(el("b", "figtile-qty", `${i.qty} of `));
    name.append(i.name || i.id);
    const facts = i.sets ? [`${i.id}, in ${i.sets}`]
      : [i.id, i.condition === "used" ? "Used" : "New"];
    t.append(box, el("div", "figtile-value", i.value ? cash(i.value) : "not priced"), name,
      el("div", "figtile-share", facts.join(" · ")));
    if ("paid" in i) {
      const line = el("div", "figtile-share", typeof i.paid === "number" ? `Paid ${cash(i.paid)}` : "No purchase price");
      if (typeof i.paid === "number" && i.value) line.append(": ", gained(i.paid, i.value));
      t.append(line);
    }
    if (i.notes) t.append(el("div", "ownnote", i.notes));
    if (!i.sets && file.own && file.own[i.id]) t.append(editButton("own", i));
    return t;
  };
  const isFig = (i) => i.type === "M";
  const inSets = () => data.in_sets || [];      // absent from older files
  const grid = () => {
    const words = $("onFilter").value.toLowerCase().split(/\s+/).filter(Boolean);
    const match = (i) => (!kind || (kind === "M") === isFig(i))
      && words.every((w) => `${i.id} ${i.name} ${i.theme || ""} ${i.sets || ""} ${i.notes || ""}`.toLowerCase().includes(w));
    const hits = data.items.filter(match), inside = inSets().filter(match);
    $("onGrid").replaceChildren(...hits.map(card));
    $("onSetGrid").replaceChildren(...inside.map(card));
    $("onInSets").hidden = !inside.length;
    $("onNone").hidden = hits.length + inside.length > 0;
  };
  const sums = () => {
    const d = data;
    $("onSums").replaceChildren(tile("Everything", d.items),
      tile("Sets", d.items.filter((i) => !isFig(i))),
      tile("Loose minifigures", d.items.filter(isFig)));
    if (inSets().length) {
      const t = tile("Minifigures inside the sets", inSets());
      t.lastChild.textContent += ", already counted in the sets";
      $("onSums").append(t);
    }
  };
  const show = (d, sub) => {
    data = d;
    $("onSub").textContent = `${sub} Values from ${d.as_of}.`.trim();
    sums();
    $("onView").hidden = false;
    grid();
  };

  // ── changing things ────────────────────────────────────────────────────
  // The collection and the wishlist are kept in one encrypted file in a
  // private repository, which the computer reads as well (phonesync.py).
  // Without that setup both are only shown, as last published.
  let file = {}, wants = {}, published = {}, known = {}, shown = "own";
  let late = false, editing = null, catalog = null, saving = Promise.resolve();
  const said = (text) => {
    $("onSaid").textContent = late ? `${text} Visitors do not see it yet: open the portfolio page on your computer, or save again.` : text;
    late = false;
  };
  const b64 = (raw) => {
    let s = "";
    for (let i = 0; i < raw.length; i += 8192) s += String.fromCharCode(...raw.subarray(i, i + 8192));
    return btoa(s);
  };
  const listKey = (list) => crypto.subtle.importKey("raw", bytes(list.key), "AES-GCM", false, ["encrypt", "decrypt"]);
  const github = async (list, options = {}, name = "list.json") => {
    const r = await fetch(`https://api.github.com/repos/${list.repo}/contents/${name}`, {
      cache: "no-store", ...options,
      headers: { Authorization: `Bearer ${list.token}`, Accept: "application/vnd.github+json" } });
    if (r.status === 401) throw new Error("The key for saving has expired. Make a new one on the portfolio page on your computer.");
    return r;
  };
  const readList = async (list) => {
    const r = await github(list);
    if (r.status === 404) return { doc: {} };
    if (!r.ok) throw new Error(`GitHub refused the list (${r.status}).`);
    const found = await r.json();
    const blob = JSON.parse(atob(found.content.replace(/\s/g, "")));
    return { doc: await unseal(blob, await listKey(list)), sha: found.sha };
  };
  const writeList = async (list, doc, sha) => {
    const text = new TextEncoder().encode(JSON.stringify(doc));
    const plain = new Uint8Array(Math.ceil(text.length / 16384) * 16384).fill(32);   // hides the length
    plain.set(text);
    const nonce = crypto.getRandomValues(new Uint8Array(12));
    const sealed = await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce }, await listKey(list), plain);
    const body = { message: "Update the list", content: btoa(JSON.stringify(
      { nonce: b64(nonce), ciphertext: b64(new Uint8Array(sealed)) })) };
    if (sha) body.sha = sha;
    const r = await github(list, { method: "PUT", body: JSON.stringify(body) });
    if (r.status === 409 || r.status === 422) return false;      // saved elsewhere meanwhile
    if (!r.ok) throw new Error(`GitHub refused the change (${r.status}).`);
    return true;
  };
  // What everyone sees, without what was paid, dates or notes.
  const openView = () => {
    const have = new Set(data.items.map((i) => i.id));
    return { currency: data.currency, as_of: data.as_of, at: new Date().toISOString(),
      items: data.items.map(({ id, type, name, theme, year, qty, condition, value }) =>
        ({ id, type, name, theme, year, qty, condition, value })),
      in_sets: inSets().filter((f) => String(f.sets).split(/[^A-Za-z0-9-]+/).some((s) => have.has(s))) };
  };
  const showOpen = async (list) => {
    for (let i = 0; i < 4; i++) {
      const r = await github(list, {}, "open.json");
      if (!r.ok && r.status !== 404) break;
      const body = { message: "Update the open collection",
        content: b64(new TextEncoder().encode(JSON.stringify(openView()))) };
      if (r.ok) body.sha = (await r.json()).sha;
      const put = await github(list, { method: "PUT", body: JSON.stringify(body) }, "open.json");
      if (put.ok) return;
      if (put.status !== 409 && put.status !== 422) break;
    }
    throw new Error("open");
  };
  const words = (e) => (e instanceof TypeError ? "Check the connection and try again." : e.message);
  const take = (doc) => {
    file = doc;
    if (doc.items) wants = doc.items;
    if (doc.own) data.items = Object.entries(doc.own).map(([id, o]) => owned(id, o));
    draw();
  };
  // Every change is made on the newest version, so the computer's are kept.
  // Resolves to "" once saved, or to what went wrong.
  const change = (edit) => {
    const list = data.list;
    const job = saving.then(async () => {
      try {
        for (let i = 0; i < 4; i++) {
          if (!data || data.list !== list) return "Locked before it was saved.";
          const now = await readList(list);
          if (!now.doc.own || !now.doc.items) {
            return "Not saved: open the portfolio page on your computer once, so it can send what you have.";
          }
          edit(now.doc);
          if (await writeList(list, now.doc, now.sha)) {
            if (!data || data.list !== list) return "";
            take(now.doc);
            // The change itself is safe by now, so a failure here is only said.
            if (list.open) await showOpen(list).catch(() => { late = true; });
            return "";
          }
        }
        return "Not saved: the list is being changed elsewhere. Try again.";
      } catch (e) { return `Not saved. ${words(e)}`; }
    });
    saving = job;
    return job;
  };
  const refresh = async () => {
    const list = data && data.list;
    if (!list) return;
    try {
      const now = await readList(list);
      if (data && data.list === list) take(now.doc);
    } catch (e) { said(`Showing the last update of this page. ${words(e)}`); }
  };
  // An item from the shared file, with what the last update knew about it.
  const owned = (id, o) => {
    const was = published[id] || {}, cat = known[id] || {};
    const value = o.condition === "used" ? was.vused || cat.vused : was.vnew || cat.vnew;
    const rate = (data.rates || {})[o.ccy];
    const paid = typeof o.paid === "number" && rate ? o.paid * rate : null;
    return { id, type: o.type, name: o.name, theme: o.theme, year: o.year, qty: o.qty,
      condition: o.condition, notes: o.note, value: value || null, paid,
      gain: value && paid ? (value - paid) / paid * 100 : null };
  };
  const loadCatalog = () => {
    catalog = catalog || fetch(app.dataset.index).then((r) => {
      if (!r.ok) throw new Error("load");
      return r.json();
    }).then((d) => ({
      currency: d.currency,
      rows: d.rows.map((r) => ({ id: r[0], name: r[1], theme: r[2] >= 0 ? d.themes[r[2]] : "",
        year: r[3], type: r[5], vnew: r[7] || 0, vused: r[8] || 0, find: `${r[0]} ${r[1]}`.toLowerCase() })),
    })).catch((e) => { catalog = null; throw e; });
    return catalog;
  };
  const wantedValue = (id) => (published[id] || {}).vnew || (known[id] || {}).vnew;
  const editButton = (kind, i) => {
    const b = el("button", "btn-ghost ownedit", "Edit");
    b.type = "button";
    b.setAttribute("aria-label", `Edit ${i.name || i.id}`);
    b.addEventListener("click", () => openEditor(kind, i.id));
    return b;
  };
  const wantRow = (w) => {
    const row = el("li", "want"), text = el("div", "want-text");
    const have = data.items.find((i) => i.id === w.id);
    row.append(picture(w), text);
    text.append(el("b", "", w.name || w.id), el("div", "addopt-meta", [w.id, w.theme, w.year,
      w.qty > 1 && `want ${w.qty}`, have && `have ${have.qty}`].filter(Boolean).join(" · ")));
    if (w.note) text.append(el("div", "ownnote", w.note));
    const value = wantedValue(w.id);
    row.append(el("div", "want-price", value ? `${cash(value)} new` : "not priced"));
    if (file.items) row.append(editButton("items", w));
    return row;
  };
  const drawWants = () => {
    const list = Object.entries(wants).map(([id, w]) => ({ ...w, id }))
      .sort((a, b) => String(b.added || "").localeCompare(String(a.added || "")) || a.id.localeCompare(b.id));
    $("onWantCount").textContent = list.length ? `(${list.length})` : "";
    $("onWantNone").hidden = list.length > 0;
    $("onWantedList").replaceChildren(...list.map(wantRow));
  };
  const draw = () => {
    data.items.sort((a, b) => (b.value || 0) * b.qty - (a.value || 0) * a.qty);
    sums();
    grid();
    drawWants();
  };

  // ── the edit window ────────────────────────────────────────────────────
  const form = $("onEditForm"), field = form.elements;
  // `fresh` is an item picked in the search that is on neither list yet.
  const openEditor = (kind, id, fresh) => {
    const was = (file[kind] || {})[id], i = was || fresh;
    if (!i) return;
    editing = { kind, id, was, fresh };
    $("onEditPic").replaceChildren(picture({ ...i, id }));
    $("onEditTitle").textContent = i.name || id;
    $("onEditMeta").textContent = [id, i.theme, i.year].filter(Boolean).join(" · ");
    $("onEditSaid").textContent = "";
    form.querySelectorAll("[data-for=own]").forEach((n) => { n.hidden = kind !== "own"; });
    form.querySelector("[data-for=name]").hidden = !!known[id];
    field.name.value = i.name || id;
    field.qty.value = i.qty || 1;
    field.condition.value = i.condition || "new";
    field.paid.value = typeof i.paid === "number" ? String(Math.round(i.paid * 100) / 100) : "";
    field.ccy.value = i.ccy || data.currency;
    field.date.value = i.date || "";
    field.note.value = i.note || "";
    editing.typed = read();
    $("onGot").hidden = kind !== "items" || !was;
    $("onRemove").hidden = !was;
    $("onRemove").textContent = "Remove";
    busy(false);
    $("onEdit").showModal();
  };
  const busy = (on) => form.querySelectorAll("button").forEach((b) => { b.disabled = on; });
  const close = () => { editing = null; if ($("onEdit").open) $("onEdit").close(); };
  const read = () => {
    const paid = field.paid.value.replace(/[₪$€£\s]/g, "").replace(/,(?=\d{3}(\D|$))/g, "").replace(",", ".");
    const out = { name: field.name.value.trim(), qty: Math.min(999, Math.max(1, parseInt(field.qty.value, 10) || 1)),
      note: field.note.value.trim() || null };
    if (editing.kind !== "own") return out;
    // An empty price is unknown; 0 is a real price.
    return { ...out, condition: field.condition.value, date: field.date.value || null,
      paid: paid === "" ? null : /^\d+(\.\d+)?$/.test(paid) ? Number(paid) : NaN, ccy: field.ccy.value };
  };
  const save = async (edit, done) => {
    busy(true);
    $("onEditSaid").textContent = "Saving…";
    const wrong = await change(edit);
    busy(false);
    if (!editing) return;                         // locked meanwhile
    if (wrong) { $("onEditSaid").textContent = wrong; return; }
    close();
    said(done);
  };
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const { kind, id, typed, was, fresh } = editing, now = read();
    if (Number.isNaN(now.paid)) { $("onEditSaid").textContent = "Write the price as a number, or leave it empty."; return; }
    // Only what was changed here is written over the newest version.
    const changed = Object.fromEntries(Object.entries(now).filter(([k, v]) => !was || v !== typed[k]));
    if ("paid" in changed || "ccy" in changed) {
      changed.ccy = now.ccy;
      if (!("paid" in changed)) changed.paid = was.paid;
    }
    save((doc) => {
      const base = doc[kind][id] || was || { name: fresh.name, theme: fresh.theme, year: fresh.year,
        type: fresh.type, added: new Date().toISOString().slice(0, 10) };
      doc[kind][id] = { ...base, ...changed };
      if (kind === "own" && doc[kind][id].paid === null) doc[kind][id].ccy = null;
      if (fresh && fresh.from === "items") {      // bought: one less to look for
        const w = doc.items[id];
        if (w && w.qty > 1) w.qty -= 1; else delete doc.items[id];
      }
    }, `Saved ${now.name || id}.`);
  });
  $("onRemove").addEventListener("click", () => {
    const { kind, id, was } = editing;
    if ($("onRemove").textContent === "Remove") { $("onRemove").textContent = "Remove for good?"; return; }
    save((doc) => { delete doc[kind][id]; }, `Removed ${was.name || id}.`);
  });
  $("onGot").addEventListener("click", () => {
    const { id, was } = editing, have = (file.own || {})[id];
    close();
    // A copy already owned has a price of its own, so that one is opened.
    if (have) { openEditor("own", id); $("onEditSaid").textContent = `You already have ${have.qty}. Raise the number here, and remove it from the wanted list.`; }
    else openEditor("own", id, { ...was, qty: 1, note: null, from: "items" });
  });
  $("onCancel").addEventListener("click", close);
  // Fires late, when another item may already be open in its place.
  $("onEdit").addEventListener("close", () => { if (!$("onEdit").open) editing = null; });

  const pick = (i) => {
    $("onFind").value = "";
    $("onFound").hidden = true;
    const mine = shown === "own" ? "own" : "items";
    if (!file[mine]) { said("Still loading your lists. Try again in a moment."); refresh(); return; }
    if (mine === "own" || i.byHand || file.items[i.id]) { openEditor(mine, i.id, i); return; }
    said("Saving…");
    change((doc) => {
      doc.items[i.id] = doc.items[i.id] || { name: i.name, theme: i.theme, year: i.year, type: i.type,
        qty: 1, note: null, added: new Date().toISOString().slice(0, 10) };
    }).then((wrong) => said(wrong || `Added ${i.name}.`));
  };
  const find = async () => {
    const typed = $("onFind").value.trim(), parts = typed.toLowerCase().split(/\s+/), box = $("onFound");
    if (typed.length < 2) { box.hidden = true; return; }
    let hits = [], note = "";
    try {
      const { rows } = await loadCatalog();
      if ($("onFind").value.trim() !== typed || !data) return;
      hits = rows.filter((i) => (i.type === "S" || i.type === "M") && parts.every((p) => i.find.includes(p)))
        .sort((a, b) => (b.id.toLowerCase().startsWith(parts[0]) - a.id.toLowerCase().startsWith(parts[0]))
          || (a.type === "M") - (b.type === "M") || (b.year || 0) - (a.year || 0)).slice(0, 12);
    } catch { note = "The catalog could not be loaded. "; }
    box.replaceChildren(...hits.map((i) => {
      const o = el("button", "addopt"), mid = el("div");
      o.type = "button";
      mid.append(el("div", "addopt-name", i.name),
        el("div", "addopt-meta", [i.id, i.theme, i.year].filter(Boolean).join(" · ")));
      o.append(picture(i), mid, el("div", "addopt-val", (file[shown === "own" ? "own" : "items"] || {})[i.id] ? "on the list" : "Add"));
      o.addEventListener("click", () => pick(i));
      return o;
    }));
    // A set announced after the catalog was made can still be listed.
    const id = typed.replace(/^(\d+)-\d+$/, "$1");
    const fig = /^[a-z]{2,8}\d{2,5}[a-z]?$/i.test(id);
    if ((fig || /^\d{4,7}$/.test(id)) && !hits.some((i) => i.id === id)) {
      const o = el("button", "addopt byhand", `Add ${id}, which is not in the catalog`);
      o.type = "button";
      o.addEventListener("click", () => pick({ id, name: fig ? id : `Set ${id}`, type: fig ? "M" : "S", byHand: true }));
      box.append(o);
    } else if (!hits.length) {
      box.append(el("div", "addempty", `${note || "Nothing matches. "}A set that is not out yet can be added by its number.`));
    }
    box.hidden = false;
  };
  let typing = 0;
  $("onFind").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(find, 160); });
  document.addEventListener("click", (e) => { if (!$("onAdd").contains(e.target)) $("onFound").hidden = true; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("onFound").hidden = true; });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !editing) refresh(); });
  const view = (name) => {
    shown = name;
    said(data.list ? "" : "Only for viewing. To edit from here, turn on Edit from my phone on the portfolio page on your computer.");
    $("onFound").hidden = true;
    $("onFind").value = "";
    $("onFind").placeholder = name === "own" ? "Add to my collection: name or number" : "Add a set I want: name or number";
    $("onOwn").hidden = name !== "own";
    $("onWanted").hidden = name !== "want";
    $("onViews").querySelectorAll("[data-view]").forEach((b) => {
      b.classList.toggle("on", b.dataset.view === name);
      b.setAttribute("aria-pressed", String(b.dataset.view === name));
    });
  };
  $("onViews").addEventListener("click", (e) => {
    const b = e.target.closest("[data-view]");
    if (b) view(b.dataset.view);
  });
  const showOwner = (d) => {
    show(d, "Only someone with the password sees this.");
    $("onLogin").hidden = $("onSignRow").hidden = true;
    $("onTitle").textContent = "My collection";
    $("onOwn").hidden = false;
    $("onViews").hidden = $("onLock").hidden = false;
    $("onAdd").hidden = !d.list;
    published = Object.fromEntries([...(d.wanted || []).map((w) => [w.id, { vnew: w.value }]),
      ...d.items.map((i) => [i.id, i])]);
    file = {};
    wants = Object.fromEntries((d.wanted || []).map((w) => [w.id, w]));
    drawWants();
    view("own");
    if (!d.list) return;
    refresh();
    loadCatalog().then((c) => {
      if (data !== d) return;
      const priced = c.currency === d.currency;
      known = Object.fromEntries(c.rows.map((i) => [i.id, priced ? i : {}]));
      if (file.own) take(file); else drawWants();
    }).catch(() => {});
  };

  // ── who is looking ─────────────────────────────────────────────────────
  const UNREACHABLE = "The page could not load its data. Check the connection and try again.";
  const lock = () => {
    close();
    data = null;
    file = {};
    wants = {};
    published = {};
    ["onView", "onLock", "onViews", "onFound", "onAdd", "onWanted"].forEach((id) => { $(id).hidden = true; });
    $("onOwn").hidden = false;
    $("onSaid").textContent = "";
    ["onGrid", "onSetGrid", "onSums", "onWantedList"].forEach((id) => $(id).replaceChildren());
    $("onFilter").value = $("onFind").value = "";
    $("onLogin").hidden = $("onSignRow").hidden = true;
  };
  // Without the password: what is open to everyone, or else the lock.
  const outside = async () => {
    lock();
    $("onSub").textContent = "Loading…";
    let open = null;
    try {
      const file = await load();
      open = file.open;
      // Edits made since the site was last published.
      if (open && file.live) {
        const newer = await fetch(file.live).then((r) => (r.ok ? r.json() : null)).catch(() => null);
        if (newer && Array.isArray(newer.items) && String(newer.at) > String(open.at)) open = newer;
      }
    } catch { say(UNREACHABLE); }
    if (data) return;                             // signed in meanwhile
    $("onLoginTitle").textContent = open ? "Sign in" : "Open the portfolio";
    if (open) {
      $("onTitle").textContent = "Example portfolio";
      show(open, "A real LEGO collection and what it is worth today.");
      $("onSignRow").hidden = false;
    } else {
      $("onTitle").textContent = "My collection";
      $("onSub").textContent = "Locked. Enter the password to see it.";
      $("onLogin").hidden = false;
    }
  };
  $("onSign").addEventListener("click", () => {
    $("onSignRow").hidden = true;
    $("onLogin").hidden = false;
    $("onForm").elements.password.focus();
  });
  $("onLock").addEventListener("click", () => { forget(); outside(); });
  $("onForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const field = e.target.elements.password, button = e.target.querySelector("button");
    button.disabled = true;
    say("");
    try {
      const { owner } = await load();
      if (!owner) say("Nothing is online yet. Publish it from the portfolio page on your computer.");
      else {
        const key = await ownerKey(field.value, owner);
        const opened = await unseal(owner, key).catch(() => null);
        if (opened) {
          field.value = "";
          if (e.target.elements.stay.checked) {
            await keep(key, owner.salt).catch(() => say("This browser could not keep you signed in."));
          }
          showOwner(opened);
        } else say("Wrong password.");
      }
    } catch { say(UNREACHABLE); }
    button.disabled = false;
  });
  const guest = async (text) => {
    $("onTitle").textContent = "A LEGO collection";
    $("onSub").textContent = "Loading…";
    try {
      const blob = (await load()).guest;
      const opened = blob && await unseal(blob, await guestKey(text)).catch(() => null);
      if (opened) show(opened, "Shared by its owner.");
      else $("onSub").textContent = "This link is not active. Ask the owner for a new one.";
    } catch { $("onSub").textContent = UNREACHABLE; }
  };
  const back = async () => {
    const mine = await kept("readonly", (s) => s.get("owner")).catch(() => null);
    if (!mine) { outside(); return; }
    $("onSub").textContent = "Loading…";
    try {
      const { owner } = await load();
      const opened = owner && owner.salt === mine.salt && await unseal(owner, mine.key).catch(() => null);
      if (opened) { showOwner(opened); return; }
      forget();                                   // the password was changed
      outside();
    } catch { outside(); }
  };
  window.addEventListener("hashchange", () => location.reload());

  const link = (location.hash.match(/^#k=([A-Za-z0-9_-]{43})$/) || [])[1];
  if (!window.crypto || !crypto.subtle) say("This page has to be opened over https.");
  else if (link) guest(link);
  else back();
})();
