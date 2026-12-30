/* The add box and the owned-figures grid on the portfolio page. Without this
   file the page still works: the box takes a number and the form posts it. */
(() => {
  "use strict";
  const input = document.getElementById("addSearch");
  if (input) {
    const box = document.getElementById("addResults");
    const picked = document.getElementById("addPicked");
    const kinds = document.getElementById("addKind");
    let kind = "", items = [], active = -1, timer = 0, asked = 0;

    // Built as nodes, not HTML: names come from scraped pages.
    const el = (tag, cls, text) => {
      const n = document.createElement(tag);
      if (cls) n.className = cls;
      if (text) n.textContent = text;
      return n;
    };
    const picture = (i) => {
      const img = el("img");
      img.src = i.img;
      img.alt = "";
      img.loading = "lazy";
      img.addEventListener("error", () => { img.style.visibility = "hidden"; });
      return img;
    };
    const meta = (i) => [
      i.id, i.type === "M" ? "minifigure" : "set", i.theme, i.year,
      i.owned ? `own ${i.owned}` : "", i.wanted ? "on wishlist" : "",
    ].filter(Boolean).join(" · ");
    const price = (i) => i.used ? `${i.used} used` : i.new ? `${i.new} new`
      : i.priceable ? "not priced yet" : "no market price";

    const close = () => {
      box.hidden = true;
      active = -1;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    };
    const mark = (n) => {
      const opts = [...box.querySelectorAll(".addopt")];
      if (!opts.length) return;
      active = (n + opts.length) % opts.length;
      opts.forEach((o, i) => {
        o.classList.toggle("on", i === active);
        o.setAttribute("aria-selected", String(i === active));
      });
      opts[active].scrollIntoView({ block: "nearest" });
      input.setAttribute("aria-activedescendant", opts[active].id);
    };
    const pick = (i) => {
      input.value = i.id;
      const text = el("div");
      text.append(el("b", "", i.name), el("div", "addopt-meta", `${meta(i)} · ${price(i)}`));
      picked.replaceChildren(picture(i), text);
      picked.hidden = false;
      close();
      input.form.elements.qty.focus();
    };
    const draw = () => {
      box.replaceChildren(...items.map((i, n) => {
        const o = el("div", "addopt");
        o.id = `addOpt${n}`;
        o.setAttribute("role", "option");
        o.setAttribute("aria-selected", "false");
        const mid = el("div");
        mid.style.minWidth = "0";
        mid.append(el("div", "addopt-name", i.name), el("div", "addopt-meta", meta(i)));
        o.append(picture(i), mid, el("div", "addopt-val", price(i)));
        // mousedown would blur the input first and close the list.
        o.addEventListener("mousedown", (e) => e.preventDefault());
        o.addEventListener("click", () => pick(i));
        return o;
      }));
      if (!items.length) {
        box.append(el("div", "addempty",
          "Nothing in the catalog matches. If you know the BrickLink number, type it and press Add."));
      }
      active = -1;
      box.hidden = false;
      input.setAttribute("aria-expanded", "true");
    };
    const search = () => {
      const q = input.value.trim();
      const mine = ++asked;
      if (q.length < 2) { close(); return; }
      fetch(`/api/collection/search?q=${encodeURIComponent(q)}&kind=${kind}`)
        .then((r) => r.json())
        .then((d) => {
          // A slow answer to an earlier keystroke must not replace a later one.
          if (mine !== asked) return;
          items = d.items || [];
          draw();
        })
        .catch(() => { if (mine === asked) close(); });
    };

    input.addEventListener("input", () => {
      picked.hidden = true;
      clearTimeout(timer);
      timer = setTimeout(search, 160);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { close(); return; }
      if (box.hidden) return;
      if (e.key === "ArrowDown") { e.preventDefault(); mark(active + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); mark(active < 0 ? -1 : active - 1); }
      else if (e.key === "Enter" && active >= 0) { e.preventDefault(); pick(items[active]); }
    });
    input.addEventListener("blur", () => { asked++; clearTimeout(timer); close(); });
    // Pressing Add on a half-typed name with one clear match means that match.
    input.form.addEventListener("submit", () => {
      if (picked.hidden && items.length === 1
          && items[0].name.toLowerCase().includes(input.value.trim().toLowerCase())) {
        input.value = items[0].id;
      }
    });
    kinds.addEventListener("click", (e) => {
      const b = e.target.closest("[data-kind]");
      if (!b) return;
      kind = b.dataset.kind;
      kinds.querySelectorAll("[data-kind]").forEach((o) => {
        o.classList.toggle("on", o === b);
        o.setAttribute("aria-pressed", String(o === b));
      });
      input.focus();
      search();
    });
    if (input.value) { input.focus(); search(); }
  }

  // The loose figures and the ones inside sets are sorted and filtered as one.
  const grids = ["ownFigs", "setFigs"].map((id) => document.getElementById(id)).filter(Boolean);
  if (grids.length) {
    const filter = document.getElementById("ownFigFilter");
    const sort = document.getElementById("ownFigSort");
    const none = document.getElementById("ownFigNone");
    const lists = grids.map((grid) => [grid, [...grid.children]]);
    const num = (v) => (v === "" ? -Infinity : Number(v));
    const by = {
      value: (a, b) => num(b.dataset.value) - num(a.dataset.value),
      name: (a, b) => a.dataset.name.localeCompare(b.dataset.name),
      id: (a, b) => a.dataset.id.localeCompare(b.dataset.id, undefined, { numeric: true }),
      gain: (a, b) => (num(b.dataset.gain) > num(a.dataset.gain) ? 1
        : num(b.dataset.gain) < num(a.dataset.gain) ? -1 : 0),
    };
    sort.addEventListener("change", () => lists.forEach(
      ([grid, tiles]) => grid.append(...tiles.sort(by[sort.value]))));
    filter.addEventListener("input", () => {
      const words = filter.value.toLowerCase().split(/\s+/).filter(Boolean);
      let shown = 0;
      lists.flatMap(([, tiles]) => tiles).forEach((t) => {
        t.hidden = !words.every((w) => t.dataset.text.includes(w));
        if (!t.hidden) shown++;
      });
      none.hidden = shown > 0;
    });
  }

  // What was changed on the phone. Asked after the page is up, and offered
  // rather than reloaded: something may be half typed here.
  const synced = document.getElementById("wishSync");
  if (synced) {
    fetch("/api/portfolio/wishlist/sync", { method: "POST" }).then((r) => r.json()).then((d) => {
      if (d.changed) {
        const again = document.createElement("a");
        again.href = location.pathname;
        again.textContent = "Show it";
        synced.append("The wishlist was changed on your phone. ", again);
      } else if (d.error) synced.textContent = `The phone's wishlist is not up to date here. ${d.error}`;
      synced.hidden = !synced.textContent;
    }).catch(() => {});
  }
})();
