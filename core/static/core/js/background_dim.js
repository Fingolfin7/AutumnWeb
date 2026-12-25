/* The header slider that dims the backdrop photo. Every input event writes
   --background-dim-opacity straight onto <body>; one debounced PATCH saves the
   value after the drag settles. A failed save is ignored: the change is already
   on screen, and only the next load loses it. */
(function () {
  "use strict";

  var SAVE_DEBOUNCE_MS = 400;

  var slider = document.getElementById("header-dimming");
  if (!slider) { return; }

  var url = slider.getAttribute("data-dim-url");
  var token = slider.closest(".dim-control").querySelector("[name=csrfmiddlewaretoken]").value;
  var timer = null;

  function save(pct) {
    fetch(url, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", "X-CSRFToken": token },
      body: JSON.stringify({ background_dimming: pct })
    }).catch(function () {});
  }

  slider.addEventListener("input", function () {
    var pct = Number(slider.value);
    document.body.style.setProperty("--background-dim-opacity", (pct / 100).toFixed(2));
    window.clearTimeout(timer);
    timer = window.setTimeout(function () { save(pct); }, SAVE_DEBOUNCE_MS);
  });
})();
