// aozora-zim reader. Everything here is an addition: without scripts every
// page is complete and reads horizontally. With scripts, a reading page gets
//   - a settings menu: vertical writing, typeface, ruby on or off, text size;
//   - vertical writing that fills the window and scrolls sideways, smoothly,
//     with the wheel, arrow keys, PageUp/PageDown, Space, Home and End;
//   - notes on gaiji characters that open on click, tap or hover.
// Every page gets the menu with a choice of palette (配色), which gives way
// while the reader app recolours the page itself, and prints with its
// closed <details> open. Preferences are kept in localStorage when the
// reader app allows it.
//
// The file is loaded in <head> without defer, so the classes on <html> are
// set before anything is drawn and a vertical page never flashes horizontal.
// The rest waits for the document. Plain ES5 for old reader engines; events
// only through addEventListener, because reader apps assign window.onload,
// window.onscroll and the like for themselves.
(function () {
  "use strict";
  var KEY = "aozora-zim-reader";
  var MIN_SCALE = 0.7;
  var MAX_SCALE = 2;
  // the palettes of style.css, in the order of the menu; "auto" follows the app or the system
  var THEMES = [["auto", "自動"], ["light", "白"], ["sepia", "セピア"], ["dark", "黒"]];
  var root = document.documentElement;
  var prefs = readPrefs();
  var appTheme = null; // the palette the reader app needs while it recolours the page
  var menu = null; // the settings menu, once the header is there

  root.classList.add("az-js");
  applyPrefs();
  watchAppTheme();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }

  function readPrefs() {
    try {
      var p = JSON.parse(window.localStorage.getItem(KEY) || "{}");
      return p && typeof p === "object" ? p : {};
    } catch (e) {
      return {};
    }
  }

  function savePrefs() {
    try {
      window.localStorage.setItem(KEY, JSON.stringify(prefs));
    } catch (e) { /* storage blocked: the setting lasts for this page only */ }
  }

  function scale() {
    var s = Number(prefs.scale);
    return s >= MIN_SCALE && s <= MAX_SCALE ? Math.round(s * 10) / 10 : 1;
  }

  function chosenTheme() {
    for (var i = 1; i < THEMES.length; i++) {
      if (THEMES[i][0] === prefs.theme) { return prefs.theme; }
    }
    return "auto";
  }

  // The reading settings take effect only on reading pages, the palette on
  // every page (see style.css).
  function applyPrefs() {
    var theme = appTheme || chosenTheme();
    root.classList.toggle("az-tate", !!prefs.vertical);
    root.classList.toggle("az-gothic", !!prefs.gothic);
    root.classList.toggle("az-noruby", prefs.ruby === false);
    root.classList.toggle("az-light", theme === "light");
    root.classList.toggle("az-sepia", theme === "sepia");
    root.classList.toggle("az-dark", theme === "dark");
    root.style.setProperty("--font-scale", String(scale()));
  }

  // ---- palettes of the reader apps ---------------------------------------
  // Kiwix JS shows its dark theme by inverting the whole page: class _invert
  // on the frame, and the stylesheet #kiwixJSTheme in the page. The Kiwix JS
  // PWA adds style-dark-invert.css, which inverts as well, or style-dark.css,
  // which forces light text. An inversion would turn our dark palette back
  // into a light one, so while it is on the page keeps the light palette;
  // under style-dark.css it takes the dark one. The menu is hidden meanwhile.
  function findAppTheme() {
    var frame = null;
    try {
      frame = window.frameElement;
    } catch (e) { /* a frame of another origin */ }
    if (frame && /(^|\s)_(mw)?invert(\s|$)/i.test(frame.className || "")) { return "light"; }
    var links = document.getElementsByTagName("link");
    for (var i = 0; i < links.length; i++) {
      var href = links[i].getAttribute("href") || "";
      if (links[i].id === "kiwixJSTheme" ? /invert/i.test(href) : /style-dark-invert\.css/.test(href)) { return "light"; }
      if (/style-dark\.css/.test(href)) { return "dark"; }
    }
    return null;
  }

  function checkAppTheme() {
    var found = findAppTheme();
    if (found === appTheme) { return; }
    appTheme = found;
    applyPrefs();
    if (menu) { menu.showTheme(); }
  }

  // The apps add these marks while the page loads, or later when the
  // reader switches their theme.
  function watchAppTheme() {
    checkAppTheme();
    window.addEventListener("load", checkAppTheme);
    if (!window.MutationObserver) { return; }
    var watcher = new MutationObserver(checkAppTheme);
    if (document.head) { watcher.observe(document.head, { childList: true }); }
    try {
      if (window.frameElement) { watcher.observe(window.frameElement, { attributes: true, attributeFilter: ["class"] }); }
    } catch (e) { /* a frame of another origin */ }
  }

  // ---- every page ----------------------------------------------------------
  function el(tag, className, text) {
    var e = document.createElement(tag);
    if (className) { e.className = className; }
    if (text) { e.textContent = text; }
    return e;
  }

  // The settings menu: a button in the header that opens a panel over the
  // page. Not <details>, which Kiwix for iOS and macOS opens on every page
  // load. Kiwix for Android leaves the elements of class navbox out when it
  // reads a page aloud, so the reader does not hear the menu.
  function buildMenu(header) {
    var box = el("div", "az-menu navbox");
    var button = el("button", "az-menu-button", "表示設定");
    var panel = el("div", "az-panel");
    var rows = 0;
    var themeRow = null;
    button.type = "button";
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-controls", "az-panel");
    panel.id = "az-panel";
    panel.setAttribute("role", "group");
    panel.setAttribute("aria-label", "表示の設定");
    panel.hidden = true;
    box.appendChild(button);
    box.appendChild(panel);
    header.appendChild(box);

    function setOpen(open) {
      panel.hidden = !open;
      button.setAttribute("aria-expanded", open ? "true" : "false");
    }
    button.addEventListener("click", function () { setOpen(panel.hidden); });
    document.addEventListener("click", function (ev) {
      if (!panel.hidden && !box.contains(ev.target)) { setOpen(false); }
    });
    document.addEventListener("keydown", function (ev) {
      if (!panel.hidden && (ev.key === "Escape" || ev.key === "Esc")) {
        setOpen(false);
        button.focus();
      }
    });

    function row(name, label, role) {
      var r = el("div", "az-row");
      var caption = el("span", "az-label", label);
      caption.id = "az-label-" + name;
      r.setAttribute("role", role);
      r.setAttribute("aria-labelledby", caption.id);
      r.appendChild(caption);
      panel.appendChild(r);
      rows++;
      return r;
    }

    // A setting with a few values: radio buttons, which a screen reader
    // announces as one group and the arrow keys move through.
    function choice(name, label, options, current, onPick) {
      var r = row(name, label, "radiogroup");
      var seg = el("span", "az-seg");
      for (var i = 0; i < options.length; i++) {
        var item = el("label");
        var input = el("input");
        input.type = "radio";
        input.name = "az-" + name;
        input.value = options[i][0];
        input.checked = options[i][0] === current;
        input.addEventListener("change", function () {
          if (this.checked) { onPick(this.value); }
        });
        item.appendChild(input);
        item.appendChild(el("span", "", options[i][1]));
        seg.appendChild(item);
      }
      r.appendChild(seg);
      return r;
    }

    // Buttons that stay focusable when they can do nothing, so that a
    // keyboard keeps its place: aria-disabled instead of disabled.
    function actions(name, label, list) {
      var r = row(name, label, "group");
      var seg = el("span", "az-seg");
      var made = {};
      for (var i = 0; i < list.length; i++) {
        var spec = list[i];
        var b = spec.text ? el("button", "", spec.text) : el("output", "az-value");
        if (spec.text) {
          b.type = "button";
          if (spec.name) { b.setAttribute("aria-label", spec.name); }
          b.addEventListener("click", function (act) {
            return function () {
              if (this.getAttribute("aria-disabled") !== "true") { act(); }
            };
          }(spec.act));
        } else {
          b.setAttribute("aria-live", "polite");
        }
        made[spec.key] = b;
        seg.appendChild(b);
      }
      r.appendChild(seg);
      return made;
    }

    menu = {
      panel: panel,
      choice: choice,
      actions: actions,
      // The palette: the last row on a reading page, the only one elsewhere.
      // It is hidden while the reader app recolours the page.
      addTheme: function () {
        themeRow = choice("theme", "配色", THEMES, chosenTheme(), function (value) {
          prefs.theme = value;
          applyPrefs();
          savePrefs();
        });
        menu.showTheme();
      },
      showTheme: function () {
        if (!themeRow) { return; }
        themeRow.hidden = !!appTheme;
        box.hidden = rows === 1 && !!appTheme;
        if (box.hidden) { setOpen(false); }
      }
    };
    return menu;
  }

  // A printout shows the table of contents and the card as well, which are
  // closed on screen.
  function initPrint() {
    var opened = [];
    window.addEventListener("beforeprint", function () {
      var closed = document.querySelectorAll("details:not([open])");
      for (var i = 0; i < closed.length; i++) {
        closed[i].open = true;
        opened.push(closed[i]);
      }
    });
    window.addEventListener("afterprint", function () {
      for (var i = 0; i < opened.length; i++) { opened[i].open = false; }
      opened = [];
    });
  }

  function start() {
    var body = document.body;
    var book = document.querySelector("article.book");
    var header = document.querySelector("header.site");
    initPrint();
    if (!body || !body.classList.contains("reading") || !book) {
      if (header) { buildMenu(header).addTheme(); }
      return;
    }
    root.classList.add("az-reading");
    var footer = document.querySelector("footer.site");
    var meta = book.querySelector(".metadata");
    var text = book.querySelector(".main_text") || book;
    var model = scrollModel();
    var glide = { target: 0, frame: 0, time: 0, at: 0 };
    var size = null; // the text size controls of the menu
    var anchor = null; // the reading position, valid while the scroll offsets equal anchorAt
    var anchorAt = null;
    var scrollFrame = 0;
    var resizeFrame = 0;
    var handlersOn = false;
    var rubyMarked = false;

    function vertical() { return root.classList.contains("az-tate"); }
    function px(value) { return parseFloat(value) || 0; }

    // Engines disagree on scrollLeft when a box starts at its right edge,
    // as vertical text does. The standard (Chromium 86+, Firefox, Safari)
    // runs from 0 at the right edge down to negative values. Chromium 85 and
    // older run from 0 at the left edge up to the right edge. Old Edge and
    // IE run from 0 at the right edge up to positive values. The code below
    // works with the distance from the start of the text (the right edge)
    // and converts it here.
    function scrollModel() {
      var outer = document.createElement("div");
      var inner = document.createElement("div");
      outer.style.cssText = "position:absolute;top:0;left:-9999px;width:100px;height:1px;overflow:hidden;direction:rtl";
      inner.style.cssText = "width:200px;height:1px";
      outer.appendChild(inner);
      body.appendChild(outer);
      var m = "standard";
      if (outer.scrollLeft > 0) {
        m = "legacy"; // starts at the far end of 0..max
      } else {
        outer.scrollLeft = 1;
        if (outer.scrollLeft > 0) { m = "reverse"; }
      }
      body.removeChild(outer);
      return m;
    }

    function maxScroll() { return Math.max(0, book.scrollWidth - book.clientWidth); }

    // How far the view has moved from the start of the text.
    function progress() {
      var x = book.scrollLeft;
      return model === "standard" ? -x : model === "legacy" ? maxScroll() - x : x;
    }

    function setProgress(p) {
      var max = maxScroll();
      p = Math.max(0, Math.min(max, p));
      book.scrollLeft = model === "standard" ? -p : model === "legacy" ? max - p : p;
    }

    // Move the view dx pixels to the right (negative: to the left) at once.
    function scrollRight(dx) {
      stopGlide();
      var before = progress();
      setProgress(before - dx);
      return progress() !== before;
    }

    function toStart() {
      if (vertical()) {
        scrollRight(Infinity);
      } else {
        window.scrollTo(0, 0);
      }
    }

    // ---- smooth scrolling --------------------------------------------------
    // A step of the wheel or a key glides to its target over a few frames,
    // like native scrolling; steps in quick succession add up. Touch and the
    // scrollbar are native already. With reduced motion asked for, steps are
    // instant.
    function smoothAllowed() {
      return !!window.requestAnimationFrame &&
        !(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce), (update: slow)").matches);
    }

    function stopGlide() {
      if (glide.frame) {
        window.cancelAnimationFrame(glide.frame);
        glide.frame = 0;
      }
    }

    // Head for distance p from the start. Returns false if the view is
    // already there (at the start or the end), so the browser keeps the event.
    function glideTo(p, smooth) {
      p = Math.max(0, Math.min(maxScroll(), p));
      var now = progress();
      if (!glide.frame && Math.abs(p - now) < 0.5) { return false; }
      if (!smooth || !smoothAllowed()) {
        stopGlide();
        setProgress(p);
        return true;
      }
      glide.target = p;
      if (!glide.frame) {
        glide.time = 0;
        glide.at = now;
        glide.frame = window.requestAnimationFrame(glideStep);
      }
      return true;
    }

    // Forward (leftward in vertical text) by d pixels; a step during a glide
    // counts from where the glide is heading.
    function advance(d, smooth) {
      return glideTo((glide.frame ? glide.target : progress()) + d, smooth || glide.frame !== 0);
    }

    function glideStep(time) {
      glide.frame = 0;
      var now = progress();
      if (Math.abs(now - glide.at) > 1) { return; } // moved by touch, the scrollbar or find: let go
      var dt = glide.time ? Math.min(time - glide.time, 50) : 16;
      glide.time = time;
      var rest = glide.target - now;
      // Each frame covers a share of the rest, about a third at 60 Hz, so a
      // wheel step of 100 pixels settles in under 0.2 seconds.
      var next = Math.abs(rest) < 2 ? glide.target : now + rest * (1 - Math.exp(-dt / 40));
      setProgress(next);
      glide.at = progress();
      if (glide.at === now && next !== glide.target) { // a step too small to show
        setProgress(glide.target);
        glide.at = progress();
      }
      if (glide.at !== now && Math.abs(glide.target - glide.at) >= 0.5) {
        glide.frame = window.requestAnimationFrame(glideStep);
      }
    }

    // ---- reading position ------------------------------------------------
    // A position is the character at the start corner of the view: top right
    // in vertical writing, top left in horizontal. Unlike a scroll offset it
    // stays right when the text is laid out again.
    function caretAt(x, y) {
      var p;
      if (document.caretPositionFromPoint) {
        p = document.caretPositionFromPoint(x, y);
        return p ? { node: p.offsetNode, offset: p.offset } : null;
      }
      if (document.caretRangeFromPoint) {
        p = document.caretRangeFromPoint(x, y);
        return p ? { node: p.startContainer, offset: p.startOffset } : null;
      }
      return null;
    }

    function contentBox() {
      var r = book.getBoundingClientRect();
      var cs = window.getComputedStyle(book);
      return {
        left: r.left + px(cs.paddingLeft), right: r.right - px(cs.paddingRight),
        top: r.top + px(cs.paddingTop), bottom: r.bottom - px(cs.paddingBottom)
      };
    }

    // null means "at the start": the title is in view. An open menu lies
    // over the start corner of vertical text, so it is out of sight while
    // the corner is looked at.
    function savePosition() {
      var box = contentBox();
      var cover = menu && !menu.panel.hidden ? menu.panel : null;
      var pos;
      if (vertical()) {
        if (cover) { cover.style.visibility = "hidden"; }
        pos = caretAt(box.right - 4, box.top + 4);
        if (cover) { cover.style.visibility = ""; }
      } else {
        var inset = topInset();
        if (book.getBoundingClientRect().top >= inset) { return null; }
        if (cover) { cover.style.visibility = "hidden"; }
        pos = caretAt(box.left + 4, inset + 4);
        if (cover) { cover.style.visibility = ""; }
      }
      if (!pos || !book.contains(pos.node) || (meta && meta.contains(pos.node))) { return null; }
      // In ruby text, which the next change may hide, take the start of the ruby.
      var el = pos.node.nodeType === 1 ? pos.node : pos.node.parentNode;
      var rt = el && el.closest ? el.closest("rt, rp") : null;
      return rt && rt.parentNode ? { node: rt.parentNode, offset: 0 } : pos;
    }

    // The box of the first visible character after a position. A caret at
    // the start of a line is often reported at the end of the text before
    // it, and the characters right after it may be line breaks of the source
    // or the hidden parentheses of ruby, which have no box; so walk forward
    // through the text until a character has one.
    function rectOf(pos) {
      var walker = document.createTreeWalker(book, 4 /* NodeFilter.SHOW_TEXT */, null, false);
      var node = pos.node;
      var i = 0;
      if (node.nodeType === 3) {
        i = pos.offset;
      } else if (node.childNodes[pos.offset] && node.childNodes[pos.offset].nodeType === 3) {
        node = node.childNodes[pos.offset];
      } else {
        var from = node.childNodes[pos.offset];
        if (!from) { // after the last child: continue past the whole element
          from = node;
          while (from.lastChild) { from = from.lastChild; }
        }
        walker.currentNode = from;
        node = walker.nextNode();
      }
      var range = document.createRange();
      for (var seen = 0; node && seen < 400; seen++) {
        var s = node.data;
        for (; i < s.length && seen < 400; i++, seen++) {
          if (/\s/.test(s.charAt(i))) { continue; }
          range.setStart(node, i);
          range.setEnd(node, i + 1);
          var rects = range.getClientRects();
          if (rects.length && (rects[0].width || rects[0].height)) { return rects[0]; }
        }
        walker.currentNode = node;
        node = walker.nextNode();
        i = 0;
      }
      return null;
    }

    function restorePosition(pos) {
      var r = pos && pos.node.isConnected !== false ? rectOf(pos) : null;
      if (!r) {
        toStart();
      } else if (vertical()) {
        scrollRight(r.right - contentBox().right);
      } else {
        window.scrollBy(0, r.top - topInset() - 4);
      }
    }

    // In horizontal writing the header stays at the top of the window
    // (style.css), so the text in view starts below it, and a link to a
    // heading scrolls it to below the header.
    function topInset() {
      if (vertical() || !header) { return 0; }
      return Math.max(0, header.getBoundingClientRect().bottom);
    }

    function setInset() {
      var stuck = header && !vertical() && /sticky/.test(window.getComputedStyle(header).position);
      root.style.scrollPaddingTop = stuck ? header.offsetHeight + 8 + "px" : "";
    }

    // The position is taken again only after the reader has scrolled, so
    // several changes in a row (Ａ＋ Ａ＋ Ａ＋) keep the same character in view
    // instead of drifting back a line each time.
    function scrollState() { return book.scrollLeft + "," + window.pageYOffset + "," + vertical(); }

    function currentPosition() {
      if (anchorAt !== scrollState()) {
        anchor = savePosition();
        anchorAt = scrollState();
      }
      return anchor;
    }

    function keepPosition(pos) {
      restorePosition(pos);
      anchor = pos;
      anchorAt = scrollState();
      rememberChunks(); // the chunks changed size with the settings, and the view is placed anew
    }

    // Apply a change of settings and keep the reader at the same place.
    function change(update) {
      var pos = currentPosition();
      hideNote();
      update();
      applyPrefs();
      savePrefs();
      markRuby();
      placeFooter();
      setVerticalHandlers();
      setInset();
      keepPosition(pos);
      refreshSize();
    }

    // ---- settings menu ---------------------------------------------------
    function setScale(value) {
      return function () { change(function () { prefs.scale = value(); }); };
    }

    function refreshSize() {
      if (!size) { return; }
      var s = scale();
      size.value.textContent = Math.round(s * 100) + "%";
      size.smaller.setAttribute("aria-disabled", s <= MIN_SCALE ? "true" : "false");
      size.larger.setAttribute("aria-disabled", s >= MAX_SCALE ? "true" : "false");
      size.reset.setAttribute("aria-disabled", s === 1 ? "true" : "false");
    }

    function buildMenuItems() {
      if (!header) { return; }
      var m = buildMenu(header);
      m.choice("dir", "向き", [["v", "縦書き"], ["h", "横書き"]], prefs.vertical ? "v" : "h", function (v) {
        change(function () { prefs.vertical = v === "v"; });
      });
      m.choice("face", "書体", [["mincho", "明朝"], ["gothic", "ゴシック"]], prefs.gothic ? "gothic" : "mincho", function (v) {
        change(function () { prefs.gothic = v === "gothic"; });
      });
      if (book.querySelector("rt")) {
        m.choice("ruby", "振り仮名", [["on", "表示"], ["off", "隠す"]], prefs.ruby === false ? "off" : "on", function (v) {
          change(function () { prefs.ruby = v === "on"; });
        });
      }
      // "Ａ－" says little when read out: the size buttons are named in words.
      size = m.actions("size", "文字の大きさ", [
        { key: "smaller", text: "Ａ－", name: "文字を小さく", act: setScale(function () { return Math.max(MIN_SCALE, Math.round(scale() * 10 - 1) / 10); }) },
        { key: "value" },
        { key: "larger", text: "Ａ＋", name: "文字を大きく", act: setScale(function () { return Math.min(MAX_SCALE, Math.round(scale() * 10 + 1) / 10); }) },
        { key: "reset", text: "標準", name: "文字の大きさを標準に戻す", act: setScale(function () { return 1; }) }
      ]);
      m.addTheme();
      refreshSize();
    }

    // Hidden ruby is display: none, which screen readers and the read-aloud
    // of Kiwix Desktop leave out. Kiwix for Android reads aloud the text of
    // a copy of the page, hidden or not, but without the elements of class
    // navbox: so hidden ruby gets that class too.
    function markRuby() {
      var hide = root.classList.contains("az-noruby");
      if (hide === rubyMarked) { return; }
      rubyMarked = hide;
      var list = book.querySelectorAll("rt, rp");
      for (var i = 0; i < list.length; i++) { list[i].classList.toggle("navbox", hide); }
    }

    // ---- vertical writing ------------------------------------------------
    // The footer joins the end of the line of columns, so the page needs no
    // vertical scrolling at all.
    function placeFooter() {
      if (!footer) { return; }
      if (vertical()) {
        if (footer.parentNode !== book) { book.appendChild(footer); }
      } else if (footer.parentNode === book) {
        book.parentNode.insertBefore(footer, book.nextSibling);
      }
    }

    function lineSize() {
      var cs = window.getComputedStyle(text);
      return px(cs.lineHeight) || px(cs.fontSize) * 1.9;
    }

    function pageSize() {
      var box = contentBox();
      return Math.max(box.right - box.left - lineSize(), lineSize());
    }

    // A mouse wheel sends a step of about 100 pixels (or 3 lines) at a time,
    // which glides. A touchpad sends a stream of small steps that is smooth
    // already, so those apply at once, unless a glide is under way.
    function onWheel(ev) {
      if (ev.ctrlKey || ev.metaKey) { return; } // zoom
      ev.stopPropagation(); // Kiwix JS shows and hides its toolbars on wheel events
      if (Math.abs(ev.deltaX) >= Math.abs(ev.deltaY)) { return; } // already sideways
      var unit = ev.deltaMode === 1 ? lineSize() : ev.deltaMode === 2 ? pageSize() : 1;
      var d = ev.deltaY * unit;
      if (advance(d, Math.abs(d) >= 40)) { ev.preventDefault(); }
    }

    // Plain arrows, PageUp/PageDown, Space, Home and End are not shortcuts in
    // the reader apps (the Kiwix PWA takes Home before the page sees it).
    function onKey(ev) {
      if (ev.defaultPrevented || ev.altKey || ev.ctrlKey || ev.metaKey) { return; }
      var t = ev.target;
      var tag = t && t.tagName;
      if (t && (t.isContentEditable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT")) { return; }
      switch (ev.key) {
        case "ArrowLeft": case "Left": case "ArrowDown": case "Down": advance(2 * lineSize(), true); break;
        case "ArrowRight": case "Right": case "ArrowUp": case "Up": advance(-2 * lineSize(), true); break;
        case "PageDown": advance(pageSize(), true); break;
        case "PageUp": advance(-pageSize(), true); break;
        case " ": case "Spacebar":
          if (tag === "BUTTON" || tag === "SUMMARY" || tag === "A") { return; } // Space presses these
          advance(ev.shiftKey ? -pageSize() : pageSize(), true);
          break;
        case "Home": glideTo(0, true); break;
        case "End": glideTo(maxScroll(), true); break;
        default: return;
      }
      ev.preventDefault();
      ev.stopPropagation();
    }

    // A wheel listener that may cancel the event holds up ordinary
    // scrolling, so the handlers are attached only while the page is vertical.
    function setVerticalHandlers() {
      var on = vertical();
      if (on === handlersOn) { return; }
      handlersOn = on;
      var method = on ? "addEventListener" : "removeEventListener";
      document[method]("wheel", onWheel, { passive: false });
      document[method]("keydown", onKey);
    }

    // Links within the page (the table of contents). In vertical writing the
    // text scrolls inside the article, which WebKit does not follow for
    // #fragments, and the kiwix-serve viewer rewrites the links after load;
    // so the targets are noted now and scrolled to here.
    function reveal(el) {
      var target = (el.closest && el.closest("h1, h2, h3, h4, h5, h6")) || el;
      scrollRight(target.getBoundingClientRect().right - contentBox().right);
    }

    function targetOf(hash) {
      try {
        return hash ? document.getElementById(decodeURIComponent(hash)) : null;
      } catch (e) {
        return null; // malformed escape
      }
    }

    function initLinks() {
      var links = book.querySelectorAll('a[href^="#"]');
      for (var i = 0; i < links.length; i++) {
        links[i].setAttribute("data-az-target", links[i].getAttribute("href").slice(1));
      }
      book.addEventListener("click", function (ev) {
        if (!vertical() || ev.defaultPrevented || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) { return; }
        var a = ev.target.closest && ev.target.closest("a[data-az-target]");
        var target = a && targetOf(a.getAttribute("data-az-target"));
        if (!target) { return; }
        ev.preventDefault();
        ev.stopPropagation(); // keep the kiwix-serve viewer from navigating again
        reveal(target);
      });
    }

    // ---- gaiji notes -----------------------------------------------------
    // The static page keeps the note in a title attribute, which browsers
    // show on hover. Kiwix Desktop shows no tooltips and touch screens cannot
    // hover, so the note moves to data-note and opens in a box of our own.
    var note = null;
    var noteFor = null;
    var notePinned = false;

    function showNote(el, pin) {
      if (!note) {
        note = document.createElement("div");
        note.className = "az-note";
        note.id = "az-note";
        note.setAttribute("role", "tooltip");
        body.appendChild(note);
      }
      var same = noteFor === el;
      if (noteFor && !same) { noteFor.removeAttribute("aria-describedby"); }
      notePinned = !!pin || (same && notePinned);
      noteFor = el;
      note.textContent = el.getAttribute("data-note");
      note.hidden = false;
      el.setAttribute("aria-describedby", "az-note");
      var r = el.getBoundingClientRect();
      var w = note.offsetWidth;
      var h = note.offsetHeight;
      var vw = document.documentElement.clientWidth;
      var vh = window.innerHeight;
      var x;
      var y;
      if (vertical()) { // beside the column, on the side the text goes on
        x = r.left - w - 6;
        if (x < 4) { x = r.right + 6; }
        y = r.top + r.height / 2 - h / 2;
      }
      if (!vertical() || x + w > vw - 4) { // under the character, or above it near the bottom
        x = r.left + r.width / 2 - w / 2;
        y = r.bottom + 6;
        if (y + h > vh - 4) { y = r.top - h - 6; }
      }
      note.style.left = Math.max(4, Math.min(x, vw - w - 4)) + "px";
      note.style.top = Math.max(4, Math.min(y, vh - h - 4)) + "px";
    }

    function hideNote() {
      if (!note || note.hidden) { return; }
      note.hidden = true;
      note.textContent = ""; // a read-aloud copy of the page would read it
      notePinned = false;
      if (noteFor) { noteFor.removeAttribute("aria-describedby"); }
      noteFor = null;
    }

    function initNotes() {
      var list = book.querySelectorAll(".gaiji[title]");
      if (!list.length) { return; }
      for (var i = 0; i < list.length; i++) {
        list[i].setAttribute("data-note", list[i].getAttribute("title"));
        list[i].removeAttribute("title");
      }
      document.addEventListener("click", function (ev) {
        var g = gaijiOf(ev);
        if (g) { showNote(g, true); } else { hideNote(); }
      });
      book.addEventListener("pointerover", function (ev) {
        var g = ev.pointerType === "mouse" ? gaijiOf(ev) : null;
        if (g && !notePinned) { showNote(g, false); }
      });
      book.addEventListener("pointerout", function (ev) {
        if (ev.pointerType === "mouse" && !notePinned && gaijiOf(ev)) { hideNote(); }
      });
      document.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape" || ev.key === "Esc") { hideNote(); }
      });
      window.addEventListener("scroll", hideNote, { passive: true });
    }

    function gaijiOf(ev) {
      return ev.target && ev.target.closest ? ev.target.closest(".gaiji[data-note]") : null;
    }

    // ---- chunks of a long text --------------------------------------------
    // The middle of a long text comes in chunks that the browser lays out
    // only near the window (chunks.py). Until then a chunk has an estimated
    // size, so it grows or shrinks when it comes near. Chromium and Firefox
    // keep the text in view where it was (scroll anchoring). Safari does not:
    // there, when a chunk before the view changes size, move the view by as
    // much.
    var chunkList = [];

    function rememberChunks() {
      for (var i = 0; i < chunkList.length; i++) {
        var r = chunkList[i].getBoundingClientRect();
        chunkList[i].azSize = vertical() ? r.width : r.height;
      }
    }

    function initChunks() {
      if (!window.ResizeObserver || (window.CSS && CSS.supports && CSS.supports("overflow-anchor", "auto"))) { return; }
      chunkList = book.querySelectorAll(".az-chunk");
      if (!chunkList.length) { return; }
      var observer = new window.ResizeObserver(function (entries) {
        var edge = vertical() ? contentBox().right : topInset();
        var shift = 0;
        for (var i = 0; i < entries.length; i++) {
          var el = entries[i].target;
          var r = el.getBoundingClientRect();
          var size = vertical() ? r.width : r.height;
          var d = el.azSize === undefined ? 0 : size - el.azSize;
          el.azSize = size;
          // before the view as it was: right of it in vertical writing, above it otherwise
          if (d && (vertical() ? r.left + d >= edge : r.bottom - d <= edge)) { shift += d; }
        }
        if (!shift) { return; }
        if (vertical()) {
          setProgress(progress() + shift);
          if (glide.frame) { glide.target += shift; glide.at = progress(); }
        } else {
          window.scrollBy(0, shift);
        }
      });
      for (var i = 0; i < chunkList.length; i++) { observer.observe(chunkList[i]); }
    }

    // ---- start -----------------------------------------------------------
    buildMenuItems();
    markRuby();
    initLinks();
    initNotes();
    placeFooter();
    setVerticalHandlers();
    setInset();
    initChunks();

    // Keep the place when the window changes size, for example when a phone
    // turns or its address bar comes and goes.
    book.addEventListener("scroll", function () {
      hideNote();
      if (!vertical() || scrollFrame) { return; }
      scrollFrame = window.requestAnimationFrame(function () {
        scrollFrame = 0;
        if (!resizeFrame) { currentPosition(); } // not while the text is laid out anew
      });
    }, { passive: true });
    window.addEventListener("resize", function () {
      hideNote();
      setInset(); // the header may take more or fewer lines now
      if (!vertical()) { return; }
      window.cancelAnimationFrame(resizeFrame);
      resizeFrame = window.requestAnimationFrame(function () {
        keepPosition(anchor);
        resizeFrame = 0;
      });
    });

    var target = targetOf(window.location.hash.slice(1));
    if (target && book.contains(target)) {
      if (vertical()) {
        reveal(target);
      } else { // engines without :has() scrolled the heading under the header
        var top = target.getBoundingClientRect().top;
        if (top >= 0 && top < topInset()) { window.scrollBy(0, top - topInset() - 8); }
      }
    }
  }
})();
