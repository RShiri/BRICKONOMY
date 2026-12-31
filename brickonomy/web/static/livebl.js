/* BrickLink's sold prices for an item page, asked for when it
 * opens. Local app only, and nothing is kept: see brickonomy/bricklink_api.py. */
(function () {
  "use strict";
  const box = document.getElementById("liveBl");
  const all = document.getElementById("liveAll");
  if (!box && !all) return;
  const out = (box || all).querySelector("[role=status]");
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
  if (all) {
    const button = all.querySelector("button");
    const items = JSON.parse(all.querySelector("script").textContent);
    button.addEventListener("click", async () => {
      button.disabled = true;
      let next = 0, done = 0, was = 0, now = 0, missed = 0, stop = "";
      const work = async () => {
        while (next < items.length && !stop) {
          const it = items[next++];
          let value = null;
          try {
            const r = await fetch(`/api/live/${encodeURIComponent(it.id)}?condition=${it.condition}`, { cache: "no-store" });
            const d = await r.json();
            // 502 is BrickLink refusing or failing; asking on would not help.
            if (r.status === 502 && !/does not list/.test(d.error)) stop = d.error;
            else if (r.ok && d.values[it.condition]) value = d.values[it.condition].value;
          } catch (e) { stop = "Could not reach the site's own server"; }
          if (value === null) { missed++; value = it.value || 0; }
          was += (it.value || 0) * it.qty;
          now += value * it.qty;
          out.textContent = `Asking BrickLink: ${++done} of ${items.length}`;
        }
      };
      await Promise.all([work(), work(), work()]);
      button.disabled = false;
      out.textContent = "";
      if (stop) { out.append(line("p", stop + ".", "soft")); return; }
      const p = document.createElement("p");
      p.append(line("b", money(now, all.dataset.ccy), "shop-price"), " ",
        line("span", `by today's sales, against ${money(was, all.dataset.ccy)} saved` +
          (missed ? `. ${missed} without a new price kept the saved one` : ""), "soft"));
      out.append(p);
    });
    return;
  }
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
        const v = d.values[key];
        if (v) {
          p.append(document.createElement("br"), line("b", "Worth now: " + money(v.value, v.currency)), " ",
            line("span", v.listings ? `with ${v.listings} listings` : "from sales alone", "soft"));
        }
        out.append(p);
      }
    })
    .catch(() => { out.textContent = "Could not reach the site's own server."; });
})();
