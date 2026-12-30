/* What is in the box: the parts and minifigures of a set, the sets a
   minifigure comes in, and the page for items that have no page of their own
   (set.html?id=…). The data is Rebrickable's, split into small files by
   brickonomy/inventories.py. Runs after app.js, which shares its helpers. */
(function () {
  "use strict";
  const { loadCatalog, itemURL, setImg, esc, apiURL } = window.BRICKO;
  const box = document.getElementById("inventory");
  const lite = document.getElementById("liteSet");
  if (!box) return;

  const SET_SHARDS = 500, FIG_SHARDS = 100;         // as in inventories.py
  const id = box.dataset.item || new URLSearchParams(location.search).get("id") || "";
  const isFig = /^fig-\d+$/.test(id);
  const n = (v) => v.toLocaleString("en-US");
  const many = (count, one, more) => `${n(count)} ${count === 1 ? one : more || one + "s"}`;

  const load = (kind, shard) =>
    fetch(apiURL(`/api/inventory/${kind}/${shard}`)).then((r) => {
      if (r.status === 404) return null;
      if (!r.ok) throw new Error(r.status);
      return r.json();
    });

  // Rebrickable resizes its photos; the originals run to megabytes.
  const THUMBS = "https://cdn.rebrickable.com/media/thumbs/parts/";
  const partImg = (ref) => {
    const path = typeof ref === "number" ? `elements/${ref}.jpg` : ref;
    return path ? `${THUMBS}${encodeURI(path)}/250x250p.${path.split(".").pop()}` : "";
  };
  const credit = '<p class="inv-credit">Parts data and photos: <a href="https://rebrickable.com" target="_blank" rel="noopener">Rebrickable</a>.</p>';

  // ── a set ───────────────────────────────────────────────────────────────
  const figTile = ([fig, name, qty]) => `
    <a class="figtile" href="${itemURL({ id: fig, p: 0 })}">
      <div class="figtile-img"><img src="${setImg(fig, "M")}" alt="" loading="lazy" onerror="BRICKO.imgFail(this)"></div>
      <div class="figtile-name">${qty > 1 ? `<span class="figtile-qty">${qty}×</span> ` : ""}${esc(name)}</div>
    </a>`;

  const partTile = (p, d) => {
    const [num, color, qty, ref] = p;
    const [colorName, rgb] = d.colors[color] || ["", ""];
    const src = partImg(ref);
    return `<a class="part" href="https://rebrickable.com/parts/${encodeURIComponent(num)}/" target="_blank" rel="noopener">
      <span class="part-img">${src ? `<img src="${esc(src)}" alt="" loading="lazy" onerror="BRICKO.imgFail(this)">` : ""}</span>
      <span class="part-txt"><b>${n(qty)}×</b> ${esc(d.names[num] || num)}
        <span class="part-meta">${/^[0-9a-f]{6}$/i.test(rgb) ? `<i style="background:#${rgb}"></i>` : ""}${esc(colorName)}, part ${esc(num)}</span></span>
    </a>`;
  };

  function showSet(d) {
    const set = d && Object.hasOwn(d.sets, id.replace(/-1$/, "")) ? d.sets[id.replace(/-1$/, "")] : null;
    if (!set || !(set.parts.length || set.figs.length)) {
      box.innerHTML = `<div class="card"><h3>Parts in this set</h3>
        <p class="inv-none">No parts list has been published for this set yet. New sets usually get one around their release.</p></div>`;
      return;
    }
    // Pages with priced figures already show them, with their values.
    const figs = box.dataset.figs === "0" ? [] : set.figs;
    const main = set.parts.filter((p) => !p[4]), spare = set.parts.filter((p) => p[4]);
    const total = main.reduce((sum, p) => sum + p[2], 0);
    const colors = [...new Set(main.map((p) => p[1]))]
      .map((c) => [c, (d.colors[c] || [""])[0]]).sort((a, b) => a[1].localeCompare(b[1]));
    const FIRST = 48;

    box.innerHTML = `
      ${figs.length ? `<div class="card"><h3>Minifigures in this set</h3>
        <div class="figgrid">${figs.map(figTile).join("")}</div></div>` : ""}
      ${main.length ? `<div class="card"><h3>Parts in this set</h3>
        <p class="inv-sum">${many(total, "piece")} of ${many(main.length, "kind")}${
          set.figs.length ? ", not counting the parts of its minifigures" : ""}.${
          box.dataset.pov ? ` Sold piece by piece, minifigures included, the new set comes to about <b>${esc(box.dataset.pov)}</b>.` : ""}</p>
        <div class="searchrow">
          <input class="inp" type="search" id="partFind" placeholder="Find a part, e.g. plate 2 x 4" aria-label="Find a part">
          <select class="inp" id="partColor" aria-label="Color"><option value="">All colors</option>${
            colors.map(([c, name]) => `<option value="${c}">${esc(name)}</option>`).join("")}</select>
        </div>
        <p class="inv-count" id="partCount" role="status"></p>
        <div class="partgrid" id="partGrid"></div>
        <button class="btn-ghost" type="button" id="partAll" hidden></button>
        ${spare.length ? `<details class="inv-spare"><summary>${many(spare.reduce((s, p) => s + p[2], 0), "spare piece")} also in the box</summary>
          <div class="partgrid">${spare.map((p) => partTile(p, d)).join("")}</div></details>` : ""}
        ${credit}</div>` : credit}`;
    if (!main.length) return;

    const find = document.getElementById("partFind"), color = document.getElementById("partColor");
    const grid = document.getElementById("partGrid"), all = document.getElementById("partAll");
    const count = document.getElementById("partCount");
    let open = false;
    const draw = () => {
      const words = find.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      const hits = main.filter((p) => {
        if (color.value && String(p[1]) !== color.value) return false;
        const text = ` ${p[0]} ${d.names[p[0]] || ""} ${(d.colors[p[1]] || [""])[0]}`.toLowerCase();
        return words.every((w) => text.includes(" " + w));
      });
      const filtered = words.length || color.value;
      count.textContent = !filtered ? "" : hits.length
        ? `${many(hits.reduce((s, p) => s + p[2], 0), "piece")} of ${many(hits.length, "kind")} match.`
        : "Nothing in this set matches.";
      grid.innerHTML = (open ? hits : hits.slice(0, FIRST)).map((p) => partTile(p, d)).join("");
      all.hidden = open || hits.length <= FIRST;
      all.textContent = `Show all ${n(hits.length)} kinds`;
    };
    find.addEventListener("input", draw);
    color.addEventListener("input", draw);
    all.addEventListener("click", () => { open = true; draw(); });
    draw();
  }

  // ── a minifigure ────────────────────────────────────────────────────────
  function showFig(d, items) {
    const fig = d && Object.hasOwn(d, id) ? d[id] : null;
    if (!fig || !fig.sets.length) {
      box.innerHTML = `<div class="card"><h3>Sets it comes in</h3>
        <p class="inv-none">We do not know of a set with this minifigure.</p></div>`;
      return;
    }
    const byId = new Map(items.map((i) => [i.id, i]));
    const sets = fig.sets.map(([sid, qty]) => ({ qty, ...(byId.get(sid) || { id: sid, name: "", p: 0 }) }))
      .sort((a, b) => (b.year || 0) - (a.year || 0));
    box.innerHTML = `<div class="card"><h3>Sets it comes in</h3>
      <div class="relgrid">${sets.map((s) => `
        <a class="relcard" href="${itemURL(s)}">
          <img src="${setImg(s.id, "S")}" alt="" loading="lazy" onerror="BRICKO.imgFail(this)">
          <div class="relname"><b>${esc(s.id)}</b> ${esc(s.name)}</div>
          <div class="relmeta">${[s.year, s.qty > 1 ? `${s.qty} in the set` : ""].filter(Boolean).join(" · ")}</div>
        </a>`).join("")}</div>${credit}</div>`;
  }

  const digits = /^(\d+)/.exec(id);
  const shard = isFig ? load("figs", Number(id.slice(4)) % FIG_SHARDS)
    : digits ? load("sets", Number(digits[1]) % SET_SHARDS) : Promise.resolve(null);
  const catalog = lite || isFig ? loadCatalog() : Promise.resolve([]);
  Promise.all([shard, catalog])
    .then(([d, items]) => {
      if (isFig) showFig(d, items);
      else if (digits) showSet(d);
    })
    .catch(() => {
      box.innerHTML = '<div class="card"><h3>Parts in this set</h3><p class="inv-none">The list did not load. Check the connection and reload the page.</p></div>';
    });

  // ── the page itself, for items without one ──────────────────────────────
  if (!lite) return;
  const put = (el, text) => { document.getElementById(el).textContent = text; };
  loadCatalog().then((items) => {
    const item = items.find((i) => i.id === id);
    // Prices may have arrived since this link was saved or shared.
    if (item && item.p) { location.replace(itemURL(item)); return; }
    if (!item) {
      put("liteName", id ? `${id} is not in the catalog` : "No set was chosen");
      put("liteMeta", "Search for a set or a minifigure by its name or number.");
      put("liteNoPrice", "");
      return;
    }
    document.title = `${item.name} · BRICKO`;
    put("liteName", item.name);
    put("liteMeta", (isFig
      ? ["Minifigure", item.theme]
      : [`Set ${item.id}`, item.theme, item.year, item.parts ? many(item.parts, "piece") : ""])
      .filter(Boolean).join(", ") + ".");
    if (isFig) document.getElementById("liteHead").classList.add("fighead");
    // Photos of older sets are the box front: a scene with no plain backdrop,
    // which cutting would tear holes in.
    const cut = isFig || item.year >= 2000 ? ' class="cutout"' : "";
    document.getElementById("liteImg").innerHTML =
      `<img${cut} src="${setImg(id, item.type, true)}" alt="${esc(item.name)}" onerror="BRICKO.imgFail(this)">`;
    // Rebrickable does not let a page read its pixels, so its photos stay
    // blended into the page by .cutout instead of being cut.
    if (!isFig) window.BRICKS.cutouts(lite);

    const bl = id.includes("-") ? id : `${id}-1`, q = encodeURIComponent;
    const links = isFig ? [
      ["BrickLink", `https://www.bricklink.com/v2/search.page?q=${q(item.name)}#T=M`],
      ["eBay", `https://www.ebay.com/sch/i.html?_nkw=${q("lego minifigure " + item.name)}`],
      ["Rebrickable", `https://rebrickable.com/minifigs/${q(id)}/`],
    ] : [
      ["BrickLink", `https://www.bricklink.com/v2/catalog/catalogitem.page?S=${q(bl)}`],
      ["BrickEconomy", `https://www.brickeconomy.com/set/${q(bl)}`],
      ["eBay", `https://www.ebay.com/sch/i.html?_nkw=lego+${q(id)}`],
      ["FlipLop (shops in Israel)", `https://fliplop.co.il/products/${q(id.replace(/-1$/, ""))}`],
    ];
    document.getElementById("liteLinks").innerHTML = "<span>Check its price on</span> " + links.map(([name, href]) =>
      `<a href="${href}" target="_blank" rel="noopener">${name}</a>`).join(" ");

    const related = isFig || !item.theme ? [] : items
      .filter((i) => i.theme === item.theme && i.type === item.type && i.id !== item.id)
      .sort((a, b) => Math.abs((a.year || 0) - (item.year || 0)) - Math.abs((b.year || 0) - (item.year || 0)))
      .slice(0, 12);
    document.getElementById("liteMore").hidden = !related.length;
    document.getElementById("liteRelated").innerHTML = related.map((i) => `
      <a class="relcard" href="${itemURL(i)}">
        <img src="${setImg(i.id, i.type)}" alt="" loading="lazy" onerror="BRICKO.imgFail(this)">
        <div class="relname"><b>${esc(i.id)}</b> ${esc(i.name)}</div>
        <div class="relmeta">${i.year || ""}${(i.vnew || i.vused) ? " · priced" : ""}</div>
      </a>`).join("");
  });
})();
