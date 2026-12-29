/* BrickLink's sold prices for the item on this page, asked for when the page
 * opens. Local app only, and nothing is kept: see brickonomy/bricklink_api.py. */
(function () {
  "use strict";
  const box = document.getElementById("liveBl");
  if (!box) return;
  const out = box.querySelector("[role=status]");
  const money = (v, ccy) => {
    try {
      return new Intl.NumberFormat("en", { style: "currency", currency: ccy, currencyDisplay: "narrowSymbol",
        maximumFractionDigits: v < 100 ? 2 : 0, minimumFractionDigits: 0 }).format(v);
    } catch (e) { return v + " " + ccy; }
  };
  const line = (tag, text, cls) => {
    const el = document.createElement(tag);
    el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  fetch("/api/live/" + encodeURIComponent(box.dataset.item), { cache: "no-store" })
    .then((r) => r.json())
    .then((d) => {
      out.textContent = "";
      if (d.error) { out.append(line("p", d.error + ".", "soft")); return; }
      for (const [key, label] of [["new", "New"], ["used", "Used"]]) {
        const s = d[key], p = document.createElement("p");
        if (s) {
          p.append(line("b", money(s.average, s.currency), "shop-price"), " " + label.toLowerCase() + " ",
            line("span", `${s.sales} ${s.sales === 1 ? "sale" : "sales"}, from ${money(s.low, s.currency)} to ${money(s.high, s.currency)}`, "soft"));
        } else {
          p.append(line("b", label), " ", line("span", "nothing sold", "soft"));
        }
        out.append(p);
      }
    })
    .catch(() => { out.textContent = "Could not reach the site's own server."; });
})();
