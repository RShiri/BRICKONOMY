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
    const wanted = d.wanted || [];
    $("onWanted").hidden = !wanted.length;
    $("onWantedList").replaceChildren(...wanted.map((w) => el("li", "", `${w.id} ${w.name}`)));
    $("onView").hidden = false;
    grid();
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
    ["onView", "onLock"].forEach((id) => { $(id).hidden = true; });
    ["onGrid", "onSetGrid", "onSums", "onWantedList"].forEach((id) => $(id).replaceChildren());
    $("onFilter").value = "";
    $("onSub").textContent = "Locked. Enter the password to see it.";
    $("onLogin").hidden = false;
  };
  $("onLock").addEventListener("click", lock);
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
          $("onLogin").hidden = true;
          $("onLock").hidden = false;
          show(opened, "Only someone with the password sees this.");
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
  window.addEventListener("hashchange", () => location.reload());

  const link = (location.hash.match(/^#k=([A-Za-z0-9_-]{43})$/) || [])[1];
  if (!window.crypto || !crypto.subtle) say("This page has to be opened over https.");
  else if (link) guest(link);
  else lock();
})();
