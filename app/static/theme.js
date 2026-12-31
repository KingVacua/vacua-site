(function () {
  "use strict";
  var root = document.documentElement;
  var media = window.matchMedia("(prefers-color-scheme: dark)");
  var manual = false;

  function deviceTheme() {
    return media.matches ? "dark" : "light";
  }

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    root.style.colorScheme = theme;
  }

  // First paint follows the device. Nothing is stored permanently.
  applyTheme(deviceTheme());

  function onDeviceChange(event) {
    if (manual) {
      return;
    }
    applyTheme(event.matches ? "dark" : "light");
  }
  if (typeof media.addEventListener === "function") {
    media.addEventListener("change", onDeviceChange);
  } else if (typeof media.addListener === "function") {
    media.addListener(onDeviceChange);
  }

  function toggleTheme() {
    manual = true;
    var current = root.getAttribute("data-theme");
    if (current !== "light" && current !== "dark") {
      current = deviceTheme();
    }
    applyTheme(current === "dark" ? "light" : "dark");
  }

  function bindToggle() {
    var button = document.querySelector(".theme-toggle");
    if (button) {
      button.addEventListener("click", toggleTheme);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindToggle);
  } else {
    bindToggle();
  }
})();
