// Tiny dependency-free bar charts for the analytics pages.
//   <div class="chart" data-chart="ID" data-format="money|count" data-orient="h|v" data-label="Payments"></div>
//   <script type="application/json" id="ID">[{"label": "...", "value": 123}, ...]</script>
// Each chart is one series: bar labels carry identity, so a single brand color is used.
// Every bar has a hover/focus tooltip; the page also shows the same numbers in a table.
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const fmt = {
    money: (c) => "$" + (c / 100).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 0 }),
    count: (n) => n.toLocaleString(),
  };
  const el = (name, attrs, parent) => {
    const n = document.createElementNS(NS, name);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  };
  function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
    return 10 * p;
  }
  // Rect with only the data-end corners rounded (bars stay anchored to the baseline).
  function barPath(x, y, w, h, r, horizontal) {
    r = Math.min(r, horizontal ? h / 2 : w / 2, horizontal ? w : h);
    if (w <= 0 || h <= 0) return "";
    if (horizontal) {
      return `M${x},${y}h${w - r}a${r},${r} 0 0 1 ${r},${r}v${h - 2 * r}a${r},${r} 0 0 1 ${-r},${r}h${-(w - r)}z`;
    }
    return `M${x},${y + h}v${-(h - r)}a${r},${r} 0 0 1 ${r},${-r}h${w - 2 * r}a${r},${r} 0 0 1 ${r},${r}v${h - r}z`;
  }

  const tip = document.createElement("div");
  tip.className = "chart-tip";
  tip.hidden = true;
  document.body.appendChild(tip);
  function showTip(evt, html) {
    tip.innerHTML = html;
    tip.hidden = false;
    const r = (evt.target.getBoundingClientRect && evt.clientX === undefined) ? evt.target.getBoundingClientRect() : null;
    const x = r ? r.left + r.width / 2 : evt.clientX;
    const y = r ? r.top : evt.clientY;
    tip.style.left = Math.min(window.innerWidth - tip.offsetWidth - 8, x + 12) + window.scrollX + "px";
    tip.style.top = y - tip.offsetHeight - 10 + window.scrollY + "px";
  }
  const hideTip = () => (tip.hidden = true);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function render(box) {
    const data = JSON.parse(document.getElementById(box.dataset.chart).textContent);
    const f = fmt[box.dataset.format] || fmt.count;
    const horizontal = box.dataset.orient === "h";
    const seriesLabel = box.dataset.label || "";
    box.innerHTML = "";
    if (!data.length || data.every((d) => !d.value)) {
      box.innerHTML = '<p class="muted small chart-empty">No data yet.</p>';
      return;
    }
    const W = box.clientWidth || 600;
    const top = Math.max(...data.map((d) => d.value));
    let max = niceMax(top);
    // Counts get whole-number gridlines (4 steps): never "3.75 payments".
    if (box.dataset.format !== "money" && max % 4 !== 0) max = Math.max(4, Math.ceil(top / 4) * 4);
    let svg, H;
    if (horizontal) {
      const rowH = 30, labelW = Math.min(170, W * 0.34), valueW = 70;
      H = data.length * rowH + 8;
      svg = el("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": seriesLabel });
      const plotW = W - labelW - valueW;
      data.forEach((d, i) => {
        const y = i * rowH + 4, h = rowH - 10, w = (d.value / max) * plotW;
        const t = el("text", { x: labelW - 8, y: y + h / 2 + 4, "text-anchor": "end", class: "chart-label" }, svg);
        t.textContent = d.label.length > 24 ? d.label.slice(0, 23) + "…" : d.label;
        el("rect", { x: labelW, y: y, width: plotW, height: h, class: "chart-track", rx: 4 }, svg);
        const bar = el("path", { d: barPath(labelW, y, Math.max(w, d.value ? 2 : 0), h, 4, true), class: "chart-bar", tabindex: 0 }, svg);
        const v = el("text", { x: labelW + w + 6, y: y + h / 2 + 4, class: "chart-value" }, svg);
        v.textContent = f(d.value);
        const html = `<strong>${esc(d.label)}</strong><br>${esc(seriesLabel)}: ${f(d.value)}${d.note ? "<br>" + esc(d.note) : ""}`;
        [bar].forEach((n) => {
          n.addEventListener("mousemove", (e) => showTip(e, html));
          n.addEventListener("focus", (e) => showTip(e, html));
          n.addEventListener("mouseleave", hideTip);
          n.addEventListener("blur", hideTip);
        });
      });
    } else {
      H = 220;
      const padL = 56, padB = 28, padT = 10, plotH = H - padB - padT, plotW = W - padL - 8;
      svg = el("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": seriesLabel });
      for (let k = 0; k <= 4; k++) {
        const y = padT + plotH - (k / 4) * plotH;
        el("line", { x1: padL, x2: W - 8, y1: y, y2: y, class: k ? "chart-grid" : "chart-axis" }, svg);
        const t = el("text", { x: padL - 6, y: y + 4, "text-anchor": "end", class: "chart-tick" }, svg);
        t.textContent = f((max * k) / 4);
      }
      const slot = plotW / data.length, gap = 2, bw = Math.max(2, Math.min(48, slot - gap));
      const every = Math.ceil(data.length / Math.max(1, Math.floor(plotW / 54)));
      data.forEach((d, i) => {
        const h = (d.value / max) * plotH, x = padL + i * slot + (slot - bw) / 2;
        // Generous invisible hit target, taller than the bar itself.
        const hit = el("rect", { x: padL + i * slot, y: padT, width: slot, height: plotH, class: "chart-hit", tabindex: 0 }, svg);
        el("path", { d: barPath(x, padT + plotH - h, bw, h, 4, false), class: "chart-bar chart-bar-v" }, svg);
        if (i % every === 0) {
          const t = el("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle", class: "chart-tick" }, svg);
          t.textContent = d.label;
        }
        const html = `<strong>${esc(d.label)}</strong><br>${esc(seriesLabel)}: ${f(d.value)}${d.note ? "<br>" + esc(d.note) : ""}`;
        hit.addEventListener("mousemove", (e) => { showTip(e, html); hit.classList.add("on"); });
        hit.addEventListener("focus", (e) => { showTip(e, html); hit.classList.add("on"); });
        hit.addEventListener("mouseleave", () => { hideTip(); hit.classList.remove("on"); });
        hit.addEventListener("blur", () => { hideTip(); hit.classList.remove("on"); });
      });
    }
    box.appendChild(svg);
  }

  const boxes = document.querySelectorAll("[data-chart]");
  boxes.forEach(render);
  let t;
  window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(() => boxes.forEach(render), 150); });
})();
