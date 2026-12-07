(function () {
  "use strict";

  var script = document.currentScript;
  if (!script) {
    var scripts = Array.prototype.slice.call(document.scripts);
    script = scripts.find(function (item) { return item.dataset && item.dataset.widgetId; });
  }
  if (!script || !script.dataset.widgetId) return;
  if (document.getElementById("urban-threads-widget-root")) return;

  var widgetId = script.dataset.widgetId.trim();
  var widgetOrigin = (script.dataset.widgetOrigin || new URL(script.src, window.location.href).origin).replace(/\/+$/, "");
  var apiBase = (script.dataset.apiBase || "").replace(/\/+$/, "");
  if (!apiBase || !/^https?:\/\//i.test(apiBase)) {
    console.error("Urban Threads widget: configure a valid public Automation API origin.");
    return;
  }
  if (!/^utw_[A-Za-z0-9_-]{20,}$/.test(widgetId)) {
    console.error("Urban Threads widget: the public widget identifier is invalid.");
    return;
  }

  var root = document.createElement("div");
  root.id = "urban-threads-widget-root";
  root.style.cssText = "position:fixed;right:24px;bottom:24px;z-index:2147483000;font-family:Arial,sans-serif;";

  var launcher = document.createElement("button");
  launcher.type = "button";
  launcher.setAttribute("aria-label", "Open Urban Threads AI support");
  launcher.textContent = "CHAT WITH US";
  launcher.style.cssText = "height:54px;padding:0 22px;border:0;border-radius:999px;background:#20251f;color:#fff;font-size:10px;font-weight:700;letter-spacing:.14em;box-shadow:0 12px 40px rgba(24,30,22,.22);cursor:pointer;";

  var frame = document.createElement("iframe");
  frame.title = "Urban Threads customer support assistant";
  frame.src = widgetOrigin + "/?widgetId=" + encodeURIComponent(widgetId) + "&apiBase=" + encodeURIComponent(apiBase);
  frame.referrerPolicy = "origin";
  frame.setAttribute("allow", "clipboard-write");
  frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
  frame.style.cssText = "display:none;width:min(390px,calc(100vw - 32px));height:min(650px,calc(100vh - 112px));border:1px solid #dfe2d8;border-radius:18px;background:#f7f7f2;box-shadow:0 24px 70px rgba(24,30,22,.24);margin-bottom:14px;";

  function setOpen(open) {
    frame.style.display = open ? "block" : "none";
    launcher.textContent = open ? "CLOSE CHAT" : "CHAT WITH US";
    launcher.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) frame.focus();
  }

  launcher.addEventListener("click", function () {
    setOpen(frame.style.display === "none");
  });

  window.addEventListener("message", function (event) {
    if (event.origin !== widgetOrigin || event.source !== frame.contentWindow) return;
    if (event.data && event.data.type === "UT_WIDGET_CLOSE") setOpen(false);
  });

  root.appendChild(frame);
  root.appendChild(launcher);
  document.body.appendChild(root);
  setOpen(false);
})();
