/* Price towers and photo cut-outs, shared by every page.
 *
 * window.BRICKS.unit / .stack mirror brickonomy/web/towers.py, and .tower
 * writes the same markup as the `tower` macro in _macros.html, for pages that
 * render in the browser. Keep the three in step.
 */
(function () {
  "use strict";
  if (window.BRICKS) return;

  function unit(highest, most) {
    if (!(highest > 0)) return 1;
    const raw = highest / (most || 60);
    const ten = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 5, 10].find((s) => s * ten >= raw * (1 - 1e-9));
    return +(step * ten).toFixed(6);
  }

  function stack(parts, per) {
    let total = 0, level = 0;
    const out = [];
    parts.forEach(([kind, amount]) => {
      if (!(amount > 0)) return;
      total += amount;
      const top = Math.max(level + 1, Math.floor(total / per + 0.5));
      const plates = top - level;
      level = top;
      out.push({ kind, amount, plates,
        blocks: [...Array(Math.floor(plates / 3)).fill(3), ...Array(plates % 3).fill(1)] });
    });
    return out;
  }

  /* parts: [[kind, amount], …] from the ground up. Kinds: price, tax, ship,
     est, used, usedest, fig, quote. */
  function tower(parts, per) {
    const segs = stack(parts, per).reverse();
    if (!segs.length) return "";
    return `<span class="tw" aria-hidden="true"><i class="tw-studs k-${segs[0].kind}"></i>${
      segs.map((s) => `<span class="tw-seg k-${s.kind}">${
        s.blocks.slice().reverse().map((n) => `<i class="b${n}"></i>`).join("")}</span>`).join("")}</span>`;
  }

  /* BrickLink photographs everything on a plain light backdrop. Flood it away
     from the edges inward, so white parts of the model itself stay white, and
     crop to what is left so the model stands on the plate under it. A photo
     that will not cooperate (no backdrop, no CORS) is left as it came. */
  function cut(img) {
    if (img.dataset.cut) return;
    img.dataset.cut = "1";
    const done = () => img.classList.add("cut");
    const src = new Image();
    src.crossOrigin = "anonymous";
    src.onerror = done;
    src.onload = () => {
      try {
        const k = Math.min(1, 900 / Math.max(src.naturalWidth, src.naturalHeight));
        const w = Math.round(src.naturalWidth * k), h = Math.round(src.naturalHeight * k);
        const c = document.createElement("canvas");
        c.width = w; c.height = h;
        const g = c.getContext("2d", { willReadFrequently: true });
        g.fillStyle = "#fff";
        g.fillRect(0, 0, w, h);
        g.drawImage(src, 0, 0, w, h);
        const im = g.getImageData(0, 0, w, h), p = im.data;
        const at = (x, y) => (y * w + x) * 4;
        // The backdrop's own colour: the middle one of the four corners.
        const corners = [at(1, 1), at(w - 2, 1), at(1, h - 2), at(w - 2, h - 2)];
        const mid = (o) => corners.map((i) => p[i + o]).sort((a, b) => a - b)[2];
        const bg = [mid(0), mid(1), mid(2)];
        if (Math.min(...bg) < 190) return done();
        const off = (i) => Math.max(Math.abs(p[i] - bg[0]), Math.abs(p[i + 1] - bg[1]),
          Math.abs(p[i + 2] - bg[2]));
        const tol = /\/MN\//.test(src.src) ? 9 : 18;
        // Older figure photos fade from grey to white, so there the flood may
        // also follow small steps. On white that would eat white torsos.
        const fades = Math.min(...bg) < 246;
        const near4 = (i, j) => Math.max(Math.abs(p[i] - p[j]), Math.abs(p[i + 1] - p[j + 1]),
          Math.abs(p[i + 2] - p[j + 2])) <= 4;
        const seen = new Uint8Array(w * h), q = [];
        const push = (x, y, from) => {
          if (x < 0 || y < 0 || x >= w || y >= h) return;
          const n = y * w + x, d = seen[n] ? 0 : off(n * 4);
          if (seen[n] || (d > tol && !(fades && d < 55 && (from === undefined || near4(n * 4, from * 4))))) return;
          seen[n] = 1;
          q.push(n);
        };
        for (let x = 0; x < w; x++) { push(x, 0); push(x, h - 1); }
        for (let y = 0; y < h; y++) { push(0, y); push(w - 1, y); }
        while (q.length) {
          const n = q.pop(), x = n % w, y = (n - x) / w;
          push(x + 1, y, n); push(x - 1, y, n); push(x, y + 1, n); push(x, y - 1, n);
        }
        let x0 = w, y0 = h, x1 = 0, y1 = 0;
        for (let n = 0; n < w * h; n++) {
          if (seen[n]) { p[n * 4 + 3] = 0; continue; }
          const x = n % w, y = (n - x) / w;
          // Edge pixels are part model, part backdrop; fade them by how much
          // backdrop they hold, or every model gets a pale outline.
          const edge = (x && seen[n - 1]) || (x < w - 1 && seen[n + 1]) ||
            (y && seen[n - w]) || (y < h - 1 && seen[n + w]);
          if (edge) p[n * 4 + 3] = Math.min(255, 60 + off(n * 4) * 3);
          if (x < x0) x0 = x; if (x > x1) x1 = x;
          if (y < y0) y0 = y; if (y > y1) y1 = y;
        }
        if (x1 - x0 < 8 || y1 - y0 < 8) return done();
        g.putImageData(im, 0, 0);
        const o = document.createElement("canvas");
        o.width = x1 - x0 + 1; o.height = y1 - y0 + 1;
        o.getContext("2d").drawImage(c, -x0, -y0);
        o.toBlob((blob) => {
          if (!blob) return done();
          img.addEventListener("load", done, { once: true });
          img.src = URL.createObjectURL(blob);
        });
      } catch (e) { done(); }
    };
    src.src = img.currentSrc || img.src;
  }

  /* Cut each photo as it comes near the screen: a fig-heavy set has thirty. */
  const near = "IntersectionObserver" in window
    ? new IntersectionObserver((hits) => hits.forEach((hit) => {
        if (!hit.isIntersecting) return;
        near.unobserve(hit.target);
        cut(hit.target);
      }), { rootMargin: "300px" })
    : null;
  function cutouts(root) {
    (root || document).querySelectorAll("img.cutout:not([data-cut])").forEach((img) =>
      (near ? near.observe(img) : cut(img)));
  }

  window.BRICKS = { unit, stack, tower, cutouts };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => cutouts());
  else cutouts();
})();
