// Giao diện chat. Gọi Python qua window.pywebview.api.*; Python đẩy sự kiện về qua window.aicad.onEvent(ev).
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var api = null, busy = false, turn = null, cards = {}, approvals = {}, updateUrl = null;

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
  function hideEmpty() { $("empty").hidden = true; }
  function setStatus(t) { $("status").textContent = t; }
  function fmt(n) { return n >= 1000 ? (n / 1000).toFixed(1).replace(".0", "") + "k" : String(n); }
  function money(x) { return "$" + (x || 0).toFixed(x >= 1 ? 2 : 3); }

  function setBusy(b) {
    busy = b;
    var s = $("send");
    s.textContent = b ? "Dừng" : "Gửi";
    s.classList.toggle("danger", b);
    s.classList.toggle("primary", !b);
    ["cadSel", "cadRefresh", "newChat", "undoBtn", "histBtn"].forEach(function (id) { $(id).disabled = b; });
    if (!b) setStatus("Sẵn sàng");
  }

  function clearLog() {
    Array.prototype.slice.call($("log").querySelectorAll(".msg")).forEach(function (m) { m.remove(); });
    $("empty").hidden = false; cards = {}; approvals = {}; turn = null;
  }
  function addUser(text) {
    hideEmpty(); turn = null;
    var m = el("div", "msg user");
    m.appendChild(el("div", "bubble", text));
    $("log").appendChild(m); scroll();
  }
  function ensureTurn() {
    if (!turn) {
      hideEmpty();
      turn = el("div", "msg ai");
      turn.appendChild(el("div", "steps"));
      $("log").appendChild(turn);
    }
    return turn;
  }
  function addNote(text, level) {
    hideEmpty();
    $("log").appendChild(el("div", "msg note " + (level || ""), text)); scroll();
  }
  function summarizeInput(name, inp) {
    if (name === "acad_run_lisp") return inp.code || "";
    if (name === "acad_pick_point") return inp.prompt || "";
    return Object.keys(inp || {}).length ? JSON.stringify(inp, null, 2) : "";
  }

  // Vẽ một sự kiện (dùng chung cho sự kiện trực tiếp và khi mở lại hội thoại từ lịch sử)
  var render = {
    user: function (ev) { addUser(ev.text); },
    text: function (ev) {
      var s = el("div", "thought md"); s.innerHTML = window.renderMarkdown(ev.text);
      ensureTurn().querySelector(".steps").appendChild(s);
    },
    tool: function (ev, live) {
      var d = el("details", "tool" + (live ? " running" : ""));
      var sum = el("summary");
      sum.appendChild(el("span", "tstate"));
      sum.appendChild(el("span", "tname", TOOL_NAMES[ev.name] || ev.name));
      sum.appendChild(el("span", "tid", ev.name));
      d.appendChild(sum);
      var inp = summarizeInput(ev.name, ev.input);
      if (inp) d.appendChild(el("pre", "tin", inp));
      ensureTurn().querySelector(".steps").appendChild(d);
      cards[ev.id] = d;
      if (live) {
        setStatus((TOOL_NAMES[ev.name] || ev.name) + "…");
        if (ev.name === "acad_pick_point") { d.open = true; setStatus("Chuyển sang CAD và chọn điểm"); }
      }
    },
    tool_done: function (ev) {
      var d = cards[ev.id]; if (!d) return;
      d.classList.remove("running"); d.classList.add(ev.is_error ? "err" : "ok");
      var r = String(ev.result || "");
      if (r.length > 2000) r = r.slice(0, 2000) + "\n…";
      if (r) d.appendChild(el("pre", "tout", r));
      if (ev.is_error) d.open = true;
    },
    approval: function (ev) {
      var c = approvals[ev.id];
      if (!c) { c = approvalCard(ev, false); }
      c.classList.add(ev.ok ? "yes" : "no");
      var b = c.querySelector(".abtns"); if (b) b.remove();
      c.appendChild(el("div", "aresult", ev.ok ? "✓ Bạn đã cho phép." : "✗ Đã từ chối (hoặc hết giờ chờ)."));
    },
    answer: function (ev) {
      var a = el("div", "answer md"); a.innerHTML = window.renderMarkdown(ev.text);
      ensureTurn().appendChild(a);
    },
    error: function (ev) { ensureTurn().appendChild(el("div", "answer error", ev.text)); },
    injection: function (ev) {
      var b = el("div", "banner danger inj");
      b.appendChild(el("strong", null, "⚠ Bản vẽ chứa chữ trông như lời dặn nhắm vào AI. AI không làm theo."));
      var ul = el("ul");
      (ev.items || []).forEach(function (f) {
        ul.appendChild(el("li", null, "handle " + f.handle + ", layer " + f.layer + ": “" + f.text + "”"));
      });
      b.appendChild(ul);
      b.appendChild(el("div", "muted", "Hãy kiểm tra nguồn gốc file trước khi dùng tiếp."));
      ensureTurn().appendChild(b);
    },
    note: function (ev) { addNote(ev.text, ev.level); }
  };

  function approvalCard(ev, live) {
    var c = el("div", "approve");
    c.appendChild(el("div", "atitle", "Cần bạn duyệt"));
    c.appendChild(el("pre", "aq", ev.question));
    if (live) {
      var row = el("div", "abtns");
      var yes = el("button", "danger small", "Cho phép"), no = el("button", "ghost small", "Từ chối");
      yes.addEventListener("click", function () { api.answer_approval(ev.id, true); row.remove(); });
      no.addEventListener("click", function () { api.answer_approval(ev.id, false); row.remove(); });
      row.appendChild(no); row.appendChild(yes); c.appendChild(row);
      setTimeout(function () { no.focus(); }, 0);
    }
    ensureTurn().querySelector(".steps").appendChild(c);
    approvals[ev.id] = c;
    return c;
  }

  // Sự kiện trực tiếp từ Python
  var live = {
    start: function () { setBusy(true); setStatus("AI đang làm việc…"); ensureTurn(); },
    tool: function (ev) { render.tool(ev, true); },
    tool_done: function (ev) { render.tool_done(ev); setStatus("AI đang làm việc…"); },
    approve: function (ev) { approvalCard(ev, true); setStatus("Chờ bạn duyệt"); },
    usage: function (ev) { showUsage(ev.total || {}, ev.cost, ev.cost_cap); },
    error: function (ev) {
      render.error(ev);
      if (/khoá API|Khoá API/.test(ev.text)) openSettings();
    },
    idle: function (ev) { turn = null; setBusy(false); if (ev && ev.cost != null) showCost(ev.cost); },
    update: function (ev) {
      updateUrl = ev.url;
      $("updateText").textContent = "Có phiên bản mới " + ev.latest + " (đang dùng " + ev.current + ").";
      $("updateBar").hidden = false;
    }
  };

  var capNow = 0;
  function showUsage(t, cost, cap) {
    var tin = (t.input_tokens || 0) + (t.cache_read_input_tokens || 0) + (t.cache_creation_input_tokens || 0);
    if (cap != null) capNow = cap;
    var hit = tin ? Math.round(100 * (t.cache_read_input_tokens || 0) / tin) : 0;
    $("usage").textContent = "token: " + fmt(tin) + " vào (cache " + hit + "%) · " + fmt(t.output_tokens || 0) + " ra · ≈ " + money(cost) +
      (capNow > 0 ? " / trần " + money(capNow) : "");
  }
  function showCost(cost) {
    var u = $("usage").textContent;
    if (!u) $("usage").textContent = "≈ " + money(cost) + (capNow > 0 ? " / trần " + money(capNow) : "");
  }

  function onEvent(ev) {
    try {
      var f = live[ev.type] || render[ev.type];
      if (f) f(ev, true);
      scroll();
    } catch (e) { console.error(e); }
  }

  async function send() {
    if (busy) { await api.stop(); setStatus("Đang dừng sau bước hiện tại…"); return; }
    var t = $("input").value.trim();
    if (!t) return;
    var st = await api.state();
    if (!st.has_key) { openSettings(); return; }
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
    var st = r.ok && r.status || {};
    $("trustBar").hidden = st.jobs_trusted !== false;
    if (st.jobs_dir) $("jobsDir").textContent = st.jobs_dir;
  }

  // ---- lịch sử
  async function openHistory() {
    var h = $("hist");
    if (!h.hidden) { h.hidden = true; return; }
    var r = await api.list_history();
    var ul = $("histList"); ul.innerHTML = "";
    $("histEmpty").hidden = !!(r.items && r.items.length);
    (r.items || []).forEach(function (it) {
      var li = el("li");
      var open = el("button", "hitem");
      open.appendChild(el("span", "htitle", it.title));
      open.appendChild(el("span", "hmeta", new Date(it.updated * 1000).toLocaleString("vi-VN") + " · ≈ " + money(it.cost)));
      open.addEventListener("click", function () { loadConv(it.id); });
      var del = el("button", "icon small hdel", "✕"); del.title = "Xoá hội thoại"; del.setAttribute("aria-label", "Xoá hội thoại");
      del.addEventListener("click", async function (e) {
        e.stopPropagation();
        if (!confirm("Xoá vĩnh viễn hội thoại “" + it.title + "”?")) return;
        await api.delete_history(it.id); li.remove();
      });
      li.appendChild(open); li.appendChild(del); ul.appendChild(li);
    });
    h.hidden = false;
  }
  async function loadConv(id) {
    var r = await api.load_history(id);
    if (!r.ok) { addNote(r.error, "error"); return; }
    clearLog();
    r.events.forEach(function (ev) { var f = render[ev.type]; if (f) f(ev, false); });
    turn = null;
    $("usage").textContent = "≈ " + money(r.cost) + " (đã dùng)";
    if (r.warning) addNote("Xem lại được, nhưng muốn chat tiếp cần khoá API: " + r.warning, "warn");
    $("hist").hidden = true; scroll();
  }

  // ---- cài đặt
  async function openSettings() {
    var st = await api.state(), s = await api.get_settings();
    $("keySrc").textContent = st.key_source ? "Đang dùng khoá từ: " + st.key_source + "." : "Chưa có khoá.";
    $("keyIn").value = ""; $("setMsg").textContent = "";
    var sel = $("modelSel"); sel.innerHTML = "";
    (s.models || []).forEach(function (m) {
      var p = s.prices[m], o = el("option", null, m + "  ($" + p.input + " / $" + p.output + " mỗi 1M token)");
      o.value = m; if (m === st.model) o.selected = true; sel.appendChild(o);
    });
    $("capIn").value = (s.settings && s.settings.cost_cap_usd != null) ? s.settings.cost_cap_usd : 0;
    $("updIn").checked = !(s.settings && s.settings.check_updates === false);
    $("ccCmd").textContent = s.claude_code_command;
    $("cdInstall").title = "Ghi vào " + s.claude_desktop_config;
    $("setDlg").showModal();
    if (!st.has_key) $("keyIn").focus();
  }

  function autosize() { var t = $("input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 200) + "px"; }

  async function boot(a) {
    api = a;
    var st = await api.state();
    $("demo").hidden = !st.demo;
    capNow = st.cost_cap || 0;
    $("send").addEventListener("click", send);
    $("input").addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
    $("input").addEventListener("input", autosize);
    $("cadRefresh").addEventListener("click", refreshCads);
    $("cadSel").addEventListener("change", function () { selectCad(this.value); });
    $("settings").addEventListener("click", openSettings);
    $("histBtn").addEventListener("click", openHistory);
    $("histClose").addEventListener("click", function () { $("hist").hidden = true; });
    $("undoBtn").addEventListener("click", async function () {
      var r = await api.undo();
      addNote(r.ok ? r.message : r.error, r.ok ? "" : "warn");
    });
    $("newChat").addEventListener("click", async function () {
      var r = await api.reset();
      if (!r.ok) { addNote(r.error, "error"); return; }
      clearLog(); $("usage").textContent = "";
    });
    $("trustBtn").addEventListener("click", async function () {
      if (!confirm("Thêm thư mục job vào Trusted Locations (TRUSTEDPATHS) của CAD?\n" + $("jobsDir").textContent +
                   "\n\nAutoCAD sẽ cho chạy file LISP trong thư mục này mà không hỏi. Chỉ ứng dụng này ghi vào đó.")) return;
      var r = await api.trust_jobs();
      if (r.ok) { $("trustBar").hidden = true; addNote("Đã thêm " + (r.jobs_dir || "") + " vào Trusted Locations."); }
      else addNote("Không thêm được: " + r.error, "error");
    });
    $("updateClose").addEventListener("click", function () { $("updateBar").hidden = true; });
    $("updateOpen").addEventListener("click", function () { if (updateUrl) api.open_url(updateUrl); });
    Array.prototype.forEach.call(document.querySelectorAll(".ex"), function (b) {
      b.addEventListener("click", function () { $("input").value = b.textContent; autosize(); $("input").focus(); });
    });
    $("setCancel").addEventListener("click", function () { $("setDlg").close(); });
    $("keyForget").addEventListener("click", async function () {
      await api.forget_key(); $("setMsg").textContent = "Đã xoá khoá."; $("keySrc").textContent = "Chưa có khoá.";
    });
    $("cdInstall").addEventListener("click", async function () {
      if (!confirm("Thêm MCP server ai-autocad vào cấu hình Claude Desktop?\n(File cũ được sao lưu trước khi sửa.)")) return;
      var r = await api.install_claude_desktop();
      $("setMsg").textContent = r.ok ? r.message + " File: " + r.path : "Lỗi: " + r.error;
    });
    $("setForm").addEventListener("submit", async function (e) {
      e.preventDefault();
      var msgs = [];
      var key = $("keyIn").value; $("keyIn").value = "";
      if (key.trim()) {
        var k = await api.set_key(key, $("keyRemember").checked);
        if (!k.ok) { $("setMsg").textContent = k.error; return; }
        msgs.push(k.message);
      }
      var r = await api.update_settings({ model: $("modelSel").value, cost_cap_usd: parseFloat($("capIn").value || "0"),
                                          check_updates: $("updIn").checked });
      if (!r.ok) { $("setMsg").textContent = r.error; return; }
      capNow = r.settings.cost_cap_usd;
      $("setDlg").close();
      msgs.push("Đã lưu cài đặt (model " + r.settings.model + ", trần " + money(capNow) + ").");
      addNote(msgs.join(" "));
    });
    setBusy(st.busy);
    refreshCads();
    if (!st.has_key) openSettings();
    $("input").focus();
  }

  window.aicad = { onEvent: onEvent, boot: boot };
  if (window.pywebview && window.pywebview.api) boot(window.pywebview.api);
  else window.addEventListener("pywebviewready", function () { boot(window.pywebview.api); });
})();
