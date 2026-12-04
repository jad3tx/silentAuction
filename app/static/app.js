// Site-wide behaviours driven by data attributes, so no user data ever lands in inline JS.
//   data-confirm="…"  on a <form> or <button>: ask before submitting
//   data-once         on a <form>: disable its buttons after the first submit (no double payments)
//   data-autosubmit   on a <select>: submit the form when it changes
(function () {
  document.addEventListener("submit", function (e) {
    const form = e.target;
    const btn = e.submitter;
    const msg = (btn && btn.dataset.confirm) || form.dataset.confirm;
    if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
    if (form.hasAttribute("data-once")) {
      if (form.dataset.submitted) { e.preventDefault(); return; }
      form.dataset.submitted = "1";
      setTimeout(() => form.querySelectorAll("button").forEach((b) => (b.disabled = true)), 0);
    }
  }, true);
  document.addEventListener("change", function (e) {
    if (e.target.matches("select[data-autosubmit]")) e.target.form.requestSubmit();
  });
})();
