/* Price check: one item's offers across marketplaces at delivered cost, and a
   verdict on a quoted price. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  if (!$("priceCheck")) return;

  const IS_STATIC = document.body.dataset.static === "1";
  const BASE = document.body.dataset.base || "";
  const apiURL = (p) => (IS_STATIC ? `${BASE}${p.replace(/^\//, "")}.json` : p);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const NAMES = { bricklink: "BrickLink", ebay: "eBay", brickowl: "BrickOwl" };
  const DOT = { bricklink: 2, ebay: 3, brickowl: 4 };
  const SYM = { ILS: "₪", USD: "$", EUR: "€", GBP: "£" };
  // Listings come and go; past this age they are a guide, not an offer.
  const STALE_DAYS = 14;
  // Prices this close are the same price, given what shipping is a guess at.
  const TIE = 1.03;

  const params = new URLSearchParams(location.search);
  const state = {
    id: params.get("id") || "",
    cond: params.get("cond") === "used" ? "used" : "new",
    from: params.get("from") === "abroad" ? "abroad" : "il",
  };
  let data = null;      // offers payload for state.id
  let request = 0;      // newest load wins when two overlap

  const money = (v, ccy = data.currency) => {
    if (v == null) return "—";
    const d = Math.abs(v) >= 100 ? 0 : 2;
    return (SYM[ccy] || ccy + " ") +
      v.toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
  };
  const daysOld = (ts) => {
    // SQLite writes "2026-09-09 06:12:38", which Safari will not parse.
    const t = Date.parse(String(ts || "").replace(" ", "T"));
    return Number.isNaN(t) ? null : Math.max(0, Math.floor((Date.now() - t) / 864e5));
  };
  const day = (ts) => String(ts || "").slice(0, 10);

  const shipping = () => Math.max(0, parseFloat($("chkShip").value) || 0) * data.rates.USD;
  const landed = (o) => o.price + (o.imported ? o.vat + shipping() : 0);

  /* What the quoted price really costs, or null when none was entered. */
  function quoted() {
    const raw = parseFloat($("chkPrice").value);
    if (!(raw > 0)) return null;
    const price = raw * data.rates[$("chkCcy").value];
    if (state.from === "il") return { price, vat: 0, ship: 0, total: price };
    const vat = price / data.rates.USD > data.import.vat_exempt_usd
      ? (price * data.import.vat_pct) / 100 : 0;
    return { price, vat, ship: shipping(), total: price + vat + shipping() };
  }

  /* No marketplace here records what sets sell for in Israel, so the value is
     bracketed: nobody need sell below what it fetches abroad, and nobody need
     pay more than importing one at that price. */
  function localRange(c) {
    return c.value ? [c.value, c.value + c.value_vat + shipping()] : null;
  }

  function verdict(cost, value, best, local) {
    if (!value && !best) {
      return ["muted", "Can't judge this one",
        "There are no sales or listings on record to hold it against."];
    }
    if (best && cost > best * TIE) {
      return ["down", "You can do better",
        `The cheapest offer below comes to ${money(best)} delivered, ${money(cost - best)} less.`];
    }
    if (value && cost < value * 0.4) {
      return ["warn", "Suspiciously cheap",
        `That is ${Math.round((1 - cost / value) * 100)}% under what it sells for. Check that it is complete, genuine and the right item.`];
    }
    if (value && cost <= value * 0.8) {
      return ["up", "Great price",
        `${Math.round((1 - cost / value) * 100)}% under the ${money(value)} it usually sells for abroad.`];
    }
    if (value && cost <= value) {
      return ["up", "Good price", `At or under the ${money(value)} it usually sells for abroad.`];
    }
    if (local && cost <= local[1]) {
      return ["warn", "Fair price",
        `Inside the estimated range for Israel, ${money(local[0])} to ${money(local[1])}.`];
    }
    if (best) {
      return ["warn", "High, but hard to beat",
        (local ? `Over the ${money(local[1])} it should cost to import, yet ` : "") +
        `the cheapest offer on record comes to ${money(best)} delivered.`];
    }
    return ["down", "Too high", `Importing one should come to about ${money(local[1])}.`];
  }

  const vs = (v, value) => {
    if (!value) return "—";
    const p = Math.round((v / value - 1) * 100);
    return `${p > 0 ? "+" : p < 0 ? "−" : ""}${Math.abs(p)}%`;
  };

  /* The answer as towers, in the band: for each condition the cheapest way to
     bring one over and the range it is worth here, then the quoted price. */
  function drawTowers(q) {
    const cols = [];
    for (const [key, name] of [["new", "New"], ["used", "Used"]]) {
      const k = data.conditions[key], range = localRange(k);
      const best = k.offers.filter((o) => o.orderable).sort((a, b) => landed(a) - landed(b))[0];
      const parts = best
        ? [["price", best.price], ["tax", best.imported ? best.vat : 0], ["ship", best.imported ? shipping() : 0]]
        : range ? [["price", k.value], ["tax", k.value_vat], ["ship", shipping()]] : null;
      if (key === "used" && parts) parts[0][0] = "used";
      if (parts) cols.push({ parts, label: `${name}, from abroad`, price: `${best ? "" : "about "}${money(best ? landed(best) : range[1])}` });
      if (range) {
        cols.push({ parts: key === "new" ? [["price", range[0]], ["est", range[1] - range[0]]]
                                         : [["used", range[0]], ["usedest", range[1] - range[0]]],
          label: `${name}, in Israel`, price: `${money(range[0])} <span>to ${money(range[1])}</span>` });
      }
    }
    const shop = data.links.fliplop && SHOP.get(data.id);
    if (shop) {
      const p = shop.price * data.rates.ILS;
      cols.splice(2, 0, { parts: [["price", p]], label: "New, in a shop", price: money(p) });
    }
    if (q) cols.push({ parts: [["quote", q.total]], label: "Your price", price: money(q.total) });
    const high = Math.max(0, ...cols.map((c) => c.parts.reduce((n, p) => n + (p[1] || 0), 0)));
    const per = BRICKS.unit(high);
    const href = IS_STATIC ? `${BASE}sets/${encodeURIComponent(data.id)}.html` : `/sets/${encodeURIComponent(data.id)}`;
    const fig = data.item_type === "M";
    const pic = `https://img.bricklink.com/ItemImage/${fig ? "MN" : "SN"}/0/${
      encodeURIComponent(fig || data.id.includes("-") ? data.id : data.id + "-1")}.png`;
    $("chkTowers").innerHTML = `<div class="sethead${fig ? " fighead" : ""}">
      <h2 class="chk-title"><a href="${href}">${esc(data.name)}</a>
        <span class="soft">${esc([fig ? `Minifigure ${data.id}` : `Set ${data.id}`, data.theme, data.year].filter(Boolean).join(", "))}</span></h2>
      <figure class="setimg"><img class="cutout" src="${pic}" alt=""></figure>
      <div class="towers" style="--plates:${high / per || 1}">${cols.length ? cols.map((c) =>
        `<div class="tw-col"><b class="tw-price">${c.price}</b>${BRICKS.tower(c.parts, per)}
          <span class="tw-foot"><b>${c.label}</b></span></div>`).join("")
        : "<p>There are no prices on record for this one.</p>"}</div></div>`;
    $("chkTowers").querySelector("img").addEventListener("error", (e) => { e.target.style.visibility = "hidden"; });
    BRICKS.cutouts($("chkTowers"));
    return per;
  }

  const itemHref = (id) => (IS_STATIC ? `${BASE}check.html` : "/check") + `?id=${encodeURIComponent(id)}`;
  const share = (part, whole) => (part && whole ? `${Math.round((part / whole) * 100)}%` : "—");

  /* What the figures are worth, one by one and together, against the set in
     the same condition: used figures over a sealed set would look worthless. */
  function figsCard(cond, setValue) {
    if (!data.figs.length) return "";
    const figs = data.figs.map((f) => ({ ...f, each: f[cond], sum: f[cond] ? f[cond] * f.qty : null }))
      .sort((a, b) => (b.sum || 0) - (a.sum || 0));
    const priced = figs.filter((f) => f.each);
    const total = priced.reduce((n, f) => n + f.sum, 0);
    const missing = figs.length - priced.length;
    const head = priced.length
      ? `<p>Together the figures are worth <b>${missing ? "at least " : ""}${money(total)}</b>${
          setValue ? `, ${share(total, setValue)} of the ${money(setValue)} the ${cond} set sells for abroad` : ""}.${
          missing ? ` ${missing} of ${figs.length} have no ${cond} price yet.` : ""}</p>`
      : `<p>None of these figures has a ${cond} price yet.</p>`;
    return `<div class="card"><h3>Minifigures in this set <span class="soft">— ${cond} prices</span></h3>${head}
      <div class="table-scroll"><table><thead><tr><th>Minifigure</th><th class="num">Each</th>
        <th class="num">Qty</th><th class="num">Together</th><th class="num">Share of set</th></tr></thead><tbody>${
      figs.map((f) => `<tr><td class="chk-name"><a href="${itemHref(f.id)}" title="${esc(f.name)}"><b>${esc(f.id)}</b> ${esc(f.name)}</a></td>
        <td class="num">${money(f.each)}</td><td class="num">${f.qty}</td>
        <td class="num"><b>${money(f.sum)}</b></td><td class="num">${share(f.sum, setValue)}</td></tr>`).join("")
      }</tbody></table></div></div>`;
  }

  function setsCard(cond, figValue) {
    if (!data.in_sets.length) return "";
    return `<div class="card"><h3>Sets it comes in <span class="soft">— ${cond} prices</span></h3>
      <div class="table-scroll"><table><thead><tr><th>Set</th><th class="num">Year</th><th class="num">Qty</th>
        <th class="num">Set value</th><th class="num" title="How much of the set's value this figure carries">Figure's share</th></tr></thead><tbody>${
      data.in_sets.map((s) => `<tr><td class="chk-name"><a href="${itemHref(s.id)}" title="${esc(s.name)}"><b>${esc(s.id)}</b> ${esc(s.name)}</a></td>
        <td class="num">${s.year || "—"}</td><td class="num">${s.qty}</td><td class="num">${money(s[cond])}</td>
        <td class="num"><b>${share(figValue && figValue * s.qty, s[cond])}</b></td></tr>`).join("")
      }</tbody></table></div></div>`;
  }

  function render() {
    const c = data.conditions[state.cond];
    const local = localRange(c);
    const offers = c.offers.map((o) => ({ ...o, total: landed(o) }))
      .sort((a, b) => b.orderable - a.orderable || a.total - b.total);
    // Only what will actually ship here can be the price to beat.
    const top = offers.length && offers[0].orderable ? offers[0] : null;
    const best = top && top.total;
    const q = quoted();
    const links = Object.keys(NAMES).map((s) =>
      `<a class="btn-ghost" href="${esc(data.links[s])}" target="_blank" rel="noopener">${NAMES[s]} ↗</a>`).join(" ");
    let quote = "";
    if (q) {
      const [tone, head, why] = verdict(q.total, c.value, best, local);
      const parts = q.total > q.price
        ? ` (${money(q.price)} + ${money(q.ship)} shipping${q.vat ? ` + ${money(q.vat)} VAT` : ", no VAT"})` : "";
      quote = `<div class="chk-verdict chk-${tone}">
        <div class="chk-head">${head}</div>
        <div>${esc(why)}</div>
        <div class="soft">Your price comes to ${money(q.total)}${parts}.${
          c.confidence === "LOW" ? " The market value rests on thin evidence, so treat this as a rough guide." : ""}</div>
      </div>`;
    }

    const per = drawTowers(q);
    let html = quote;
    const key = per * 3 >= 1 ? money(per * 3).replace(".00", "") : money(per * 3);
    // How much stands behind the estimates, for both conditions.
    const backing = ["new", "used"].map((k) => {
      const d = data.conditions[k], n = d.velocity && d.velocity.sales;
      return d.value ? `${k}: ${n == null ? "" : `${n} sold abroad in 6 months, `}${(d.confidence || "unknown").toLowerCase()} confidence` : "";
    }).filter(Boolean).join("; ");
    const cheap = ["new", "used"].some((k) => data.conditions[k].offers.some((o) => o.orderable));
    html += `<p class="chk-foot">One brick is ${key}. “From abroad” is ${cheap ? "the cheapest offer on record, delivered" : "the average price, delivered"}:
      white bricks are VAT and red ones shipping. The value in Israel is an estimate, not recorded local sales, so its uncertain part is see-through. It runs from
      the average sale price abroad to the cost of importing one at that price. ${data.links.fliplop
        ? "Israeli shops often ask more for sets they still stock." : ""}${data.retail_native
        ? ` LEGO's launch price was ${money(data.retail_native, data.retail_ccy)}.` : ""}${backing ? ` What stands behind it: ${esc(backing)}.` : ""}</p>`;

    html += data.item_type === "M" ? setsCard(state.cond, c.value) : figsCard(state.cond, c.value);

    const newest = offers.map((o) => o.as_of).sort().pop();
    const age = daysOld(newest);
    if (age != null && age > STALE_DAYS) {
      html += `<div class="notice">These listings were last scanned on ${day(newest)}, ${age} days ago.
        Some will have sold or changed price, so open the marketplace before you decide.</div>`;
    }

    if (offers.length) {
      const rows = offers.map((o, i) => `<tr class="${o.orderable ? (i ? "" : "hl") : "chk-ref"}">
        <td style="white-space:nowrap"><span class="dot" style="background:var(--s${DOT[o.source]})"></span>
          <a href="${esc(data.links[o.source])}" target="_blank" rel="noopener">${NAMES[o.source]} ↗</a></td>
        <td>${o.country ? esc(o.country) : '<span class="soft" title="This marketplace does not say; counted as abroad">not stated</span>'}</td>
        <td class="num">${o.orderable ? `<b>${money(o.total)}</b>`
          : '<span title="This marketplace does not sell to buyers in Israel">reference</span>'}</td>
        <td class="num">${money(o.price)}${o.native_ccy !== data.currency
          ? `<br><span class="soft">${money(o.native, o.native_ccy)}</span>` : ""}</td>
        <td class="num">${o.orderable && o.imported ? money(shipping()) : "—"}</td>
        <td class="num">${o.orderable && o.vat ? money(o.vat) : "—"}</td>
        <td class="num">${vs(o.orderable ? o.total : o.price, c.value)}</td>
        <td class="chk-desc" title="${esc(o.description)}">${esc(o.description)}</td></tr>`).join("");
      const seen = Object.entries(c.counts).map(([s, n]) => `${NAMES[s]} ${n}`).join(", ");
      html += `<div class="card"><h3>Offers <span class="soft">— cheapest delivered first, in ${esc(data.currency)}</span></h3>
        <div class="table-scroll"><table><thead><tr><th>Where</th><th>Ships from</th>
          <th class="num">Delivered</th><th class="num">Asked</th><th class="num">Shipping</th>
          <th class="num">VAT</th><th class="num">vs market</th><th>Seller's note</th></tr></thead>
          <tbody>${rows}</tbody></table></div>
        <p class="soft chk-foot">${offers.some((o) => !o.orderable)
          ? "BrickLink stopped selling to buyers in Israel in January 2026. Its rows show what sellers ask elsewhere and are not counted as offers. " : ""}The cheapest few from each marketplace, out of ${seen} usable listings.
          Partial sets and mislabelled listings are left out. Shipping is one estimate for every seller:
          big sets cost more, so set it above. VAT is ${data.import.vat_pct}% on goods over
          $${data.import.vat_exempt_usd}. Links open the item's page, not the single listing.</p></div>`;
    } else {
      const other = state.cond === "new" ? "used" : "new";
      const n = data.conditions[other].offers.length;
      html += `<div class="card"><h3>No ${state.cond} listings on record</h3>
        <p>${n ? `There are ${n} ${other} ones: switch the condition above.`
               : "This item has not been scanned yet. Look it up directly:"}</p>${links}</div>`;
    }
    $("chkResult").innerHTML = html;
    syncURL();
  }

  function syncURL() {
    const u = new URL(location.href);
    u.search = "";
    u.searchParams.set("id", state.id);
    u.searchParams.set("cond", state.cond);
    if (parseFloat($("chkPrice").value) > 0) {
      u.searchParams.set("price", $("chkPrice").value);
      u.searchParams.set("ccy", $("chkCcy").value);
      u.searchParams.set("from", state.from);
    }
    history.replaceState(null, "", u);
  }

  function marks() {
    for (const [box, key] of [["chkCond", "cond"], ["chkFrom", "from"]]) {
      $(box).querySelectorAll("button").forEach((b) => {
        const on = b.dataset.v === state[key];
        b.classList.toggle("on", on);
        b.setAttribute("aria-pressed", on);
      });
    }
  }

  function load(id) {
    const mine = ++request;
    state.id = id;
    $("chkShop").hidden = true;
    $("chkResult").innerHTML = '<p class="soft">Loading…</p>';
    fetch(apiURL(`/api/sets/${encodeURIComponent(id)}/offers`))
      .then((r) => {
        if (r.status === 404) return null;
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then((d) => {
        if (mine !== request) return;
        data = d;
        $("chkForm").hidden = !d;
        if (!d) $("chkTowers").innerHTML = "";
        if (!d) {
          // On the published site only scanned items have a file.
          const fig = /^[a-z]/i.test(id);
          const num = fig || id.includes("-") ? id : `${id}-1`;
          $("chkResult").innerHTML = `<div class="card"><h3>No prices for ${esc(id)} yet</h3>
            <p>It has not been scanned. Look it up directly:</p>
            <a class="btn-ghost" target="_blank" rel="noopener" href="https://www.bricklink.com/v2/catalog/catalogitem.page?${fig ? "M" : "S"}=${encodeURIComponent(num)}#T=P">BrickLink ↗</a>
            <a class="btn-ghost" target="_blank" rel="noopener" href="https://www.brickowl.com/search/catalog?query=${encodeURIComponent(id)}">BrickOwl ↗</a>
            <a class="btn-ghost" target="_blank" rel="noopener" href="https://www.ebay.com/sch/i.html?_nkw=${encodeURIComponent("lego " + id)}&LH_BIN=1">eBay ↗</a>
            ${fig ? "" : `<a class="btn-ghost" target="_blank" rel="noopener" href="https://fliplop.co.il/products/${encodeURIComponent(id.replace(/-1$/, ""))}">FlipLop, shops in Israel ↗</a>`}</div>`;
          return;
        }
        state.id = d.id;
        $("chkShip").value = d.import.shipping_usd;
        marks();
        // A fresh box for each item, so the last one's handlers go with it.
        const box = $("chkShop").cloneNode(false);
        $("chkShop").replaceWith(box);
        box.hidden = !d.links.fliplop;
        if (d.links.fliplop) SHOP.mount(box, d.id, d.links.fliplop, render);
        render();
      })
      .catch(() => {
        if (mine !== request) return;
        $("chkForm").hidden = true;
        $("chkTowers").innerHTML = "";
        $("chkResult").innerHTML = '<div class="notice">Could not load the prices. Check your connection and try again.</div>';
      });
  }

  // ── picking the item ──────────────────────────────────────────────────
  let index = null;
  const catalog = () => (index = index || fetch(apiURL("/api/index"))
    .then((r) => r.json())
    .then((d) => d.rows.map((r) => ({ id: r[0], name: r[1], year: r[3], priced: r[6] })))
    .catch(() => { index = null; return []; }));
  const input = $("chkSearch"), list = $("chkSuggest");

  const choose = (id) => { list.hidden = true; input.value = id; load(id); };
  async function suggest() {
    const q = input.value.trim().toLowerCase();
    if (q.length < 2) { list.hidden = true; return; }
    const items = await catalog();
    if (q !== input.value.trim().toLowerCase()) return;
    const rank = (i) => (i.id.toLowerCase() === q ? 0 : i.id.toLowerCase().startsWith(q) ? 1 : 2);
    const hits = items.filter((i) => i.id.toLowerCase().includes(q) || i.name.toLowerCase().includes(q))
      // An exact number first, then whatever has prices to show.
      .sort((a, b) => (rank(a) && 1) - (rank(b) && 1) || b.priced - a.priced || rank(a) - rank(b))
      .slice(0, 8);
    list.innerHTML = hits.map((i) => `<a href="?id=${encodeURIComponent(i.id)}" data-id="${esc(i.id)}">
      <b>${esc(i.id)}</b> ${esc(i.name)}<span>${[i.year || "", i.priced ? "" : "no prices yet"].filter(Boolean).join(" · ")}</span></a>`).join("");
    list.hidden = !hits.length;
  }
  input.addEventListener("input", suggest);
  input.addEventListener("focus", catalog);
  input.addEventListener("keydown", (e) => {
    const links = [...list.querySelectorAll("a")];
    const at = links.findIndex((a) => a.classList.contains("on"));
    if (e.key === "Escape") { list.hidden = true; return; }
    if (e.key === "Enter") {
      e.preventDefault();
      // Typed and entered before the list caught up: take the text as a number.
      const pick = !list.hidden && (links[at] || links[0]);
      if (pick) choose(pick.dataset.id);
      else if (input.value.trim()) choose(input.value.trim());
    } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && links.length) {
      e.preventDefault();
      const next = (at + (e.key === "ArrowDown" ? 1 : at < 0 ? 0 : -1) + links.length) % links.length;
      links.forEach((a, i) => a.classList.toggle("on", i === next));
    }
  });
  list.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-id]");
    if (!a || e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    choose(a.dataset.id);
  });
  document.addEventListener("click", (e) => {
    if (!list.contains(e.target) && e.target !== input) list.hidden = true;
  });

  for (const [box, key] of [["chkCond", "cond"], ["chkFrom", "from"]]) {
    $(box).addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (b) { state[key] = b.dataset.v; marks(); render(); }
    });
  }
  for (const id of ["chkPrice", "chkCcy", "chkShip"]) $(id).addEventListener("input", render);
  $("chkForm").addEventListener("submit", (e) => e.preventDefault());

  if (parseFloat(params.get("price")) > 0) $("chkPrice").value = parseFloat(params.get("price"));
  if (SYM[params.get("ccy")]) $("chkCcy").value = params.get("ccy");
  if (state.id) { input.value = state.id; load(state.id); }
})();
