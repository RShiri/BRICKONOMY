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
  const show = (d, sub) => {
    data = d;
    $("onSub").textContent = `${sub} Values from ${d.as_of}.`;
    $("onSums").replaceChildren(tile("Everything", d.items),
      tile("Sets", d.items.filter((i) => !isFig(i))),
      tile("Loose minifigures", d.items.filter(isFig)));
    if (inSets().length) {
      const t = tile("Minifigures inside the sets", inSets());
      t.lastChild.textContent += ", already counted in the sets";
      $("onSums").append(t);
    }
    $("onView").hidden = false;
    grid();
  };

  // ── the sets still wanted ──────────────────────────────────────────────
  // Kept in one encrypted file in a private repository, which the computer
  // reads as well (wishlist.py). Without that setup the list is only shown.
  let wants = {}, editing = null, catalog = null, saving = Promise.resolve();
  const said = (text) => { $("onSaid").textContent = text; };
  const b64 = (raw) => {
    let s = "";
    for (let i = 0; i < raw.length; i += 8192) s += String.fromCharCode(...raw.subarray(i, i + 8192));
    return btoa(s);
  };
  const listKey = (list) => crypto.subtle.importKey("raw", bytes(list.key), "AES-GCM", false, ["encrypt", "decrypt"]);
  const github = async (list, options = {}) => {
    const r = await fetch(`https://api.github.com/repos/${list.repo}/contents/list.json`, {
      cache: "no-store", ...options,
      headers: { Authorization: `Bearer ${list.token}`, Accept: "application/vnd.github+json" } });
    if (r.status === 401) throw new Error("The key for saving has expired. Make a new one on the portfolio page on your computer.");
    return r;
  };
  const readList = async (list) => {
    const r = await github(list);
    if (r.status === 404) return { items: {} };
    if (!r.ok) throw new Error(`GitHub refused the list (${r.status}).`);
    const file = await r.json();
    const blob = JSON.parse(atob(file.content.replace(/\s/g, "")));
    return { items: (await unseal(blob, await listKey(list))).items, sha: file.sha };
  };
  const writeList = async (list, items, sha) => {
    const text = new TextEncoder().encode(JSON.stringify({ items }));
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
  const words = (e) => (e instanceof TypeError ? "Check the connection and try again." : e.message);
  // Every change is made on the newest version, so the computer's are kept.
  const change = (edit) => {
    const list = data.list;
    const job = saving.then(async () => {
      if (!data || data.list !== list) return false;
      said("Saving…");
      try {
        for (let i = 0; i < 4; i++) {
          const now = await readList(list);
          edit(now.items);
          if (await writeList(list, now.items, now.sha)) {
            if (!data || data.list !== list) return true;
            wants = now.items;
            said("Saved.");
            drawWants();
            return true;
          }
        }
        said("Not saved: the list is being changed elsewhere. Try again.");
      } catch (e) { said(`Not saved. ${words(e)}`); }
      return false;
    });
    saving = job;
    return job;
  };
  const refreshWants = async () => {
    const list = data && data.list;
    if (!list || editing) return;
    try {
      const now = await readList(list);
      if (!data || data.list !== list || editing) return;
      wants = now.items;
      drawWants();
    } catch (e) { said(`Showing the list from the last update of this page. ${words(e)}`); }
  };
  const loadCatalog = () => {
    catalog = catalog || fetch(app.dataset.index).then((r) => {
      if (!r.ok) throw new Error("load");
      return r.json();
    }).then((d) => ({
      currency: d.currency,
      rows: d.rows.map((r) => ({ id: r[0], name: r[1], theme: r[2] >= 0 ? d.themes[r[2]] : "",
        year: r[3], type: r[5], value: r[7] || 0, find: `${r[0]} ${r[1]}`.toLowerCase() })),
    })).catch((e) => { catalog = null; throw e; });
    return catalog;
  };
  let prices = {};
  const drawWants = () => {
    const published = Object.fromEntries((data.wanted || []).map((w) => [w.id, w.value]));
    const list = Object.entries(wants).map(([id, w]) => ({ ...w, id, value: published[id] || prices[id] }))
      .sort((a, b) => String(b.added || "").localeCompare(String(a.added || "")) || a.id.localeCompare(b.id));
    $("onWantCount").textContent = list.length ? `(${list.length})` : "";
    $("onWantNone").hidden = list.length > 0;
    $("onWantedList").replaceChildren(...list.map(wantRow));
  };
  const wantRow = (w) => {
    const row = el("li", "want"), text = el("div", "want-text");
    const have = data.items.find((i) => i.id === w.id);
    row.append(picture(w), text);
    text.append(el("b", "", w.name || w.id), el("div", "addopt-meta", [w.id, w.theme, w.year,
      w.qty > 1 && `want ${w.qty}`, have && `have ${have.qty}`].filter(Boolean).join(" · ")));
    if (w.note) text.append(el("div", "ownnote", w.note));
    row.append(el("div", "want-price", w.value ? `${cash(w.value)} new` : "not priced"));
    if (!data.list) return row;
    if (editing !== w.id) {
      const b = el("button", "btn-ghost", "Edit");
      b.type = "button";
      b.setAttribute("aria-label", `Edit ${w.name || w.id}`);
      b.addEventListener("click", () => { editing = w.id; drawWants(); });
      row.append(b);
      return row;
    }
    const form = el("form", "want-edit");
    const field = (label, name, value, more = {}) => {
      const box = el("label", "", label), input = el("input", "inp");
      Object.assign(input, { name, value, ...more });
      box.append(input);
      form.append(box);
    };
    field("Name", "name", w.name || "", { maxLength: 120 });
    field("How many", "qty", w.qty || 1, { type: "number", min: 1, max: 99, inputMode: "numeric" });
    field("Note", "note", w.note || "", { maxLength: 200 });
    const acts = el("div", "wishacts");
    const act = (label, cls, type, run) => {
      const b = el("button", cls, label);
      b.type = type;
      if (run) b.addEventListener("click", run);
      acts.append(b);
    };
    const finish = async (edit) => {
      acts.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      editing = null;
      if (await change(edit)) return;
      editing = w.id;                       // what was typed is still in the form
      acts.querySelectorAll("button").forEach((b) => { b.disabled = false; });
    };
    act("Save", "btn-primary", "submit");
    act("Cancel", "btn-ghost", "button", () => { editing = null; drawWants(); });
    act("Remove", "btn-ghost btn-danger", "button", () => finish((items) => { delete items[w.id]; }));
    form.append(acts);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const f = form.elements, name = f.name.value.trim(), note = f.note.value.trim();
      const qty = Math.min(99, Math.max(1, parseInt(f.qty.value, 10) || 1));
      finish((items) => { items[w.id] = { ...(items[w.id] || w), name: name || w.id, qty, note }; delete items[w.id].value; delete items[w.id].id; });
    });
    row.append(form);
    return row;
  };
  const addWant = (i) => {
    $("onFind").value = "";
    $("onFound").hidden = true;
    if (wants[i.id]) { said(`${i.name} is already on the list.`); return; }
    if (i.value) prices[i.id] = i.value;
    change((items) => {
      items[i.id] = items[i.id] || { name: i.name, theme: i.theme, year: i.year, type: i.type,
        qty: 1, added: new Date().toISOString().slice(0, 10) };
    }).then((ok) => { if (ok && i.byHand && data) { editing = i.id; drawWants(); } });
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
      o.append(picture(i), mid, el("div", "addopt-val", wants[i.id] ? "on the list" : "Add"));
      o.addEventListener("click", () => addWant(i));
      return o;
    }));
    // A set announced after the catalog was made can still be listed.
    const id = typed.replace(/^(\d+)-\d+$/, "$1");
    if (/^\d{4,7}$/.test(id) && !hits.some((i) => i.id === id)) {
      const o = el("button", "addopt byhand", `Add ${id}, which is not in the catalog`);
      o.type = "button";
      o.addEventListener("click", () => addWant({ id, name: `Set ${id}`, type: "S", byHand: true }));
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
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshWants(); });
  const view = (name) => {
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
    $("onLogin").hidden = true;
    $("onViews").hidden = $("onLock").hidden = false;
    $("onAdd").hidden = !d.list;
    wants = Object.fromEntries((d.wanted || []).map((w) => [w.id, w]));
    said(d.list ? "" : "To add sets from here, turn on Wishlist from my phone on the portfolio page on your computer.");
    drawWants();
    view("own");
    refreshWants();
    if (d.list) loadCatalog().then((c) => {
      if (!data || c.currency !== data.currency) return;
      prices = Object.fromEntries(c.rows.filter((i) => i.value).map((i) => [i.id, i.value]));
      if (!editing) drawWants();
    }).catch(() => {});
  };
  $("onFilter").addEventListener("input", grid);
  $("onKind").addEventListener("click", (e) => {
    const b = e.target.closest("[data-kind]");
    if (!b) return;
    kind = b.dataset.kind;
    $("onKind").querySelectorAll("[data-kind]").forEach((o) => {
      o.classList.toggle("on", o === b);
      o.setAttribute("aria-pressed", String(o === b));
    });
    grid();
  });

  // ── who is looking ─────────────────────────────────────────────────────
  const UNREACHABLE = "The page could not load its data. Check the connection and try again.";
  const lock = () => {
    data = null;
    wants = {};
    editing = null;
    ["onView", "onLock", "onViews", "onFound"].forEach((id) => { $(id).hidden = true; });
    ["onGrid", "onSetGrid", "onSums", "onWantedList"].forEach((id) => $(id).replaceChildren());
    $("onFilter").value = $("onFind").value = "";
    $("onSub").textContent = "Locked. Enter the password to see it.";
    $("onLogin").hidden = false;
  };
  $("onLock").addEventListener("click", () => { forget(); lock(); });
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
    if (!mine) { lock(); return; }
    $("onSub").textContent = "Loading…";
    try {
      const { owner } = await load();
      const opened = owner && owner.salt === mine.salt && await unseal(owner, mine.key).catch(() => null);
      if (opened) { showOwner(opened); return; }
      forget();                                   // the password was changed
      lock();
    } catch { lock(); say(UNREACHABLE); }
  };
  window.addEventListener("hashchange", () => location.reload());

  const link = (location.hash.match(/^#k=([A-Za-z0-9_-]{43})$/) || [])[1];
  if (!window.crypto || !crypto.subtle) say("This page has to be opened over https.");
  else if (link) guest(link);
  else back();
})();
