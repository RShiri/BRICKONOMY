/* A shop price in Israel, typed in by the person who saw it and shown beside
 * the estimate, never mixed into it.
 *
 * Kept in this browser only. No site we found lets its shop prices be read
 * automatically, and a stored list of looked-up sets would hint at what is
 * collected if it were ever published.
 */
(function () {
  "use strict";
  const KEY = "shopPrices";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const all = () => {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY));
      return saved && typeof saved === "object" ? saved : {};
    } catch (e) { return {}; }
  };
  const save = (map) => {
    try { localStorage.setItem(KEY, JSON.stringify(map)); return true; } catch (e) { return false; }
  };
  const get = (id) => {
    const map = all(), hit = Object.hasOwn(map, id) ? map[id] : null;
    return hit && hit.price > 0 ? hit : null;
  };
  const shekels = (v) => "₪" + v.toLocaleString(undefined, { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 });
  const today = () => {
    const d = new Date(), two = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
  };

  /* Draw the line for one set into `box`; `changed` runs after every edit. */
  function mount(box, id, link, changed) {
    const draw = (editing) => {
      const hit = get(id);
      const find = `<a href="${esc(link)}" target="_blank" rel="noopener">Find shop prices on FlipLop ↗</a>`;
      if (hit && !editing) {
        box.innerHTML = `<p><b class="shop-price">${esc(shekels(hit.price))}</b> new in a shop in Israel${
          hit.shop ? `, at ${esc(hit.shop)}` : ""}. <span class="soft">You saw it on ${esc(hit.seen.split("-").reverse().join("."))}.</span></p>
          <p class="shop-acts"><button type="button" class="btn-ghost" data-act="edit">Update</button>
          <button type="button" class="btn-ghost" data-act="drop">Remove</button> ${find}</p>`;
      } else {
        box.innerHTML = `<form><b>Price in a shop in Israel, new</b>
          <span class="shop-row"><input class="inp" name="price" type="number" min="1" step="any" inputmode="decimal" required placeholder="₪" aria-label="Shop price in shekels" value="${hit ? hit.price : ""}">
          <input class="inp" name="shop" maxlength="40" placeholder="Shop (optional)" aria-label="Shop name" value="${esc(hit ? hit.shop : "")}">
          <button class="btn-ghost">Save</button> ${find}</span>
          <span class="soft" role="status">Saved in this browser only. It is shown beside the estimate and does not change it.</span></form>`;
      }
    };
    box.addEventListener("click", (e) => {
      const act = e.target.closest("[data-act]");
      if (!act) return;
      if (act.dataset.act === "edit") {
        draw(true);
        box.querySelector("input").focus();
        return;
      }
      const map = all();
      delete map[id];
      save(map);
      draw();
      if (changed) changed();
    });
    box.addEventListener("submit", (e) => {
      e.preventDefault();
      const f = e.target.elements, price = parseFloat(f.price.value);
      if (!(price > 0)) return;
      if (!save({ ...all(), [id]: { price, shop: f.shop.value.trim(), seen: today() } })) {
        box.querySelector("[role=status]").textContent = "This browser is blocking storage, so the price was not saved.";
        return;
      }
      draw();
      if (changed) changed();
    });
    draw();
  }

  window.SHOP = { get, mount };
  document.querySelectorAll("[data-shop-id]").forEach((box) =>
    mount(box, box.dataset.shopId, box.dataset.shopLink));
})();
