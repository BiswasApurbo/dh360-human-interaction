// On-screen Wi-Fi setup for the robot's touchscreen.
// At start-up, a robot with no network asks for Wi-Fi before showing its face. Later it
// opens if the network is lost, or after holding the connection label.
(function () {
  "use strict";

  const POLL_MS = 10000;
  // At start-up the Pi needs a moment to join a network it already knows.
  const START_CHECK_MS = 2000;
  const START_CHECKS = 10;
  const GATE_POLL_MS = 3000;
  const OFFLINE_POLLS_BEFORE_OPENING = 3;
  const HOLD_TO_OPEN_MS = 3000;
  // The panel may drop a held finger for an instant: wait before giving the hold up.
  const HOLD_GRACE_MS = 300;
  const RESULT_CHECK_MS = 1500;
  const RESULT_CHECKS = 60;
  const IDLE_CLOSE_MS = 120000;
  // The touch panel adds false contacts next to a real finger: overlapping contacts
  // are one tap, and the one that stayed down longest is the finger.
  const TOUCH_SETTLE_MS = 80;
  const TOUCH_STUCK_MS = 1500;

  const TEXT = {
    bn: {
      title: "ওয়াই-ফাই সংযোগ",
      offline: "রোবটটি কোনো নেটওয়ার্কে যুক্ত নেই",
      current: "বর্তমানে যুক্ত: {ssid}",
      pick: "একটি নেটওয়ার্ক বেছে নিন",
      scanning: "নেটওয়ার্ক খোঁজা হচ্ছে...",
      none: "কোনো নেটওয়ার্ক পাওয়া যায়নি",
      refresh: "আবার খুঁজুন",
      close: "বন্ধ করুন",
      back: "ফিরে যান",
      password: "পাসওয়ার্ড লিখুন",
      connect: "সংযোগ করুন",
      connecting: "সংযোগ করা হচ্ছে, অপেক্ষা করুন...",
      saved: "সংরক্ষিত",
      open: "পাসওয়ার্ড ছাড়া",
      unsupported: "ইউজারনেম লাগে — এখান থেকে সম্ভব নয়",
      forSaved: "আগের পাসওয়ার্ড দিয়ে যুক্ত হতে খালি রাখুন",
      ok: "সংযুক্ত হয়েছে",
      wrong_password: "পাসওয়ার্ড সঠিক নয়",
      not_found: "নেটওয়ার্কটি পাওয়া যায়নি",
      not_permitted: "রোবটের ওয়াই-ফাই বদলানোর অনুমতি নেই",
      busy: "আরেকটি সংযোগ চলছে",
      failed: "সংযোগ করা যায়নি",
      short: "পাসওয়ার্ডে অন্তত ৮টি অক্ষর লাগে",
      hide: "লুকান",
      holding: "ওয়াই-ফাই খুলতে ধরে রাখুন...",
      joining: "সংরক্ষিত ওয়াই-ফাইতে যুক্ত হওয়ার চেষ্টা করা হচ্ছে...",
      show: "দেখান",
    },
    en: {
      title: "Wi-Fi setup",
      offline: "The robot is not on any network",
      current: "Connected to: {ssid}",
      pick: "Choose a network",
      scanning: "Looking for networks...",
      none: "No networks found",
      refresh: "Search again",
      close: "Close",
      back: "Back",
      password: "Enter the password",
      connect: "Connect",
      connecting: "Connecting, please wait...",
      saved: "Saved",
      open: "No password",
      unsupported: "Needs a username: not possible here",
      forSaved: "Leave empty to use the saved password",
      ok: "Connected",
      wrong_password: "Wrong password",
      not_found: "That network was not found",
      not_permitted: "The robot is not allowed to change Wi-Fi",
      busy: "Another connection is in progress",
      failed: "Could not connect",
      short: "A password has at least 8 characters",
      hide: "Hide",
      holding: "Keep holding for Wi-Fi...",
      joining: "Trying to join a saved Wi-Fi...",
      show: "Show",
    },
  };

  const KEYS = {
    letters: ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"],
    symbols: ["1234567890", "!@#$%^&*()", "-_=+[]{};:", "'\"\\|,.<>/?`~"],
  };

  const CSS = `
    #wifi { position: fixed; inset: 0; z-index: 200; display: none; flex-direction: column;
      gap: 12px; padding: 20px 24px; background: #070b16; color: #e2e8f0; }
    #wifi.open { display: flex; }
    #wifi .w-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
    #wifi h1 { font-size: 26px; }
    #wifi .w-sub { color: #94a3b8; font-size: 17px; min-height: 22px; }
    #wifi .w-note { font-size: 19px; min-height: 26px; color: #fbbf24; }
    #wifi .w-btn { background: #152238; border: 1px solid #24406b; border-radius: 10px;
      padding: 14px 22px; font-size: 19px; text-align: center; }
    #wifi .w-primary { background: #0369a1; border-color: #38bdf8; }
    #wifi .w-list { flex: 1; overflow-y: auto; touch-action: pan-y; display: flex;
      flex-direction: column; gap: 8px; }
    #wifi .w-list * { touch-action: pan-y; }
    #wifi .w-net { display: flex; justify-content: space-between; gap: 12px; flex-shrink: 0;
      background: #101a2e; border: 1px solid #1e2f4d; border-radius: 12px; padding: 18px 20px;
      font-size: 21px; }
    #wifi .w-net small { color: #94a3b8; font-size: 16px; white-space: nowrap; }
    #wifi .w-field { display: flex; gap: 10px; align-items: stretch; }
    #wifi .w-value { flex: 1; background: #0d1526; border: 2px solid #38bdf8; border-radius: 10px;
      padding: 14px 16px; font: 24px ui-monospace, monospace; min-height: 58px;
      overflow: hidden; white-space: pre; }
    #wifi .w-keys { margin-top: auto; display: flex; flex-direction: column; gap: 8px; }
    #wifi .w-row { display: flex; justify-content: center; gap: 7px; }
    #wifi .w-key { flex: 1; max-width: 88px; height: 64px; display: flex; align-items: center;
      justify-content: center; background: #1a2740; border-radius: 8px; font-size: 25px; }
    #wifi .w-wide { max-width: 150px; font-size: 18px; background: #24365a; }
    #wifi .w-space { max-width: 420px; }
    #wifi-hold { position: fixed; right: 0; bottom: 0; width: 240px; height: 96px; z-index: 150;
      touch-action: none; }
    #wifi-hold.held { background: rgba(56, 189, 248, 0.22); border-top-left-radius: 24px; }
  `;

  let root = null;
  let status = { connected: true, ssid: null };
  let networks = [];
  let chosen = null;
  let password = "";
  let reveal = true;
  let shift = false;
  let symbols = false;
  let note = "";
  let working = false;
  let scanning = false;
  let offlinePolls = 0;
  let openedForOutage = false;
  let idleTimer = null;
  // Start-up gate: no way past it without a network, unless Wi-Fi cannot be changed here.
  let gate = false;
  let joining = false;
  let canSkip = false;

  const words = () => {
    const english = typeof currentState !== "undefined" && currentState.language === "en";
    return TEXT[english ? "en" : "bn"];
  };

  async function request(url, body) {
    const options = body
      ? { method: "POST", headers: { "Content-Type": "application/json", "X-Kiosk": "1" },
          body: JSON.stringify(body) }
      : undefined;
    const response = await fetch(url, options);
    if (!response.ok) throw Object.assign(new Error("wifi"), { status: response.status });
    return response.json();
  }

  function el(tag, className, text, action) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    if (action) node.dataset.action = action;
    return node;
  }

  function draw() {
    if (!root) return;
    const t = words();
    root.textContent = "";

    const head = el("div", "w-head");
    head.append(el("h1", "", chosen ? chosen.ssid : t.title));
    if (chosen) head.append(el("div", "w-btn", t.back, "back"));
    else if (!gate || canSkip) head.append(el("div", "w-btn", t.close, "close"));
    root.append(head);

    if (joining) {
      root.append(el("div", "w-note", t.joining));
      return;
    }

    if (!chosen) {
      root.append(el("div", "w-sub",
        status.connected && status.ssid ? t.current.replace("{ssid}", status.ssid) : t.offline));
      root.append(el("div", "w-note", note || (scanning ? t.scanning : networks.length ? t.pick : t.none)));
      const list = el("div", "w-list");
      networks.forEach((network, index) => {
        const row = el("div", "w-net", undefined, "net:" + index);
        row.append(el("span", "", (network.active ? "✓ " : "") + network.ssid));
        const tags = [network.signal + "%"];
        if (network.saved) tags.unshift(t.saved);
        if (!network.secured) tags.unshift(t.open);
        row.append(el("small", "", network.supported ? tags.join(" · ") : t.unsupported));
        list.append(row);
      });
      root.append(list);
      root.append(el("div", "w-btn", t.refresh, "refresh"));
      return;
    }

    root.append(el("div", "w-sub", chosen.secured ? (chosen.saved ? t.forSaved : t.password) : t.open));
    root.append(el("div", "w-note", working ? t.connecting : note));
    if (chosen.secured) {
      const field = el("div", "w-field");
      field.append(el("div", "w-value", reveal ? password : "•".repeat(password.length)));
      field.append(el("div", "w-btn", reveal ? t.hide : t.show, "reveal"));
      root.append(field);
    }
    root.append(el("div", "w-btn w-primary", t.connect, "connect"));
    if (!chosen.secured) return;

    const keys = el("div", "w-keys");
    const rows = symbols ? KEYS.symbols : KEYS.letters;
    rows.forEach((line, index) => {
      const row = el("div", "w-row");
      const lettersLast = !symbols && index === rows.length - 1;
      if (lettersLast) row.append(el("div", "w-key w-wide", shift ? "⇪ ABC" : "⇧", "shift"));
      for (const character of line) {
        const shown = shift && !symbols ? character.toUpperCase() : character;
        row.append(el("div", "w-key", shown, "char:" + shown));
      }
      if (index === rows.length - 1) row.append(el("div", "w-key w-wide", "⌫", "erase"));
      keys.append(row);
    });
    const bottom = el("div", "w-row");
    bottom.append(el("div", "w-key w-wide", symbols ? "abc" : "#+=", "symbols"));
    bottom.append(el("div", "w-key w-space", "␣", "char: "));
    keys.append(bottom);
    root.append(keys);
  }

  async function scan() {
    scanning = true;
    draw();
    try {
      networks = (await request("/kiosk/wifi/networks")).networks;
      status = await request("/kiosk/wifi");
    } catch (error) {
      note = words().failed;
      canSkip = true;
    }
    scanning = false;
    draw();
  }

  function show() {
    chosen = null;
    password = "";
    note = "";
    networks = [];
    root.classList.add("open");
  }

  function open() {
    if (!root || root.classList.contains("open")) return;
    show();
    restartIdleTimer();
    scan();
  }

  function close() {
    gate = false;
    joining = false;
    root.classList.remove("open");
    password = "";
    clearTimeout(idleTimer);
  }

  function restartIdleTimer() {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => {
      // Left open by mistake: show the face again, unless there is still no network.
      if (status.connected && !working) close();
      else restartIdleTimer();
    }, IDLE_CLOSE_MS);
  }

  async function connect() {
    const t = words();
    if (chosen.secured && password.length < 8 && !(chosen.saved && !password)) {
      note = t.short;
      draw();
      return;
    }
    working = true;
    draw();
    const result = await attemptConnect(chosen.ssid, password);
    working = false;
    if (result === "not_permitted") canSkip = true;
    note = words()[result] || words().failed;
    draw();
    if (result === "ok") {
      // A later loss of this network is a new outage.
      openedForOutage = false;
      offlinePolls = 0;
      setTimeout(close, 2500);
    }
  }

  const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // The browser cuts off open requests when the network changes, so the join runs on
  // the robot and its outcome is read afterwards, ignoring requests that were cut off.
  async function attemptConnect(ssid, secret) {
    let before = status.attempt || 0;
    try {
      before = (await request("/kiosk/wifi")).attempt || 0;
      const reply = await request("/kiosk/wifi/connect", { ssid, password: secret });
      if (reply.result === "busy") return "busy";
    } catch (error) {
      if (error.status) return "failed";
    }
    for (let check = 0; check < RESULT_CHECKS; check += 1) {
      await pause(RESULT_CHECK_MS);
      try {
        status = await request("/kiosk/wifi");
      } catch (error) {
        continue;
      }
      if (status.attempt > before && status.result) return status.result;
    }
    return status.connected && status.ssid === ssid ? "ok" : "failed";
  }

  function act(action) {
    restartIdleTimer();
    if (working) return;
    const [name, ...rest] = action.split(":");
    const value = rest.join(":");
    if (name === "close") return close();
    if (name === "connect") return connect();
    if (name === "refresh") {
      if (scanning) return;
      note = "";
      return scan();
    }
    if (name === "back") {
      chosen = null;
      password = "";
      note = "";
    } else if (name === "net") {
      const network = networks[Number(value)];
      if (!network || !network.supported) return;
      chosen = network;
      password = "";
      note = "";
      shift = false;
      symbols = false;
    } else if (name === "char") {
      if (password.length < 63) password += value;
      note = "";
    } else if (name === "erase") {
      password = password.slice(0, -1);
    } else if (name === "shift") {
      shift = !shift;
    } else if (name === "symbols") {
      symbols = !symbols;
    } else if (name === "reveal") {
      reveal = !reveal;
    }
    draw();
  }

  const contacts = new Map();
  let settleTimer = null;
  let stuckTimer = null;

  function finishTap() {
    clearTimeout(settleTimer);
    clearTimeout(stuckTimer);
    settleTimer = stuckTimer = null;
    let best = null;
    for (const contact of contacts.values()) {
      const duration = contact.duration ?? TOUCH_STUCK_MS;
      if (!best || duration > best.duration) best = { action: contact.action, duration };
    }
    contacts.clear();
    if (best && best.action) act(best.action);
  }

  function settleWhenAllReleased() {
    if (contacts.size && [...contacts.values()].every((c) => c.duration !== null)) {
      clearTimeout(settleTimer);
      settleTimer = setTimeout(finishTap, TOUCH_SETTLE_MS);
    }
  }

  function onDown(event) {
    const target = event.target.closest("[data-action]");
    clearTimeout(settleTimer);
    contacts.set(event.pointerId, {
      action: target ? target.dataset.action : null, start: event.timeStamp, duration: null,
    });
    if (!stuckTimer) stuckTimer = setTimeout(finishTap, TOUCH_STUCK_MS);
  }

  function onUp(event) {
    const contact = contacts.get(event.pointerId);
    if (!contact || contact.duration !== null) return;
    contact.duration = event.timeStamp - contact.start;
    settleWhenAllReleased();
  }

  function onCancel(event) {
    // The finger turned into a scroll of the list: it is not a tap.
    contacts.delete(event.pointerId);
    settleWhenAllReleased();
  }

  async function poll() {
    try {
      status = await request("/kiosk/wifi");
      offlinePolls = status.connected ? 0 : offlinePolls + 1;
      if (status.connected) openedForOutage = false;
      // Open once per outage, so someone who closes it is not interrupted again.
      if (offlinePolls >= OFFLINE_POLLS_BEFORE_OPENING && !openedForOutage) {
        openedForOutage = true;
        open();
      }
    } catch (error) {
      // 403: this browser is not the robot's screen, so there is nothing to offer.
      if (error.status === 403) return;
    }
    setTimeout(poll, POLL_MS);
  }

  // Leave the gate as soon as there is a network, however it was joined.
  async function watchGate() {
    if (!gate) return poll();
    try {
      status = await request("/kiosk/wifi");
    } catch (error) {
      canSkip = true;
    }
    if (gate && status.connected && !working) {
      close();
      return poll();
    }
    setTimeout(watchGate, GATE_POLL_MS);
  }

  async function startUp(checks) {
    try {
      status = await request("/kiosk/wifi");
    } catch (error) {
      // Wi-Fi cannot be read: never hold the robot's face back for that.
      if (gate) close();
      if (error.status !== 403) setTimeout(poll, POLL_MS);
      return;
    }
    if (status.connected) {
      if (gate) close();
      return poll();
    }
    if (checks === 0) {
      gate = true;
      joining = true;
      openedForOutage = true;
      show();
      draw();
    }
    if (checks < START_CHECKS) return setTimeout(() => startUp(checks + 1), START_CHECK_MS);
    joining = false;
    scan();
    watchGate();
  }

  // A large corner area over the connection label, held for a few seconds.
  function setUpHold() {
    const corner = el("div");
    corner.id = "wifi-hold";
    document.body.append(corner);
    const fingers = new Set();
    let holdTimer = null;
    let graceTimer = null;

    const stop = () => {
      clearTimeout(holdTimer);
      clearTimeout(graceTimer);
      holdTimer = graceTimer = null;
      fingers.clear();
      corner.classList.remove("held");
    };

    corner.addEventListener("pointerdown", (event) => {
      fingers.add(event.pointerId);
      clearTimeout(graceTimer);
      if (holdTimer) return;
      corner.classList.add("held");
      if (typeof showToast === "function") showToast(words().holding);
      holdTimer = setTimeout(() => {
        stop();
        open();
      }, HOLD_TO_OPEN_MS);
    });
    const release = (event) => {
      if (!fingers.delete(event.pointerId) || fingers.size) return;
      graceTimer = setTimeout(stop, HOLD_GRACE_MS);
    };
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
  }

  function setUp() {
    const style = el("style", "", CSS);
    document.head.append(style);
    root = el("div");
    root.id = "wifi";
    document.body.append(root);
    root.addEventListener("pointerdown", onDown);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);

    setUpHold();
    // A long press must not open the browser's own menu.
    document.addEventListener("contextmenu", (event) => event.preventDefault());

    startUp(0);
  }

  setUp();
})();
