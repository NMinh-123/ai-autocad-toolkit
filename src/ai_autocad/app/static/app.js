// Giao diện chat. Gọi Python qua window.pywebview.api.*; Python đẩy sự kiện về qua window.aicad.onEvent(ev).
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var api = null, busy = false, turn = null, cards = {};

  var TOOL_NAMES = {
    acad_status: "Kiểm tra CAD", acad_run_lisp: "Chạy LISP", acad_undo_last: "Hoàn tác bước AI",
    acad_list_entities: "Đọc bản vẽ", acad_pick_point: "Chờ bạn chọn điểm", acad_screenshot: "Chụp màn hình CAD",
    acad_draw_plan: "Vẽ mặt bằng", acad_get_vars: "Đọc biến hệ thống", acad_ui_click: "Click giao diện",
    acad_ui_type: "Gõ phím"
  };

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function scroll() { var l = $("log"); l.scrollTop = l.scrollHeight; }
  function hideEmpty() { var e = $("empty"); if (e) e.hidden = true; }
  function setStatus(t) { $("status").textContent = t; }

  function setBusy(b) {
    busy = b;
    var s = $("send");
    s.textContent = b ? "Dừng" : "Gửi";
    s.classList.toggle("danger", b);
    s.classList.toggle("primary", !b);
    $("cadSel").disabled = b; $("cadRefresh").disabled = b; $("newChat").disabled = b;
    if (!b) setStatus("Sẵn sàng");
  }

  function addUser(text) {
    hideEmpty();
    var m = el("div", "msg user");
    m.appendChild(el("div", "bubble", text));
    $("log").appendChild(m);
    scroll();
  }
  function ensureTurn() {
    if (!turn) {
      turn = el("div", "msg ai");
      turn.appendChild(el("div", "steps"));
      $("log").appendChild(turn);
    }
    return turn;
  }
  function addNote(text, cls) {
    hideEmpty();
    var m = el("div", "msg note " + (cls || ""), text);
    $("log").appendChild(m); scroll();
  }

  function summarizeInput(name, inp) {
    if (name === "acad_run_lisp") return inp.code || "";
    if (name === "acad_pick_point") return inp.prompt || "";
    var keys = Object.keys(inp || {});
    return keys.length ? JSON.stringify(inp, null, 2) : "";
  }

  var handlers = {
    start: function () { setBusy(true); setStatus("AI đang làm việc…"); ensureTurn(); },
    text: function (ev) {
      var s = el("div", "thought md"); s.innerHTML = window.renderMarkdown(ev.text);
      ensureTurn().querySelector(".steps").appendChild(s); scroll();
    },
    tool: function (ev) {
      var d = el("details", "tool running");
      var sum = el("summary");
      sum.appendChild(el("span", "tstate"));
      sum.appendChild(el("span", "tname", TOOL_NAMES[ev.name] || ev.name));
      sum.appendChild(el("span", "tid", ev.name));
      d.appendChild(sum);
      var inp = summarizeInput(ev.name, ev.input);
      if (inp) d.appendChild(el("pre", "tin", inp));
      ensureTurn().querySelector(".steps").appendChild(d);
      cards[ev.id] = d;
      setStatus((TOOL_NAMES[ev.name] || ev.name) + "…");
      if (ev.name === "acad_pick_point") { d.open = true; setStatus("Chuyển sang CAD và chọn điểm"); }
      scroll();
    },
    tool_done: function (ev) {
      var d = cards[ev.id]; if (!d) return;
      d.classList.remove("running"); d.classList.add(ev.is_error ? "err" : "ok");
      var r = String(ev.result || "");
      if (r.length > 2000) r = r.slice(0, 2000) + "\n…";
      if (r) d.appendChild(el("pre", "tout", r));
      if (ev.is_error) d.open = true;
      setStatus("AI đang làm việc…");
    },
    usage: function (ev) {
      var t = ev.total || {};
      var tin = (t.input_tokens || 0) + (t.cache_read_input_tokens || 0) + (t.cache_creation_input_tokens || 0);
      $("usage").textContent = "token: " + fmt(tin) + " vào · " + fmt(t.output_tokens || 0) + " ra";
    },
    answer: function (ev) {
      var a = el("div", "answer md"); a.innerHTML = window.renderMarkdown(ev.text);
      if (/⚠ \[Hệ thống\]/.test(ev.text)) a.classList.add("warn");
      ensureTurn().appendChild(a); scroll();
    },
    error: function (ev) {
      var a = el("div", "answer error", ev.text); ensureTurn().appendChild(a); scroll();
      if (/khoá API|Khoá API/.test(ev.text)) openKey();
    },
    idle: function () { turn = null; setBusy(false); }
  };

  function fmt(n) { return n >= 1000 ? (n / 1000).toFixed(1).replace(".0", "") + "k" : String(n); }

  function onEvent(ev) {
    try { (handlers[ev.type] || function () {})(ev); } catch (e) { console.error(e); }
  }

  async function send() {
    if (busy) { await api.stop(); setStatus("Đang dừng sau bước hiện tại…"); return; }
    var t = $("input").value.trim();
    if (!t) return;
    var st = await api.state();
    if (!st.has_key) { openKey(); return; }
    var r = await api.send(t);
    if (!r.ok) { addNote(r.error, "error"); return; }
    addUser(t);
    $("input").value = ""; autosize();
  }

  async function refreshCads() {
    var sel = $("cadSel");
    sel.innerHTML = ""; sel.appendChild(el("option", null, "Đang dò CAD…"));
    $("cadDot").className = "dot";
    var r = await api.list_cads();
    sel.innerHTML = "";
    if (!r.ok || !r.cads.length) {
      sel.appendChild(el("option", null, r.ok ? "Không thấy CAD nào đang mở" : "Lỗi: " + r.error));
      $("cadDot").className = "dot bad";
      return;
    }
    var cur = (await api.state()).progid;
    r.cads.forEach(function (c) {
      var o = el("option", null, c.name + (c.doc ? " — " + c.doc : ""));
      o.value = c.progid; if (c.progid === cur) o.selected = true;
      sel.appendChild(o);
    });
    await selectCad(sel.value);
  }
  async function selectCad(progid) {
    var r = await api.select_cad(progid);
    $("cadDot").className = "dot " + (r.ok ? "good" : "bad");
    $("cadDot").title = r.ok ? "Đã kết nối" : r.error;
    if (!r.ok) addNote("Không kết nối được CAD: " + r.error, "error");
  }

  async function openKey() {
    var st = await api.state();
    $("keySrc").textContent = st.key_source ? "Đang dùng khoá từ: " + st.key_source + "." : "Chưa có khoá.";
    $("keyMsg").textContent = ""; $("keyIn").value = "";
    $("keyDlg").showModal(); $("keyIn").focus();
  }

  function autosize() { var t = $("input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 200) + "px"; }

  async function boot(a) {
    api = a;
    var st = await api.state();
    $("demo").hidden = !st.demo;
    $("send").addEventListener("click", send);
    $("input").addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
    $("input").addEventListener("input", autosize);
    $("cadRefresh").addEventListener("click", refreshCads);
    $("cadSel").addEventListener("change", function () { selectCad(this.value); });
    $("settings").addEventListener("click", openKey);
    $("newChat").addEventListener("click", async function () {
      var r = await api.reset();
      if (!r.ok) { addNote(r.error, "error"); return; }
      Array.prototype.slice.call($("log").querySelectorAll(".msg")).forEach(function (m) { m.remove(); });
      $("empty").hidden = false; cards = {};
    });
    Array.prototype.forEach.call(document.querySelectorAll(".ex"), function (b) {
      b.addEventListener("click", function () { $("input").value = b.textContent; autosize(); $("input").focus(); });
    });
    $("keyCancel").addEventListener("click", function () { $("keyDlg").close(); });
    $("keyForget").addEventListener("click", async function () {
      await api.forget_key(); $("keyMsg").textContent = "Đã xoá khoá."; $("keySrc").textContent = "Chưa có khoá.";
    });
    $("keyForm").addEventListener("submit", async function (e) {
      e.preventDefault();
      var r = await api.set_key($("keyIn").value, $("keyRemember").checked);
      $("keyIn").value = "";
      if (!r.ok) { $("keyMsg").textContent = r.error; return; }
      $("keyDlg").close(); addNote(r.message);
    });
    setBusy(st.busy);
    refreshCads();
    if (!st.has_key) openKey();
    $("input").focus();
  }

  window.aicad = { onEvent: onEvent, boot: boot };
  if (window.pywebview && window.pywebview.api) boot(window.pywebview.api);
  else window.addEventListener("pywebviewready", function () { boot(window.pywebview.api); });
})();
