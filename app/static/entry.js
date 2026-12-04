// Bulk winner entry: live lookups, Enter-to-advance, Ctrl+Enter to save.
(function () {
  const data = JSON.parse(document.getElementById("lookup").textContent);
  const tbody = document.getElementById("entry-rows");
  const form = document.getElementById("entry-form");
  const rowCount = document.getElementById("row-count");

  const norm = (s) => (s || "").trim().toUpperCase();
  const money = (s) => {
    const v = parseFloat((s || "").replace(/[$,\s]/g, ""));
    return isNaN(v) ? null : Math.round(v * 100);
  };

  function batchItemCounts() {
    const counts = {};
    tbody.querySelectorAll('input[name="item"]').forEach((i) => {
      const n = norm(i.value);
      if (n) counts[n] = (counts[n] || 0) + 1;
    });
    return counts;
  }

  function check(row, counts) {
    const [itemIn, bidderIn, amountIn] = row.querySelectorAll("input");
    const itemHint = row.querySelector(".item-hint");
    const bidderHint = row.querySelector(".bidder-hint");
    const num = norm(itemIn.value);
    const item = data.items[num];

    itemHint.className = "hint item-hint";
    itemIn.classList.remove("invalid");
    if (!num) itemHint.textContent = "";
    else if (!item) { itemHint.textContent = "No such item"; itemHint.classList.add("bad"); itemIn.classList.add("invalid"); }
    else if (counts[num] > 1) { itemHint.textContent = item.title + " (entered twice!)"; itemHint.classList.add("bad"); itemIn.classList.add("invalid"); }
    else if (item.winner) { itemHint.textContent = item.title + " (already: #" + item.winner + " " + item.amount + ")"; itemHint.classList.add("warnish"); }
    else { itemHint.textContent = item.title; itemHint.classList.add("good"); }

    const b = bidderIn.value.trim();
    bidderHint.className = "hint bidder-hint";
    bidderIn.classList.remove("invalid");
    if (!b) bidderHint.textContent = "";
    else if (!data.bidders[b]) { bidderHint.textContent = "No such bidder"; bidderHint.classList.add("bad"); bidderIn.classList.add("invalid"); }
    else { bidderHint.textContent = data.bidders[b]; bidderHint.classList.add("good"); }

    amountIn.classList.remove("invalid");
    const cents = money(amountIn.value);
    if (amountIn.value.trim() && (cents === null || cents <= 0)) amountIn.classList.add("invalid");
    else if (item && item.min && cents !== null && cents < item.min) {
      amountIn.title = "Below the starting bid";
      amountIn.classList.add("invalid");
    } else amountIn.title = "";
  }

  // ---- Keep typed-but-unsaved rows in this browser so a Wi-Fi drop never loses work.
  const storageKey = form.dataset.storageKey;
  const store = {
    get() { try { return JSON.parse(localStorage.getItem(storageKey) || "[]"); } catch (e) { return []; } },
    set(rows) { try { rows.length ? localStorage.setItem(storageKey, JSON.stringify(rows)) : localStorage.removeItem(storageKey); } catch (e) { /* storage unavailable */ } },
    clear() { try { localStorage.removeItem(storageKey); } catch (e) { /* ignore */ } },
  };
  function currentRows() {
    const rows = [];
    tbody.querySelectorAll("tr").forEach((r) => {
      const v = Array.from(r.querySelectorAll("input")).map((i) => i.value);
      if (v.some((x) => x.trim())) rows.push(v);
    });
    return rows;
  }

  function checkAll() {
    const counts = batchItemCounts();
    let filled = 0;
    tbody.querySelectorAll("tr").forEach((r) => {
      check(r, counts);
      if (r.querySelector('input[name="item"]').value.trim()) filled++;
    });
    rowCount.textContent = filled ? filled + " row" + (filled === 1 ? "" : "s") + " typed, not saved yet" : "";
  }

  function addRows(n) {
    const template = tbody.querySelector("tr:last-child");
    for (let i = 0; i < n; i++) {
      const r = template.cloneNode(true);
      r.classList.remove("row-error");
      r.querySelectorAll("input").forEach((x) => { x.value = ""; x.classList.remove("invalid"); });
      r.querySelectorAll(".hint, .err").forEach((x) => (x.textContent = ""));
      tbody.appendChild(r);
    }
  }

  tbody.addEventListener("input", () => { checkAll(); store.set(currentRows()); });
  tbody.addEventListener("keydown", (e) => {
    if (e.target.tagName !== "INPUT") return;
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); return; }
    if (e.key === "Enter") {
      e.preventDefault();
      const inputs = Array.from(tbody.querySelectorAll("input"));
      const idx = inputs.indexOf(e.target);
      if (idx === inputs.length - 1) addRows(10);
      const next = Array.from(tbody.querySelectorAll("input"))[idx + 1];
      if (next) { next.focus(); next.select(); }
    }
  });
  document.getElementById("add-rows").addEventListener("click", () => addRows(10));

  form.addEventListener("submit", (e) => {
    const bad = tbody.querySelectorAll("input.invalid").length;
    if (bad && !confirm(bad + " box(es) look wrong (shown in red). Save anyway? Rows with errors won't be saved.")) e.preventDefault();
  });

  // On load: a successful save (or the server's own re-display of failed rows) clears the
  // local copy; otherwise put back any rows that never reached the server.
  if (form.dataset.clear === "1") {
    store.clear();
  } else {
    const saved = store.get();
    if (saved.length && currentRows().length === 0) {
      while (tbody.querySelectorAll("tr").length < saved.length) addRows(10);
      const trs = tbody.querySelectorAll("tr");
      saved.forEach((vals, i) => trs[i].querySelectorAll("input").forEach((inp, j) => (inp.value = vals[j] || "")));
      document.getElementById("restore-count").textContent = saved.length;
      document.getElementById("restore-note").hidden = false;
    }
  }
  document.getElementById("discard-restored").addEventListener("click", () => {
    if (!confirm("Discard the restored rows?")) return;
    store.clear();
    tbody.querySelectorAll("input").forEach((i) => (i.value = ""));
    document.getElementById("restore-note").hidden = true;
    checkAll();
  });

  checkAll();
  const first = tbody.querySelector("tr.row-error input") || tbody.querySelector("input");
  if (first) first.focus();
})();
