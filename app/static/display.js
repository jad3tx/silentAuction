// Table TV: refresh bids every few seconds; highlight changes; show a banner if offline.
(function () {
  const grid = document.getElementById("tv-grid");
  const status = document.getElementById("tv-status");
  const offline = document.getElementById("tv-offline");
  const poll = (+grid.dataset.poll || 5) * 1000;
  let remaining = status.dataset.remaining === "" ? null : +status.dataset.remaining, t0 = Date.now(), fails = 0;

  const fmtTime = (s) => {
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return h ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
  };
  function tick() {
    const cd = document.getElementById("tv-countdown");
    if (!cd || remaining === null) return;
    const left = Math.max(0, remaining - Math.floor((Date.now() - t0) / 1000));
    cd.textContent = fmtTime(left);
    status.classList.toggle("tv-soon", left <= 300);
  }
  setInterval(tick, 1000); tick();

  function setStatus(d) {
    remaining = d.remaining; t0 = Date.now();
    if (d.open) status.innerHTML = d.remaining !== null ? 'Closes in <span id="tv-countdown"></span>' : "Bidding open";
    else status.textContent = "Bidding closed";
    status.dataset.open = d.open ? "1" : "0";
    tick();
  }

  async function refresh() {
    try {
      const r = await fetch(grid.dataset.url, { cache: "no-store" });
      if (!r.ok) throw new Error(r.status);
      const d = await r.json();
      fails = 0; offline.hidden = true;
      if ((status.dataset.open === "1") !== d.open) setStatus(d);
      grid.querySelectorAll(".tv-card").forEach((card) => {
        const s = d.items[card.dataset.item];
        if (!s) return;
        const amount = card.querySelector(".tv-amount");
        const text = s.current_fmt || s.next_min_fmt;
        if (amount.textContent !== text) {
          amount.textContent = text;
          card.classList.remove("tv-flash"); void card.offsetWidth; card.classList.add("tv-flash");
        }
        card.querySelector(".tv-label").textContent = s.current ? "Current bid" : "Starting bid";
        card.querySelector(".tv-meta").innerHTML = s.current
          ? `<span class="tv-leader">#${s.leader}</span> · ${s.bids} bid${s.bids === 1 ? "" : "s"}` : "No bids yet";
        card.querySelector(".tv-next").textContent = d.open ? `Next bid ${s.next_min_fmt}` : "";
      });
    } catch (e) {
      if (++fails >= 3) offline.hidden = false;
    }
  }
  setInterval(refresh, poll);
  // Reload the whole page every 30 minutes, so item edits (new titles, moved tables) show up.
  setTimeout(() => location.reload(), 30 * 60 * 1000);
})();
