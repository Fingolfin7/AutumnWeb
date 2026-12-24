/* Shell behaviour for the server-rendered pages (base.html): the bottom sheet
   and self-submitting selects. */
(function () {
  "use strict";

  /* The sheet is opened by [data-sheet-open="<id>"] and closed by any
     [data-close] inside it, or Escape. Focus returns to the opener. */
  var lastOpener = null;

  function openSheet(id) {
    var sheet = document.getElementById(id);
    sheet.classList.add("is-open");
    sheet.querySelector("a, button, input, select, textarea").focus();
  }

  function closeSheet(sheet) {
    sheet.classList.remove("is-open");
    if (lastOpener) { lastOpener.focus(); lastOpener = null; }
  }

  document.addEventListener("click", function (event) {
    var opener = event.target.closest("[data-sheet-open]");
    if (opener) {
      lastOpener = opener;
      openSheet(opener.getAttribute("data-sheet-open"));
      return;
    }
    var closer = event.target.closest(".sheet [data-close]");
    if (closer) { closeSheet(closer.closest(".sheet")); }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") { return; }
    var open = document.querySelector(".sheet.is-open");
    if (open) { closeSheet(open); }
  });

  /* The header's context switcher: picking is the action. Without JS its form
     still submits through a <noscript> button. */
  document.addEventListener("change", function (event) {
    var select = event.target.closest("select[data-autosubmit]");
    if (select) { select.form.submit(); }
  });
})();
