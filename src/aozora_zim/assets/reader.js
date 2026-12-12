// aozora-zim reader. Everything here is an addition: without scripts every
// page is complete and reads horizontally. With scripts, a reading page gets
//   - a toolbar: vertical writing, gothic typeface, text size;
//   - vertical writing that fills the window and scrolls sideways with the
//     wheel, arrow keys, PageUp/PageDown, Space, Home and End;
//   - notes on gaiji characters that open on click, tap or hover.
// Preferences are kept in localStorage when the reader app allows it.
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
  var root = document.documentElement;
  var prefs = readPrefs();

  root.classList.add("az-js");
  applyPrefs();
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

  // The classes take effect only on reading pages (see style.css).
  function applyPrefs() {
    root.classList.toggle("az-tate", !!prefs.vertical);
    root.classList.toggle("az-gothic", !!prefs.gothic);
    root.style.setProperty("--font-scale", String(scale()));
  }

  function start() {
    var body = document.body;
    var book = document.querySelector("article.book");
    if (!body || !body.classList.contains("reading") || !book) { return; }
    var header = document.querySelector("header.site");
    var footer = document.querySelector("footer.site");
    var meta = book.querySelector(".metadata");
    var text = book.querySelector(".main_text") || book;
    var sx = scrollSign();
    var buttons = {};
    var anchor = null; // the reading position, valid while the scroll offsets equal anchorAt
    var anchorAt = null;
    var scrollFrame = 0;
    var resizeFrame = 0;
    var handlersOn = false;

    function vertical() { return root.classList.contains("az-tate"); }
    function px(value) { return parseFloat(value) || 0; }

    // Engines disagree on scrollLeft when a box starts at its right edge,
    // as vertical text does. The standard (Chromium 86+, Firefox, Safari)
    // counts from 0 at the right edge down to negative values; Chromium 85
    // and older count from 0 at the left edge. In both, a larger scrollLeft
    // shows more of the right side. Old Edge and IE count up from 0 at the
    // right edge instead, so there a larger value shows more of the left.
    // The code below only ever moves by a difference times this sign.
    function scrollSign() {
      var outer = document.createElement("div");
      var inner = document.createElement("div");
      outer.style.cssText = "position:absolute;top:0;left:-9999px;width:100px;height:1px;overflow:hidden;direction:rtl";
      inner.style.cssText = "width:200px;height:1px";
      outer.appendChild(inner);
      body.appendChild(outer);
      var sign = 1;
      if (outer.scrollLeft === 0) {
        outer.scrollLeft = 1;
        if (outer.scrollLeft > 0) { sign = -1; }
      }
      body.removeChild(outer);
      return sign;
    }

    // Move the view dx pixels to the right (negative: to the left).
    function scrollRight(dx) {
      var before = book.scrollLeft;
      book.scrollLeft += sx * dx;
      return book.scrollLeft !== before;
    }

    // Forward in vertical text is leftward.
    function advance(d) { return scrollRight(-d); }

    function toStart() {
      if (vertical()) {
        book.scrollLeft = sx * book.scrollWidth; // clamped to the right edge
      } else {
        window.scrollTo(0, 0);
      }
    }

    function toEnd() { book.scrollLeft = -sx * book.scrollWidth; } // clamped to the left edge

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

    // null means "at the start": the title is in view.
    function savePosition() {
      var box = contentBox();
      var pos;
      if (vertical()) {
        pos = caretAt(box.right - 4, box.top + 4);
      } else {
        if (book.getBoundingClientRect().top >= 0) { return null; }
        pos = caretAt(box.left + 4, 4);
      }
      if (!pos || !book.contains(pos.node) || (meta && meta.contains(pos.node))) { return null; }
      return pos;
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
        window.scrollBy(0, r.top - 4);
      }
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
    }

    // Apply a change of settings and keep the reader at the same place.
    function change(update) {
      var pos = currentPosition();
      hideNote();
      update();
      applyPrefs();
      savePrefs();
      placeFooter();
      setVerticalHandlers();
      keepPosition(pos);
      refreshButtons();
    }

    // ---- toolbar ---------------------------------------------------------
    function addButton(box, name, label, title, onClick) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      b.title = title;
      b.setAttribute("aria-label", title);
      b.addEventListener("click", function () { change(onClick); });
      box.appendChild(b);
      buttons[name] = b;
    }

    function refreshButtons() {
      if (!buttons.vertical) { return; }
      buttons.vertical.setAttribute("aria-pressed", prefs.vertical ? "true" : "false");
      buttons.gothic.setAttribute("aria-pressed", prefs.gothic ? "true" : "false");
      buttons.smaller.disabled = scale() <= MIN_SCALE;
      buttons.larger.disabled = scale() >= MAX_SCALE;
    }

    function buildTools() {
      if (!header) { return; }
      var box = document.createElement("div");
      box.className = "az-tools";
      box.setAttribute("role", "group");
      box.setAttribute("aria-label", "表示の設定");
      addButton(box, "vertical", "縦書き", "縦書きと横書きを切り替え", function () { prefs.vertical = !prefs.vertical; });
      addButton(box, "gothic", "ゴシック", "明朝体とゴシック体を切り替え", function () { prefs.gothic = !prefs.gothic; });
      addButton(box, "smaller", "Ａ－", "文字を小さく", function () { prefs.scale = Math.max(MIN_SCALE, Math.round(scale() * 10 - 1) / 10); });
      addButton(box, "larger", "Ａ＋", "文字を大きく", function () { prefs.scale = Math.min(MAX_SCALE, Math.round(scale() * 10 + 1) / 10); });
      header.appendChild(box);
      refreshButtons();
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

    function onWheel(ev) {
      if (ev.ctrlKey || ev.metaKey) { return; } // zoom
      ev.stopPropagation(); // Kiwix JS shows and hides its toolbars on wheel events
      if (Math.abs(ev.deltaX) >= Math.abs(ev.deltaY)) { return; } // already sideways
      var unit = ev.deltaMode === 1 ? lineSize() : ev.deltaMode === 2 ? pageSize() : 1;
      if (advance(ev.deltaY * unit)) { ev.preventDefault(); }
    }

    // Plain arrows, PageUp/PageDown, Space, Home and End are not shortcuts in
    // the reader apps (the Kiwix PWA takes Home before the page sees it).
    function onKey(ev) {
      if (ev.defaultPrevented || ev.altKey || ev.ctrlKey || ev.metaKey) { return; }
      var t = ev.target;
      var tag = t && t.tagName;
      if (t && (t.isContentEditable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT")) { return; }
      switch (ev.key) {
        case "ArrowLeft": case "Left": case "ArrowDown": case "Down": advance(2 * lineSize()); break;
        case "ArrowRight": case "Right": case "ArrowUp": case "Up": advance(-2 * lineSize()); break;
        case "PageDown": advance(pageSize()); break;
        case "PageUp": advance(-pageSize()); break;
        case " ": case "Spacebar":
          if (tag === "BUTTON" || tag === "SUMMARY" || tag === "A") { return; } // Space presses these
          advance(ev.shiftKey ? -pageSize() : pageSize());
          break;
        case "Home": toStart(); break;
        case "End": toEnd(); break;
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
      } else { // under the line, or above it near the bottom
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

    // ---- start -----------------------------------------------------------
    buildTools();
    initLinks();
    initNotes();
    placeFooter();
    setVerticalHandlers();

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
      if (!vertical()) { return; }
      window.cancelAnimationFrame(resizeFrame);
      resizeFrame = window.requestAnimationFrame(function () {
        keepPosition(anchor);
        resizeFrame = 0;
      });
    });

    if (vertical()) {
      var target = targetOf(window.location.hash.slice(1));
      if (target && book.contains(target)) { reveal(target); }
    }
  }
})();
