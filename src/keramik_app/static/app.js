/*
 * Keramik kiosk frontend.
 * Target: iPad 4 / iOS 10 Safari -> plain ES5, XMLHttpRequest, no modules, no build step.
 */
(function () {
  "use strict";

  var MODAL_TIMEOUT_MS = 60000; // auto-close dialogs if nobody touches them
  // true only for a keyboard-emulating USB/BT reader; with a PicoW (MQTT) reader focusing
  // the field would just pop up the on-screen keyboard over the dialog.
  var RFID_AUTOFOCUS = false;

  var state = {
    scale: { connected: false, net: null, stable: false },
    wheels: [],
    modal: null // { mode: "lock"|"auth"|"session"|"purchase"|"result", wheel: {...}, rfid: "..." }
  };

  function $(id) { return document.getElementById(id); }

  // ------------------------------------------------------------------ helpers
  function api(method, url, body, cb) {
    var xhr = new XMLHttpRequest();
    xhr.open(method, url, true);
    xhr.setRequestHeader("Content-Type", "application/json");
    xhr.timeout = 10000;
    xhr.onload = function () {
      var data = null;
      try { data = JSON.parse(xhr.responseText); } catch (e) { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        cb(null, data);
      } else {
        var msg = data && data.detail ? data.detail : "Fehler " + xhr.status;
        if (typeof msg !== "string") { msg = "Ungültige Eingabe"; }
        cb(msg, data);
      }
    };
    xhr.onerror = xhr.ontimeout = function () { cb("Server nicht erreichbar", null); };
    xhr.send(body ? JSON.stringify(body) : null);
  }

  function pad(n) { return n < 10 ? "0" + n : "" + n; }
  function fmtTime(ms) { var d = new Date(ms); return pad(d.getHours()) + ":" + pad(d.getMinutes()); }
  function fmtGrams(g) { return g === null || g === undefined ? "----" : Math.round(g).toString(); }

  var toastTimer = null;
  function toast(text, isError) {
    var el = $("toast");
    el.textContent = text;
    el.className = "toast" + (isError ? " error" : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.className = "toast hidden"; }, 3000);
  }

  // -------------------------------------------------------------------- scale
  function renderScale() {
    var s = state.scale;
    $("weight").textContent = s.connected ? fmtGrams(s.net) : "----";
    $("scale-display").className = "scale-display" + (!s.connected ? " offline" : (s.stable ? "" : " unstable"));
    $("scale-dot").className = "status-dot " + (s.connected ? "online" : "offline");
    $("scale-status").textContent = s.connected ? "Waage verbunden" : "Waage offline";
    var badge = $("scale-stable");
    if (!s.connected) { badge.textContent = "offline"; badge.className = "status-badge offline"; }
    else if (s.stable) { badge.textContent = "stabil"; badge.className = "status-badge online"; }
    else { badge.textContent = "wiegt …"; badge.className = "status-badge unknown"; }
    $("scale-tare").textContent = s.tare ? fmtGrams(s.tare) : "0";
    $("scale-gross").textContent = s.connected ? fmtGrams(s.gross) : "–";
    $("tare-btn").disabled = !s.connected;
    if (state.modal && (state.modal.mode === "session" || state.modal.mode === "purchase")) {
      $("modal-weight-value").textContent = s.connected ? fmtGrams(s.net) : "----";
    }
    renderClayHint();
  }

  // ----------------------------------------------------------- clay purchase
  // Weigh clay, tap card -> booked onto the member's GroundControl Laufzettel.
  function clayState() {
    var s = state.scale;
    if (!s.connected || s.net === null || s.net === undefined) { return "offline"; }
    if (s.armed === false) { return "booked"; }
    if (s.net < (s.min_g || 5)) { return "empty"; }
    return s.stable ? "ready" : "settling";
  }

  function renderClayHint() {
    var el = $("clay-hint");
    var texts = {
      offline: ["Waage offline", ""],
      booked: ["Gebucht ✓ – bitte Ton von der Waage nehmen", "wait"],
      empty: ["Ton auflegen und Karte an den Reader halten", ""],
      settling: ["Warte auf stabiles Gewicht …", "wait"],
      ready: ["Jetzt Karte an den Reader halten", "ready"]
    };
    var t = texts[clayState()];
    el.textContent = t[0];
    el.className = "clay-hint" + (t[1] ? " " + t[1] : "");
    $("clay-btn").disabled = clayState() !== "ready";
  }

  function fmtEuro(v) { return v === null || v === undefined ? "" : v.toFixed(2).replace(".", ",") + " €"; }

  function purchaseClay(token) {
    var inDialog = state.modal && state.modal.mode === "purchase";
    api("POST", "/api/clay/purchase", { rfid: token }, function (err, res) {
      if (err) {
        if (inDialog && state.modal && state.modal.mode === "purchase") {
          modalError(err); $("rfid-input").value = "";
        } else { toast(err, true); }
        return;
      }
      var lines = [fmtGrams(res.grams) + " g Ton"];
      var title = "Ton gebucht";
      if (res.status === "booked") {
        lines.push("Laufzettel #" + res.laufzettel_id + (res.owner_name ? " · " + res.owner_name : ""));
        if (res.price !== null) { lines.push(fmtEuro(res.price)); }
      } else if (res.status === "queued") {
        title = "Ton gespeichert";
        lines.push("Wird an GroundControl übertragen, sobald es erreichbar ist" + (res.detail ? " (" + res.detail + ")" : ""));
      } else {
        title = "Ton gespeichert";
        lines.push("Nur lokal gespeichert (GroundControl nicht eingerichtet)");
      }
      state.modal = { mode: "result" };
      showModal(title, lines.join(" · "), { buttons: [cancelButton("OK")] });
      clearTimeout(modalTimer);
      modalTimer = setTimeout(closeModal, 6000);
    });
  }

  $("clay-btn").addEventListener("click", function () {
    state.modal = { mode: "purchase" };
    showModal("Ton kaufen", "Halte deine Karte an den Reader, um das Gewicht auf deinen Laufzettel zu buchen.",
      { rfid: true, weight: true, buttons: [cancelButton()] });
    renderScale();
  });

  $("tare-btn").addEventListener("click", function () {
    api("POST", "/api/scale/tare", null, function (err) {
      if (err) { toast(err, true); }
    });
  });

  // ------------------------------------------------------------------- wheels
  function renderWheels() {
    var grid = $("wheel-grid");
    grid.innerHTML = "";
    var row = null;
    var free = 0;
    state.wheels.forEach(function (w, i) {
      if (!w.in_use) { free++; }
      if (i % 3 === 0) {
        row = document.createElement("div");
        row.className = "wheel-row";
        grid.appendChild(row);
      }
      var el = document.createElement("div");
      el.className = "wheel" + (w.in_use ? " in-use" : "");
      el.innerHTML =
        '<div class="wheel-label">Scheibe</div>' +
        '<div class="wheel-no">' + w.id + "</div>" +
        '<span class="status-badge ' + (w.in_use ? "offline" : "online") + '">' +
        (w.in_use ? "Belegt" : "Frei") + "</span>" +
        '<div class="wheel-meta">' + (w.in_use ? "seit " + fmtTime(w.since) : "&nbsp;") + "</div>";
      el.addEventListener("click", function () { openWheel(w); });
      row.appendChild(el);
    });
    var summary = $("wheels-summary");
    summary.textContent = free + " von " + state.wheels.length + " frei";
    summary.className = "status-badge " + (free > 0 ? "online" : "offline");
  }

  function findWheel(id) {
    for (var i = 0; i < state.wheels.length; i++) {
      if (state.wheels[i].id === id) { return state.wheels[i]; }
    }
    return null;
  }

  // -------------------------------------------------------------------- modal
  var modalTimer = null;
  function touchModal() {
    clearTimeout(modalTimer);
    modalTimer = setTimeout(closeModal, MODAL_TIMEOUT_MS);
  }

  function button(label, cls, onClick) {
    var b = document.createElement("button");
    b.className = "btn " + cls;
    b.textContent = label;
    b.addEventListener("click", function () { touchModal(); onClick(b); });
    return b;
  }

  function showModal(title, text, opts) {
    $("modal-title").textContent = title;
    $("modal-text").textContent = text;
    modalError(null);
    $("modal-weight").className = "modal-weight" + (opts.weight ? "" : " hidden");
    var actions = $("modal-actions");
    actions.innerHTML = "";
    (opts.buttons || []).forEach(function (b) { actions.appendChild(b); });
    $("modal").className = "modal-overlay";
    var input = $("rfid-input");
    if (opts.rfid) {
      $("scan-area").className = "scan-area";
      input.value = "";
      if (RFID_AUTOFOCUS) { input.focus(); } // must happen inside the tap handler on iOS
    } else {
      $("scan-area").className = "scan-area hidden";
      input.blur();
    }
    touchModal();
  }

  function closeModal() {
    clearTimeout(modalTimer);
    state.modal = null;
    $("rfid-input").blur();
    $("modal").className = "modal-overlay hidden";
  }

  function modalError(msg) {
    var el = $("modal-error");
    el.textContent = msg || "";
    el.className = "modal-error" + (msg ? "" : " hidden");
  }

  function cancelButton(label) { return button(label || "Abbrechen", "btn-ghost", closeModal); }

  function openWheel(w) {
    if (!w.in_use) {
      state.modal = { mode: "lock", wheel: w };
      showModal(w.name + " belegen", "Melde dich mit deiner Karte an, um die Scheibe zu reservieren.",
        { rfid: true, buttons: [cancelButton()] });
    } else {
      state.modal = { mode: "auth", wheel: w };
      showModal(w.name + " – belegt", "Belegt seit " + fmtTime(w.since) +
        ". Zum Ton buchen oder Freigeben mit der Karte anmelden.",
        { rfid: true, buttons: [cancelButton()] });
    }
  }

  function showSession(w, rfid, info) {
    state.modal = { mode: "session", wheel: w, rfid: rfid };
    var text = "Belegt seit " + fmtTime(info.since) + " · Ton gebucht: " + fmtGrams(info.clay_g) + " g";
    showModal(w.name, text, {
      weight: true,
      buttons: [
        button("Ton abwiegen & buchen", "btn-primary", function () { bookClay("initial"); }),
        button("Restton zurückbuchen", "btn-secondary", function () { bookClay("return"); }),
        button("Scheibe freigeben", "btn-danger", releaseWheel),
        cancelButton("Schließen")
      ]
    });
    renderScale();
  }

  function onRfid(token) {
    var m = state.modal;
    if (!token) { return; }
    // No dialog open (or just a purchase result): a tap buys the clay on the scale.
    if (!m || m.mode === "result") {
      var cs = clayState();
      if (cs === "ready") { purchaseClay(token); }
      else if (cs === "settling") { toast("Gewicht noch nicht stabil – bitte kurz warten", true); }
      else if (cs === "booked") { toast("Schon gebucht – bitte erst die Waage leeren", true); }
      else if (cs === "empty") { toast("Zum Ton kaufen erst Ton auf die Waage legen", true); }
      return;
    }
    if (m.mode === "session") { return; }
    touchModal();
    if (m.mode === "purchase") { purchaseClay(token); return; }
    var w = m.wheel;
    if (m.mode === "lock") {
      api("POST", "/api/wheels/" + w.id + "/lock", { rfid: token }, function (err) {
        if (err) { modalError(err); $("rfid-input").value = ""; return; }
        closeModal();
        toast(w.name + " ist jetzt für dich reserviert");
      });
    } else if (m.mode === "auth") {
      api("POST", "/api/wheels/" + w.id + "/verify", { rfid: token }, function (err, info) {
        if (err) { modalError(err); $("rfid-input").value = ""; return; }
        showSession(w, token, info);
      });
    }
  }

  function bookClay(kind) {
    var m = state.modal;
    api("POST", "/api/wheels/" + m.wheel.id + "/clay", { rfid: m.rfid, kind: kind }, function (err, res) {
      if (err) { modalError(err); return; }
      toast((kind === "initial" ? "Gebucht: " : "Zurückgebucht: ") + Math.abs(Math.round(res.grams)) + " g");
      api("POST", "/api/wheels/" + m.wheel.id + "/verify", { rfid: m.rfid }, function (err2, info) {
        if (!err2 && state.modal === m) { showSession(m.wheel, m.rfid, info); }
      });
    });
  }

  function releaseWheel() {
    var m = state.modal;
    api("POST", "/api/wheels/" + m.wheel.id + "/release", { rfid: m.rfid }, function (err) {
      if (err) { modalError(err); return; }
      closeModal();
      toast(m.wheel.name + " ist wieder frei");
    });
  }

  $("rfid-form").addEventListener("submit", function (e) {
    e.preventDefault();
    onRfid($("rfid-input").value.replace(/^\s+|\s+$/g, ""));
  });
  $("modal").addEventListener("click", function (e) {
    if (e.target === $("modal")) { closeModal(); } // tap on backdrop
  });

  // --------------------------------------------------------------- websocket
  var ws = null;
  var pingTimer = null;

  function connect() {
    var proto = location.protocol === "https:" ? "wss://" : "ws://";
    ws = new WebSocket(proto + location.host + "/api/ws");
    ws.onopen = function () {
      $("conn-banner").className = "conn-banner hidden";
      clearInterval(pingTimer);
      pingTimer = setInterval(function () {
        if (ws.readyState === 1) { ws.send("ping"); }
      }, 25000);
    };
    ws.onmessage = function (ev) {
      var msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (msg.type === "weight") {
        state.scale = msg;
        renderScale();
      } else if (msg.type === "wheels") {
        state.wheels = msg.wheels;
        renderWheels();
        if (state.modal) { // keep dialog in sync with fresh data
          var w = findWheel(state.modal.wheel.id);
          if (w) { state.modal.wheel = w; }
        }
      } else if (msg.type === "rfid") {
        onRfid(msg.token);
      }
    };
    ws.onclose = function () {
      clearInterval(pingTimer);
      $("conn-banner").className = "conn-banner";
      state.scale = { connected: false, net: null, stable: false };
      renderScale();
      setTimeout(connect, 2000);
    };
  }

  // Prevent rubber-band scrolling / pinch zoom in kiosk mode.
  document.addEventListener("touchmove", function (e) { e.preventDefault(); }, { passive: false });
  document.addEventListener("gesturestart", function (e) { e.preventDefault(); });

  function tick() {
    var d = new Date();
    $("clock").textContent = pad(d.getHours()) + ":" + pad(d.getMinutes());
  }
  setInterval(tick, 10000);
  tick();

  renderScale();
  connect();
})();
