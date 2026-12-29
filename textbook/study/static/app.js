/* Study: the shell's behaviour.
 *
 * Dependency-free apart from htmx and KaTeX, both loaded by base.html.
 *   - maths: every .math element is drawn by KaTeX on load and after each swap
 *   - keys: a button with data-key="x" is clicked when x is pressed
 *     (Space is data-key=" "), except while typing in a field
 *   - Ctrl+O opens the quick switcher; Escape closes it and the drawer
 *   - keytips: a tap of Alt tags everything that can be pressed with
 *     letters, and typing a tag presses it, so no page needs a mouse
 *   - the drawer opens from the rail and closes on a second click or outside
 *   - [data-timer-start] counts up; [data-countdown-seconds] counts down,
 *     past zero, and gains class "over" when it does
 *   - split view: the two .divider elements resize the note and panel
 *     columns by pointer or arrow keys; widths are remembered in this
 *     browser and a double-click resets them
 *   - tab strips: .tabs > .tab[data-tab="x"] shows [data-tab-panel="x"] in
 *     the strip's parent (or its closest [data-tabs-scope]) and hides the
 *     others; the choice is remembered per page kind (the first path
 *     segment, or the strip's data-tabs="key"), unless the strip says
 *     data-tabs-remember="false"
 *
 * Browser storage holds only these conveniences; every read and write is
 * guarded, and the page works the same without it.
 */
