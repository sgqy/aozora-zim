// aozora-zim reader tools: vertical writing, font size and font family.
// Preferences are kept in localStorage when the viewer allows it.
(function () {
  "use strict";
  var KEY = "aozora-zim-reader";
  var root = document.documentElement;
  var prefs = {};
  try { prefs = JSON.parse(window.localStorage.getItem(KEY) || "{}") || {}; } catch (e) { prefs = {}; }

  function save() {
    try { window.localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (e) { /* storage blocked */ }
  }

  function apply() {
    var reading = document.body && document.body.classList.contains("reading");
    root.classList.toggle("tategaki", !!(reading && prefs.vertical));
    root.classList.toggle("gothic", !!prefs.gothic);
    root.style.setProperty("--font-scale", String(prefs.scale || 1));
  }

  apply();

  var box = document.getElementById("reader-tools");
  if (!box) { return; }

  function button(label, title, onClick, pressed) {
    var b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.title = title;
    if (pressed !== undefined) { b.setAttribute("aria-pressed", pressed ? "true" : "false"); }
    b.addEventListener("click", function () { onClick(b); apply(); save(); });
    box.appendChild(b);
    return b;
  }

  button("縦書き", "縦書きと横書きを切り替え", function (b) {
    prefs.vertical = !prefs.vertical;
    b.setAttribute("aria-pressed", prefs.vertical ? "true" : "false");
    window.setTimeout(scrollToStart, 0);
  }, !!prefs.vertical);
  button("ゴシック", "明朝体とゴシック体を切り替え", function (b) {
    prefs.gothic = !prefs.gothic;
    b.setAttribute("aria-pressed", prefs.gothic ? "true" : "false");
  }, !!prefs.gothic);
  button("Ａ－", "文字を小さく", function () { prefs.scale = Math.max(0.7, (prefs.scale || 1) - 0.1); });
  button("Ａ＋", "文字を大きく", function () { prefs.scale = Math.min(2.0, (prefs.scale || 1) + 0.1); });
  box.hidden = false;

  var text = document.querySelector(".main_text");
  // After switching to vertical writing, show the text box from its first column (the right edge).
  function scrollToStart() {
    if (!text || !root.classList.contains("tategaki")) { return; }
    text.scrollIntoView({ block: "start" });
    text.scrollLeft = 0;
  }

  // In vertical mode, let the mouse wheel move through the text from right to left.
  if (text) {
    text.addEventListener("wheel", function (ev) {
      if (!root.classList.contains("tategaki") || Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) { return; }
      text.scrollLeft -= ev.deltaY;
      ev.preventDefault();
    }, { passive: false });
  }
})();
