/* The online portfolio: sign in to see your own, or open a shared link.
   Every value is written as text, never as HTML. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const app = $("onApp");
  if (!app) return;
  if (window.top !== window.self) return;      // never inside another site's frame
  const { url, key } = app.dataset;
  const STORE = "bricko-portfolio";
  const store = {
    get() {
      try {
        return JSON.parse(sessionStorage.getItem(STORE) || localStorage.getItem(STORE));
      } catch { return null; }
    },
    set(s, stay) {
      this.clear();
      (stay ? localStorage : sessionStorage).setItem(STORE, JSON.stringify({ ...s, stay }));
    },
    clear() { sessionStorage.removeItem(STORE); localStorage.removeItem(STORE); },
  };

  const say = (text) => { $("onMsg").textContent = text; $("onMsg").hidden = !text; };
  const UNREACHABLE = "The portfolio storage did not answer. Try again in a moment.";

  const auth = async (grant, body) => {
    const r = await fetch(`${url}/auth/v1/token?grant_type=${grant}`, {
      method: "POST", headers: { apikey: key, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (r.status >= 500 || r.status === 429) throw new Error(UNREACHABLE);
    if (!r.ok) return null;
    const d = await r.json();
    return { access: d.access_token, refresh: d.refresh_token };
  };
  const rest = async (path, opts = {}, retried = false) => {
    const s = store.get();
    const headers = { apikey: key, "Content-Type": "application/json", ...opts.headers };
    if (s) headers.Authorization = `Bearer ${s.access}`;
    const r = await fetch(`${url}/rest/v1/${path}`, { ...opts, headers, cache: "no-store" });
    if (r.status === 401 && s && !retried) {
      const fresh = await auth("refresh_token", { refresh_token: s.refresh });
      if (fresh) { store.set(fresh, s.stay); return rest(path, opts, true); }
      store.clear();
      const e = new Error("Your sign-in expired. Sign in again.");
      e.signedOut = true;
      throw e;
    }
    if (!r.ok) throw new Error(UNREACHABLE);
    const text = await r.text();
    return text ? JSON.parse(text) : null;
  };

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
  const tile = (label, items) => {
    const t = el("div", "tile");
    const total = items.reduce((n, i) => n + (i.value || 0) * i.qty, 0);
    const count = items.reduce((n, i) => n + i.qty, 0);
    const open = items.filter((i) => !i.value).length;
    t.append(el("div", "label", label), el("div", "value", total ? cash(total) : "—"),
      el("div", "delta", `${count} item${count === 1 ? "" : "s"}${open ? `, ${open} not priced` : ""}`));
    return t;
  };
  const card = (i) => {
    const t = el("div", "figtile");
    const box = el("div", "figtile-img");
    box.append(picture(i));
    const name = el("div", "figtile-name");
    if (i.qty > 1) name.append(el("b", "figtile-qty", `${i.qty} of `));
    name.append(i.name || i.id);
    const facts = [i.id, i.condition === "used" ? "Used" : "New"];
    if (i.paid) facts.push(`paid ${cash(i.paid)}`);
    if (typeof i.gain === "number") facts.push(`${i.gain > 0 ? "+" : ""}${Math.round(i.gain)}%`);
    t.append(box, el("div", "figtile-value", i.value ? cash(i.value) : "not priced"), name,
      el("div", "figtile-share", facts.join(" · ")));
    if (i.notes) t.append(el("div", "ownnote", i.notes));
    return t;
  };
  const isFig = (i) => i.type === "M";
  const grid = () => {
    const words = $("onFilter").value.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = data.items.filter((i) => (!kind || (kind === "M") === isFig(i))
      && words.every((w) => `${i.id} ${i.name} ${i.theme || ""} ${i.notes || ""}`.toLowerCase().includes(w)));
    $("onGrid").replaceChildren(...hits.map(card));
    $("onNone").hidden = hits.length > 0;
  };
  const show = (d, sub) => {
    data = d;
    $("onSub").textContent = `${sub} Values from ${d.as_of}.`;
    $("onSums").replaceChildren(tile("Everything", d.items),
      tile("Sets", d.items.filter((i) => !isFig(i))),
      tile("Loose minifigures", d.items.filter(isFig)));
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

  // ── sharing ────────────────────────────────────────────────────────────
  const drawShare = (token) => {
    const on = Boolean(token);
    $("onShareText").textContent = on
      ? "On. Anyone with this link sees the items and their value. They do not see what you paid, dates, notes or your wishlist."
      : "Off. Only you can see this page. A link would show the items and their value, without what you paid, dates, notes or your wishlist.";
    $("onLink").value = on ? `${location.href.split("#")[0]}#share=${token}` : "";
    $("onLink").hidden = $("onCopy").hidden = $("onStop").hidden = !on;
    $("onStart").hidden = on;
    $("onShare").hidden = false;
  };
  const guarded = (button, work) => $(button).addEventListener("click", async () => {
    $(button).disabled = true;
    say("");
    try { await work(); } catch (e) { fail(e); }
    $(button).disabled = false;
  });
  guarded("onStart", async () => {
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    const token = btoa(String.fromCharCode(...bytes))
      .replace(/\+/g, "-").replace(/\//g, "_").replace(/=/g, "");
    await rest("portfolio_shares", { method: "POST", body: JSON.stringify({ token }),
      headers: { Prefer: "return=minimal" } });
    drawShare(token);
  });
  guarded("onStop", async () => {
    // PostgREST refuses a delete with no filter; the row is the caller's own.
    await rest("portfolio_shares?token=not.is.null", { method: "DELETE" });
    drawShare("");
    say("The link no longer works.");
  });
  guarded("onCopy", async () => {
    $("onLink").select();
    try { await navigator.clipboard.writeText($("onLink").value); say("Link copied."); }
    catch { say("Press Ctrl+C to copy the selected link."); }
  });
  guarded("onOut", async () => {
    const s = store.get();
    store.clear();
    signIn();
    if (s) {
      await fetch(`${url}/auth/v1/logout?scope=local`, { method: "POST",
        headers: { apikey: key, Authorization: `Bearer ${s.access}` } }).catch(() => {});
    }
  });

  // ── who is looking ─────────────────────────────────────────────────────
  const signIn = () => {
    data = null;
    ["onView", "onShare"].forEach((id) => { $(id).hidden = true; });
    ["onGrid", "onSums", "onWantedList"].forEach((id) => $(id).replaceChildren());
    $("onLink").value = "";
    $("onSub").textContent = "Private. Sign in to see it.";
    $("onLogin").hidden = false;
  };
  function fail(e) {
    if (e.signedOut) signIn();
    say(e instanceof TypeError ? UNREACHABLE : e.message);
  }
  const mine = async () => {
    const [rows, shares] = await Promise.all([
      rest("portfolios?select=full_data"), rest("portfolio_shares?select=token")]);
    $("onLogin").hidden = true;
    if (!rows.length) {
      $("onSub").textContent = "Signed in, but nothing has been uploaded yet. Open the portfolio page on your computer and sign in there.";
      return;
    }
    show(rows[0].full_data, "Private, only you see this.");
    drawShare(shares.length ? shares[0].token : "");
  };
  const guest = async (token) => {
    $("onTitle").textContent = "A LEGO collection";
    $("onSub").textContent = "Loading…";
    // Without the sign-in, even if the visitor has one: this is the guest view.
    const r = await fetch(`${url}/rest/v1/rpc/shared_portfolio`, { method: "POST",
      cache: "no-store", headers: { apikey: key, "Content-Type": "application/json" },
      body: JSON.stringify({ share_token: token }) });
    if (!r.ok) throw new Error(UNREACHABLE);
    const d = await r.json();
    if (!d) { $("onSub").textContent = "This link is not active. Ask the owner for a new one."; return; }
    show(d, "Shared by its owner.");
  };
  $("onForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target.elements, button = e.target.querySelector("button");
    button.disabled = true;
    say("");
    try {
      const s = await auth("password", { email: f.email.value.trim(), password: f.password.value });
      f.password.value = "";
      if (s) { store.set(s, f.stay.checked); await mine(); }
      else say("Wrong email or password.");
    } catch (err) { fail(err); }
    button.disabled = false;
  });
  window.addEventListener("hashchange", () => location.reload());

  const token = (location.hash.match(/^#share=([A-Za-z0-9_-]{43})$/) || [])[1];
  (async () => {
    try {
      if (token) await guest(token);
      else if (store.get()) await mine();
      else signIn();
    } catch (e) { fail(e); if (!token && !data) $("onLogin").hidden = false; }
  })();
})();