(function () {
  "use strict";

  /* ------------------------------------------------------------- maths */

  function renderMath(scope) {
    if (!window.katex) return;
    var nodes = (scope || document).querySelectorAll(".math:not([data-math-done])");
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var tex = el.textContent;
      try {
        window.katex.render(tex, el, {
          displayMode: el.classList.contains("block"),
          throwOnError: false,
        });
        el.setAttribute("data-math-done", "");
        el.setAttribute("data-tex", tex);
      } catch (err) {
        /* leave the TeX as text; it is still readable */
      }
    }
  }

  /* -------------------------------------------------------------- keys */

  function isTyping(target) {
    if (!target) return false;
    var tag = target.tagName;
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
  }

  function isVisible(el) {
    return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  }

  function findKeyTarget(key) {
    var wanted = key.length === 1 ? key.toLowerCase() : key;
    var candidates = document.querySelectorAll("[data-key]");
    for (var i = 0; i < candidates.length; i++) {
      var el = candidates[i];
      var own = el.getAttribute("data-key");
      own = own.length === 1 ? own.toLowerCase() : own;
      if (own !== wanted) continue;
      if (el.disabled || el.getAttribute("aria-disabled") === "true") continue;
      if (el.closest("[hidden]") || !isVisible(el)) continue;
      return el;
    }
    return null;
  }

  /* ------------------------------------------------------------ drawer */

  function drawer() { return document.getElementById("drawer"); }

  function setExpanded(mode) {
    var items = document.querySelectorAll(".rail [data-drawer]");
    for (var i = 0; i < items.length; i++) {
      items[i].setAttribute("aria-expanded", items[i].getAttribute("data-drawer") === mode ? "true" : "false");
    }
  }

  function closeDrawer() {
    var d = drawer();
    if (!d || d.hidden) return false;
    d.hidden = true;
    d.removeAttribute("data-mode");
    setExpanded(null);
    return true;
  }

  function openDrawer(mode) {
    var d = drawer();
    if (!d) return;
    d.setAttribute("data-mode", mode);
    d.hidden = false;
    setExpanded(mode);
    var current = d.querySelector('[aria-current="page"]');
    if (current) current.scrollIntoView({ block: "center" });
    var first = current || d.querySelector("a, button, summary");
    if (first) first.focus({ preventScroll: true });
  }

  /* ---------------------------------------------------------- switcher */

  function switcher() { return document.getElementById("switcher"); }

  function openSwitcher() {
    var s = switcher();
    if (!s) return;
    closeDrawer();
    s.hidden = false;
    var input = s.querySelector("input");
    if (input) { input.focus(); input.select(); }
  }

  function closeSwitcher() {
    var s = switcher();
    if (!s || s.hidden) return false;
    s.hidden = true;
    return true;
  }

  function switcherLinks() {
    var s = switcher();
    return s ? Array.prototype.slice.call(s.querySelectorAll(".switcher-results a")) : [];
  }

  /* ------------------------------------------------------------ clocks */

  var countdownStarts = new WeakMap();

  function formatSeconds(total) {
    var negative = total < 0;
    var s = Math.abs(Math.trunc(total));
    var h = Math.floor(s / 3600);
    var m = Math.floor((s % 3600) / 60);
    var sec = s % 60;
    var text = (h ? h + ":" + String(m).padStart(2, "0") : String(m)) + ":" + String(sec).padStart(2, "0");
    return (negative ? "−" : "") + text;
  }

  function parseStart(value) {
    if (/^\d+(\.\d+)?$/.test(value)) {
      var n = parseFloat(value);
      return n < 1e11 ? n * 1000 : n; /* epoch seconds or milliseconds */
    }
    var t = Date.parse(value);
    return isNaN(t) ? Date.now() : t;
  }

  function tick() {
    var now = Date.now();
    var timers = document.querySelectorAll("[data-timer-start]");
    for (var i = 0; i < timers.length; i++) {
      var start = parseStart(timers[i].getAttribute("data-timer-start"));
      timers[i].textContent = formatSeconds(Math.max(0, (now - start) / 1000));
    }
    var downs = document.querySelectorAll("[data-countdown-seconds]");
    for (var j = 0; j < downs.length; j++) {
      var el = downs[j];
      if (!countdownStarts.has(el)) countdownStarts.set(el, now);
      var allowed = parseFloat(el.getAttribute("data-countdown-seconds")) || 0;
      var left = allowed - (now - countdownStarts.get(el)) / 1000;
      var shown = left < 0 ? -Math.ceil(-left) : Math.ceil(left);
      el.textContent = formatSeconds(shown);
      el.classList.toggle("over", left < 0);
    }
  }

  /* ----------------------------------------------------------- storage */

  function recall(key) {
    try {
      var raw = window.localStorage.getItem(key);
      return raw === null ? null : JSON.parse(raw);
    } catch (err) {
      return null;
    }
  }

  function remember(key, value) {
    try {
      if (value === null) window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, JSON.stringify(value));
    } catch (err) {
      /* private window or blocked storage: the setting just is not kept */
    }
  }

  /* ---------------------------------------------------------- dividers */

  var SPLIT_KEY = "study.split.widths";
  var STEP = 16; /* px per arrow key; Shift moves four times as far */
  var drag = null;

  function remPx() {
    return parseFloat(window.getComputedStyle(document.documentElement).fontSize) || 16;
  }

  function minPx(stage, name, fallbackRem) {
    var value = window.getComputedStyle(stage).getPropertyValue(name).trim();
    var m = /^([\d.]+)rem$/.exec(value);
    var px = /^([\d.]+)px$/.exec(value);
    if (px) return parseFloat(px[1]);
    return (m ? parseFloat(m[1]) : fallbackRem) * remPx();
  }

  function splitStage() {
    var stage = document.querySelector(".stage");
    if (!stage || !stage.querySelector(":scope > .divider")) return null;
    return stage;
  }

  function columns(stage) {
    var left = stage.querySelector(":scope > .left-pane");
    var panel = stage.querySelector(":scope > .panel");
    return {
      total: stage.clientWidth,
      left: left ? left.getBoundingClientRect().width : 0,
      panel: panel ? panel.getBoundingClientRect().width : 0,
    };
  }

  /* Keep each column at or above its minimum; the side being moved gives way. */
  function clampWidths(stage, left, panel, moving) {
    var total = stage.clientWidth;
    var minLeft = minPx(stage, "--left-min", 14);
    var minSheet = minPx(stage, "--sheet-min", 22);
    var minPanel = minPx(stage, "--panel-min", 16);
    left = Math.max(minLeft, left);
    panel = Math.max(minPanel, panel);
    var spare = total - minSheet;
    if (left + panel > spare) {
      if (moving === "panel") panel = Math.max(minPanel, spare - left);
      else if (moving === "left") left = Math.max(minLeft, spare - panel);
      else {
        /* restoring after the window shrank: share the cut in proportion */
        var over = left + panel - spare;
        var share = left / (left + panel);
        left = Math.max(minLeft, left - over * share);
        panel = Math.max(minPanel, panel - over * (1 - share));
      }
    }
    return { left: left, panel: panel };
  }

  function describeDividers(stage) {
    var c = columns(stage);
    if (!c.total) return;
    var dividers = stage.querySelectorAll(":scope > .divider");
    for (var i = 0; i < dividers.length; i++) {
      var which = dividers[i].getAttribute("data-divider");
      var width = which === "panel" ? c.panel : c.left;
      dividers[i].setAttribute("aria-valuemin", "0");
      dividers[i].setAttribute("aria-valuemax", "100");
      dividers[i].setAttribute("aria-valuenow", String(Math.round((width / c.total) * 100)));
    }
  }

  function applyWidths(stage, left, panel) {
    var total = stage.clientWidth;
    if (!total) return;
    stage.style.setProperty("--split-left", ((left / total) * 100).toFixed(3) + "%");
    stage.style.setProperty("--split-panel", ((panel / total) * 100).toFixed(3) + "%");
    stage.style.setProperty("--split-sheet", "1fr");
    describeDividers(stage);
  }

  function saveWidths(stage) {
    var c = columns(stage);
    if (!c.total) return;
    remember(SPLIT_KEY, { left: c.left / c.total, panel: c.panel / c.total });
  }

  function resetWidths(stage) {
    stage.style.removeProperty("--split-left");
    stage.style.removeProperty("--split-panel");
    stage.style.removeProperty("--split-sheet");
    remember(SPLIT_KEY, null);
    describeDividers(stage);
  }

  function dividerShown(stage) {
    var d = stage.querySelector(":scope > .divider");
    return !!d && isVisible(d);
  }

  function restoreWidths() {
    var stage = splitStage();
    if (!stage || !dividerShown(stage)) return;
    var saved = recall(SPLIT_KEY);
    var ok = saved && typeof saved.left === "number" && typeof saved.panel === "number" &&
             saved.left > 0 && saved.panel > 0 && saved.left + saved.panel < 1;
    if (ok) {
      var total = stage.clientWidth;
      var w = clampWidths(stage, saved.left * total, saved.panel * total, null);
      applyWidths(stage, w.left, w.panel);
    } else {
      describeDividers(stage);
    }
  }

  function moveDivider(stage, which, from, dx) {
    var left = from.left;
    var panel = from.panel;
    if (which === "panel") panel = from.panel - dx;
    else left = from.left + dx;
    var w = clampWidths(stage, left, panel, which === "panel" ? "panel" : "left");
    applyWidths(stage, w.left, w.panel);
  }

  function dividerKey(e) {
    var d = e.target;
    var dx = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
    if (!dx || e.ctrlKey || e.metaKey || e.altKey) return false;
    var stage = d.closest(".stage");
    if (!stage) return false;
    moveDivider(stage, d.getAttribute("data-divider"), columns(stage), dx * STEP * (e.shiftKey ? 4 : 1));
    saveWidths(stage);
    return true;
  }

  document.addEventListener("pointerdown", function (e) {
    var d = e.target.closest && e.target.closest(".stage > .divider");
    if (!d || e.button !== 0) return;
    var stage = d.closest(".stage");
    e.preventDefault();
    d.focus({ preventScroll: true });
    try { d.setPointerCapture(e.pointerId); } catch (err) { /* still works without capture */ }
    drag = { divider: d, stage: stage, x: e.clientX, from: columns(stage), id: e.pointerId };
    d.classList.add("dragging");
    document.body.classList.add("resizing");
  });

  document.addEventListener("pointermove", function (e) {
    if (!drag || e.pointerId !== drag.id) return;
    e.preventDefault();
    moveDivider(drag.stage, drag.divider.getAttribute("data-divider"), drag.from, e.clientX - drag.x);
  });

  function endDrag(e) {
    if (!drag || (e && e.pointerId !== drag.id)) return;
    var d = drag.divider;
    try { d.releasePointerCapture(drag.id); } catch (err) { /* already released */ }
    d.classList.remove("dragging");
    document.body.classList.remove("resizing");
    if (e && e.clientX !== drag.x) saveWidths(drag.stage);
    drag = null;
  }
  document.addEventListener("pointerup", endDrag);
  document.addEventListener("pointercancel", endDrag);

  document.addEventListener("dblclick", function (e) {
    var d = e.target.closest && e.target.closest(".stage > .divider");
    if (!d) return;
    e.preventDefault();
    resetWidths(d.closest(".stage"));
  });

  var resizeQueued = false;
  window.addEventListener("resize", function () {
    if (resizeQueued) return;
    resizeQueued = true;
    window.requestAnimationFrame(function () {
      resizeQueued = false;
      restoreWidths();
    });
  });

  /* -------------------------------------------------------------- tabs */

  var TAB_KEY = "study.tab.";

  function tabButtons(strip) {
    return Array.prototype.slice.call(strip.querySelectorAll(":scope > .tab[data-tab]"));
  }

  function tabUsable(btn) {
    return !btn.disabled && btn.getAttribute("aria-disabled") !== "true";
  }

  function tabMemory(strip) {
    if (strip.getAttribute("data-tabs-remember") === "false") return null;
    var own = strip.getAttribute("data-tabs");
    var kind = own || window.location.pathname.split("/").filter(Boolean)[0] || "home";
    return TAB_KEY + kind;
  }

  function selectTab(strip, name, keep) {
    var buttons = tabButtons(strip);
    var names = {};
    for (var i = 0; i < buttons.length; i++) {
      var b = buttons[i];
      var on = b.getAttribute("data-tab") === name;
      names[b.getAttribute("data-tab")] = true;
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.classList.toggle("active", on);
      b.tabIndex = on ? 0 : -1;
    }
    strip.setAttribute("role", "tablist");
    var scope = strip.closest("[data-tabs-scope]") || strip.parentElement;
    var panels = scope ? scope.querySelectorAll("[data-tab-panel]") : [];
    for (var j = 0; j < panels.length; j++) {
      var own = panels[j].getAttribute("data-tab-panel");
      if (!names[own]) continue; /* another strip's panel */
      panels[j].setAttribute("role", "tabpanel");
      panels[j].hidden = own !== name;
    }
    if (keep) {
      var key = tabMemory(strip);
      if (key) remember(key, name);
    }
  }

  function initTabs(root) {
    var strips = (root || document).querySelectorAll(".tabs");
    if (root && root.matches && root.matches(".tabs")) strips = [root];
    for (var i = 0; i < strips.length; i++) {
      var strip = strips[i];
      var buttons = tabButtons(strip).filter(tabUsable);
      if (!buttons.length) continue;
      var key = tabMemory(strip);
      var saved = key ? recall(key) : null;
      var chosen = null;
      for (var j = 0; j < buttons.length; j++) {
        if (buttons[j].getAttribute("data-tab") === saved) chosen = buttons[j];
      }
      if (!chosen) {
        chosen = buttons.filter(function (b) { return b.getAttribute("aria-selected") === "true"; })[0] || buttons[0];
      }
      selectTab(strip, chosen.getAttribute("data-tab"), false);
    }
  }

  function tabKey(e) {
    var tab = e.target;
    var strip = tab.parentElement;
    var buttons = tabButtons(strip).filter(tabUsable);
    var at = buttons.indexOf(tab);
    if (at === -1) return false;
    var next;
    if (e.key === "ArrowLeft") next = buttons[(at - 1 + buttons.length) % buttons.length];
    else if (e.key === "ArrowRight") next = buttons[(at + 1) % buttons.length];
    else if (e.key === "Home") next = buttons[0];
    else if (e.key === "End") next = buttons[buttons.length - 1];
    else return false;
    selectTab(strip, next.getAttribute("data-tab"), true);
    next.focus();
    return true;
  }

  /* ----------------------------------------------------------- keytips */

  /* Tap Alt and everything on screen that a mouse could press gets a short
     tag of letters; typing a tag presses that thing. A link, button, tab or
     tick box is clicked. A field, a grip or a pane that scrolls takes the
     focus instead, so the next keys type into it, resize it or scroll it.
     Escape, a second tap, a click or anything that moves the page puts the
     tags away. Left Alt only: the right one is AltGr on many keyboards. */

  var TIP_LETTERS = "asdfghjklqwertyuiopzxcvbnm";
  var TIP_PRESSED = "a[href], button, summary, [role=button], [data-tab], [data-key]";
  var TIP_TARGETS = TIP_PRESSED + ", input, textarea, select, [tabindex]:not([tabindex^='-'])";
  var TIP_TICKED = /^(radio|checkbox|submit|button|reset|file|image|color)$/;
  var tips = null;       /* { layer, items: [{ el, box, scrolls, tag, label }], typed } */
  var altAlone = false;  /* left Alt is down and nothing else has happened since */
  var tipHeld = false;   /* the key that finished a tag is still down: its repeats are nobody's */
  var tipsDue = 0;       /* the page is scrolling under the tags: they come back when it rests */

  /* Where a tag can sit: the element's first box that is on screen and not
     under something else. A tick box drawn by its label is found by the label. */
  function tipBox(el) {
    var shown = ((el.type === "radio" || el.type === "checkbox") && el.labels && el.labels[0]) || el;
    var rects = shown.getClientRects();
    for (var i = 0; i < rects.length; i++) {
      var box = {
        left: Math.max(rects[i].left, 0), right: Math.min(rects[i].right, window.innerWidth),
        top: Math.max(rects[i].top, 0), bottom: Math.min(rects[i].bottom, window.innerHeight),
      };
      if (box.right - box.left < 4 || box.bottom - box.top < 4) continue;
      var at = document.elementFromPoint((box.left + box.right) / 2, (box.top + box.bottom) / 2);
      if (at && shown.contains(at)) return box;
    }
    return null;
  }

  function tipTargets() {
    var found = [];
    function take(el, scrolls) {
      if (el.disabled || el.type === "hidden" || el.closest("[hidden], [inert]")) return;
      var box = tipBox(el);
      if (box) found.push({ el: el, box: box, scrolls: scrolls });
    }
    var pressed = document.querySelectorAll(TIP_TARGETS);
    for (var i = 0; i < pressed.length; i++) take(pressed[i], false);
    /* panes with more than a line or two out of sight, so the keyboard can scroll them */
    var all = document.body.querySelectorAll("*");
    for (var j = 0; j < all.length; j++) {
      var el = all[j];
      if (el.scrollHeight - el.clientHeight < 24 || el.matches(TIP_TARGETS)) continue;
      var flow = window.getComputedStyle(el).overflowY;
      if (flow === "auto" || flow === "scroll") take(el, true);
    }
    return found;
  }

  /* As many one-letter tags as the count allows and no tag the start of
     another: a letter is taken out of use as a tag each time it is needed
     as the first letter of longer ones. */
  function tipTags(count) {
    var tags = [""], used = 0;
    while (tags.length - used < count || tags.length === 1) {
      var stem = tags[used++];
      for (var i = 0; i < TIP_LETTERS.length; i++) tags.push(stem + TIP_LETTERS[i]);
    }
    return tags.slice(used, used + count);
  }

  function hideTips() {
    window.clearTimeout(tipsDue);
    tipsDue = 0;
    if (!tips) return false;
    tips.layer.remove();
    tips = null;
    return true;
  }

  function showTips() {
    hideTips();
    var items = tipTargets();
    if (!items.length) return;
    var tags = tipTags(items.length);
    var layer = document.createElement("div");
    layer.className = "keytips";
    layer.setAttribute("aria-hidden", "true");
    for (var i = 0; i < items.length; i++) {
      var item = items[i];
      item.tag = tags[i];
      item.label = document.createElement("span");
      item.label.className = item.scrolls ? "keytip scrolls" : "keytip";
      item.label.textContent = item.tag;
      /* a pane's tag sits in its top right corner, clear of what is in it */
      item.label.style.left = (item.scrolls ? item.box.right - 4 : Math.max(item.box.left - 8, 0)) + "px";
      item.label.style.top = (item.scrolls ? item.box.top + 4 : Math.max(item.box.top - 8, 0)) + "px";
      layer.appendChild(item.label);
    }
    document.body.appendChild(layer);
    tips = { layer: layer, items: items, typed: "" };
  }

  function pressTip(item) {
    var el = item.el;
    if (item.scrolls) {
      if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
      el.setAttribute("data-keytip-pane", "");
      el.focus({ preventScroll: true });
      return;
    }
    var type = (el.getAttribute("type") || "").toLowerCase();
    var ticked = el.tagName === "INPUT" && TIP_TICKED.test(type);
    /* a tick box is ticked and left: holding the focus, it would keep the page's one-letter keys */
    if (type !== "radio" && type !== "checkbox") el.focus();
    if (ticked || el.matches(TIP_PRESSED)) el.click();
  }

  /* The tags that still start with what has been typed stay; a letter that
     starts none is ignored, and a whole tag presses its element. */
  function typeTip(typed) {
    var hit = null, some = false;
    for (var i = 0; i < tips.items.length; i++) {
      if (tips.items[i].tag.indexOf(typed) === 0) { some = true; if (tips.items[i].tag === typed) hit = tips.items[i]; }
    }
    if (!some) return;
    tips.typed = typed;
    for (var j = 0; j < tips.items.length; j++) tips.items[j].label.hidden = tips.items[j].tag.indexOf(typed) !== 0;
    if (hit) { hideTips(); tipHeld = true; pressTip(hit); }
  }

  /* Ahead of every other key handler: while the tags are up, letters are theirs. */
  document.addEventListener("keydown", function (e) {
    if (e.code === "AltLeft" && e.key === "Alt" && !e.ctrlKey && !e.shiftKey && !e.metaKey) {
      e.preventDefault();  /* or the browser's own menu takes the tap */
      if (!e.repeat) altAlone = true;
      return;
    }
    altAlone = false;
    if (tipHeld && e.repeat) { e.preventDefault(); e.stopPropagation(); return; }
    tipHeld = false;
    if (!tips) { hideTips(); return; }
    if (e.key === "Shift" || e.key === "Control" || e.key === "Meta" || e.key === "AltGraph") return;
    var plain = !e.ctrlKey && !e.metaKey && !e.altKey && !e.isComposing;
    var letter = plain && e.key.length === 1 ? e.key.toLowerCase() : "";
    if (e.key === "Escape") hideTips();
    else if (plain && e.key === "Backspace") typeTip(tips.typed.slice(0, -1));
    else if (letter && TIP_LETTERS.indexOf(letter) !== -1) typeTip(tips.typed + letter);
    else { hideTips(); return; }
    e.preventDefault();
    e.stopPropagation();
  }, true);

  document.addEventListener("keyup", function (e) {
    tipHeld = false;
    if (e.code !== "AltLeft") return;
    if (altAlone) {
      e.preventDefault();
      if (!hideTips()) showTips();
    }
    altAlone = false;
  }, true);

  function dropTips() { altAlone = false; hideTips(); }
  window.addEventListener("blur", dropTips);
  window.addEventListener("resize", dropTips);
  document.addEventListener("pointerdown", dropTips, true);
  /* A scroll moves what the tags sit on, and a page is often still gliding
     from the last PageDown when Alt is tapped: the tags are redrawn once it
     has come to rest, and a tap made during the glide still counts. */
  document.addEventListener("scroll", function () {
    if (!tips && !tipsDue) return;
    hideTips();
    tipsDue = window.setTimeout(showTips, 120);
  }, true);
  document.addEventListener("htmx:afterSwap", dropTips);

  /* ------------------------------------------------------------ wiring */

  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "o" || e.key === "O")) {
      e.preventDefault();
      openSwitcher();
      return;
    }
    if (e.key === "Escape") {
      if (closeSwitcher() || closeDrawer()) e.preventDefault();
      return;
    }

    var s = switcher();
    if (s && !s.hidden) {
      var links = switcherLinks();
      if (!links.length) return;
      var at = links.indexOf(document.activeElement);
      if (e.key === "ArrowDown") {
        e.preventDefault();
        links[Math.min(at + 1, links.length - 1)].focus();
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (at <= 0) s.querySelector("input").focus();
        else links[at - 1].focus();
      } else if (e.key === "Enter" && at === -1) {
        e.preventDefault();
        links[0].click();
      }
      return;
    }

    /* a focused divider or tab keeps its arrow keys from the page's buttons */
    if (e.target && e.target.matches) {
      if (e.target.matches(".stage > .divider")) {
        if (dividerKey(e)) e.preventDefault();
        if (e.key.indexOf("Arrow") === 0) return;
      } else if (e.target.matches(".tabs > .tab[data-tab]") && !e.ctrlKey && !e.metaKey && !e.altKey) {
        if (tabKey(e)) { e.preventDefault(); return; }
      }
    }

    if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
    if (isTyping(e.target)) return;
    var target = findKeyTarget(e.key);
    if (target) {
      e.preventDefault();
      target.click();
    }
  });

  document.addEventListener("click", function (e) {
    var opener = e.target.closest("[data-switcher-open]");
    if (opener) { e.preventDefault(); openSwitcher(); return; }

    var tab = e.target.closest(".tabs > .tab[data-tab]");
    if (tab && tabUsable(tab)) {
      e.preventDefault();
      selectTab(tab.parentElement, tab.getAttribute("data-tab"), true);
      return;
    }

    var s = switcher();
    if (s && !s.hidden && e.target === s) { closeSwitcher(); return; }

    var d = drawer();
    if (d && !d.hidden && !d.contains(e.target) && !e.target.closest(".rail [data-drawer]")) {
      closeDrawer();
    }
  });

  document.addEventListener("htmx:beforeRequest", function (e) {
    var elt = e.detail && e.detail.elt;
    if (!elt || !elt.matches || !elt.matches(".rail [data-drawer]")) return;
    var d = drawer();
    if (d && !d.hidden && d.getAttribute("data-mode") === elt.getAttribute("data-drawer")) {
      e.preventDefault();
      closeDrawer();
    }
  });

  document.addEventListener("htmx:afterSwap", function (e) {
    var target = e.detail && e.detail.target;
    renderMath(target && target.isConnected ? target : document);
    renderMath(document);
    if (target && target.id === "drawer") {
      var elt = e.detail.requestConfig && e.detail.requestConfig.elt;
      openDrawer((elt && elt.getAttribute && elt.getAttribute("data-drawer")) || "library");
    }
    initTabs(target && target.isConnected ? target : document);
    restoreWidths();
    tick();
  });

  function start() {
    renderMath(document);
    initTabs(document);
    restoreWidths();
    tick();
    window.setInterval(tick, 1000);
  }

  /* KaTeX is deferred like this script and runs first, but be safe about it. */
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
  window.addEventListener("load", function () { renderMath(document); });
})();
