// Phone bid page: live current bid, countdown, custom amount, big-jump confirmation.
(function () {
  const fmtTime = (s) => {
    if (s <= 0) return "now";
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return h ? `${h}h ${m}m` : m ? `${m}m ${String(sec).padStart(2, "0")}s` : `${sec}s`;
  };
  // Countdowns (server sends seconds remaining, so phone clocks don't matter)
  const counters = Array.from(document.querySelectorAll(".js-countdown")).map((el) => ({ el, left: +el.dataset.remaining, t0: Date.now() }));
  function tick() {
    counters.forEach((c) => {
      const left = Math.max(0, c.left - Math.floor((Date.now() - c.t0) / 1000));
      c.el.textContent = fmtTime(left);
      if (left === 0) setTimeout(() => location.reload(), 1500);
    });
  }
  if (counters.length) { tick(); setInterval(tick, 1000); }

  const card = document.getElementById("bid-card");
  if (!card) return;
  const form = document.getElementById("bid-form");
  let nextMin = null;

  async function refresh() {
    try {
      const r = await fetch(card.dataset.statusUrl, { headers: { Accept: "application/json" }, cache: "no-store" });
      if (!r.ok) return;
      const s = await r.json();
      document.getElementById("cur-label").textContent = s.current ? "Current bid" : "Starting bid";
      const amt = document.getElementById("cur-amount");
      const newText = s.current_fmt || s.starting_fmt || s.next_min_fmt;
      if (amt.textContent !== newText) { amt.textContent = newText; amt.classList.remove("bump"); void amt.offsetWidth; amt.classList.add("bump"); }
      document.getElementById("cur-meta").textContent = s.current ? `bidder #${s.leader} · ${s.bids} bid${s.bids === 1 ? "" : "s"}` : "No bids yet";
      const you = document.getElementById("you-status");
      you.className = "you " + (s.you_lead ? "you-lead" : s.you_bid ? "you-out" : "");
      you.textContent = s.you_lead ? "You're winning!" : s.you_bid ? "You've been outbid." : "";
      const nm = document.getElementById("next-min");
      if (nm) nm.textContent = s.next_min_fmt;
      if (form && nextMin !== null && s.next_min !== nextMin) location.reload(); // quick-bid amounts are stale
      nextMin = s.next_min;
      if (form && !s.open) location.reload();
    } catch (e) { /* offline for a moment; try again next tick */ }
  }
  refresh();
  setInterval(refresh, (+card.dataset.poll || 5) * 1000);

  if (!form) return;
  const input = document.getElementById("custom-amount");
  // A quick-bid button sends its own amount (it comes first in the form); the custom
  // "Bid" button submits just the typed amount.
  document.getElementById("custom-btn").addEventListener("click", () => {
    if (!input.value.trim()) { input.focus(); return; }
    form.requestSubmit();
  });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); document.getElementById("custom-btn").click(); } });
  // Guard against fat-finger bids (e.g. 5000 instead of 50.00)
  form.addEventListener("submit", (e) => {
    const sub = e.submitter;
    const cents = sub && sub.dataset.amount ? +sub.dataset.amount : Math.round(parseFloat((input.value || "").replace(/[$,]/g, "")) * 100);
    if (nextMin && cents >= nextMin * 3 && !confirm(`Bid $${(cents / 100).toLocaleString()}? That's well above the minimum.`)) {
      e.preventDefault(); return;
    }
    // One bid per tap: ignore double-taps while the first submit is on its way.
    if (form.dataset.submitted) { e.preventDefault(); return; }
    form.dataset.submitted = "1";
    setTimeout(() => form.querySelectorAll("button").forEach((b) => (b.disabled = true)), 0);
  });
})();
