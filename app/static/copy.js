(function () {
  "use strict";
  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return Promise.reject(new Error("no clipboard"));
  }
  document.addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest("[data-copy]") : null;
    if (!button) {
      return;
    }
    var text = button.getAttribute("data-copy") || "";
    if (!text) {
      return;
    }
    var original = button.textContent;
    copyText(text).then(
      function () {
        button.textContent = "Copied";
        window.setTimeout(function () {
          button.textContent = original;
        }, 1600);
      },
      function () {
        button.textContent = "Press Ctrl+C to copy";
        window.setTimeout(function () {
          button.textContent = original;
        }, 2400);
      }
    );
  });
})();
