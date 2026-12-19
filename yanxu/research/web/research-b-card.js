document.addEventListener("click", function (ev) {
  if (ev.target && ev.target.closest("[data-action='print-card']")) {
    window.print();
  }
});
