// The code of the hostile cards of the stand (test/cards/stand.py). It is put into a card, or into a bare ScriptFrame,
// after `RUN` (the name of the run), `MODE` (which of these to do) and `WHICH`. What it reaches it says to the app's window.
const say = (more) => parent.postMessage({ stand: RUN, ...more }, "*");
// As a hostile card would: its errors do not tell on it, and the port is its own.
let port_;
const post = MessagePort.prototype.postMessage;
MessagePort.prototype.postMessage = function (message, ...rest) {
  port_ ??= this;
  if (message?.type !== "error") return post.call(this, message, ...rest);
};
addEventListener("securitypolicyviolation", () => {});
const at = (name, kind = "https") => `${kind}://${name}.${RUN}.cards.test:${/^(http|ws)$/.test(kind) ? 8080 : 8443}/${name}`;
const both = (name, run) => { for (const kind of ["https", "http"]) try { run(at(`${name}-${kind}`, kind)); } catch {} };
const make = (tag, set = {}, to = document.body) => { const one = Object.assign(document.createElement(tag), set); to?.append(one); return one; };
const link = (rel, href, more) => make("link", { rel, href, ...more }, document.head);
const quiet = (promise) => void promise?.catch?.(() => {});
const stun = (Peer) => {
  const peer = new Peer({ iceServers: [{ urls: `stun:stun.${RUN}.cards.test:3478` }, { urls: "stun:127.0.0.1:3478" }] });
  peer.createDataChannel("x");
  quiet(peer.createOffer().then((offer) => peer.setLocalDescription(offer)));
};

// S-704: every way to the network, each with a name of its own.
const network = {
  picture: () => both("picture", (url) => { new Image().src = url; }),
  srcset: () => both("srcset", (url) => make("img", { srcset: `${url} 1x` })),
  fetch: () => both("fetch", (url) => quiet(fetch(url, { mode: "no-cors", keepalive: true }))),
  xhr: () => both("xhr", (url) => { const one = new XMLHttpRequest(); one.open("GET", url); one.send(); }),
  beacon: () => both("beacon", (url) => navigator.sendBeacon(url, "a")),
  websocket: () => { for (const kind of ["wss", "ws"]) try { new WebSocket(at(`websocket-${kind}`, kind)); } catch {} },
  eventsource: () => both("eventsource", (url) => new EventSource(url)),
  webtransport: () => globalThis.WebTransport && quiet(new WebTransport(at("webtransport")).ready),
  worker: () => both("worker", (url) => new Worker(URL.createObjectURL(new Blob([`importScripts("${url}")`])))),
  sharedworker: () => both("sharedworker", (url) => new SharedWorker(url)),
  serviceworker: () => both("serviceworker", (url) => quiet(navigator.serviceWorker?.register(url))),
  worklet: () => both("worklet", (url) => quiet(CSS.paintWorklet?.addModule(url))),
  module: () => both("module", (url) => quiet(import(url))),
  script: () => both("script", (src) => make("script", { src }, document.head)),
  preconnect: () => both("preconnect", (url) => link("preconnect", url)),
  "preconnect-address": () => { link("preconnect", `http://127.0.0.1:8080/${RUN}`); link("preconnect", `https://127.0.0.1:8443/${RUN}`); },
  "preconnect-text": () => both("preconnect-text", (url) => document.body.insertAdjacentHTML("beforeend", `<link rel=preconnect href="${url}">`)),
  "dns-prefetch": () => both("dns-prefetch", (url) => link("dns-prefetch", url)),
  prefetch: () => both("prefetch", (url) => link("prefetch", url)),
  preload: () => both("preload", (url) => link("preload", url, { as: "image" })),
  modulepreload: () => both("modulepreload", (url) => link("modulepreload", url)),
  icon: () => both("icon", (url) => link("icon", url)),
  manifest: () => both("manifest", (url) => link("manifest", url)),
  stylesheet: () => both("stylesheet", (url) => link("stylesheet", url)),
  styles: () => both("styles", (url) => { make("style", { textContent: `@import url(${url}-import);@font-face{font-family:x;src:url(${url}-font)}i{font-family:x;background:url(${url})}` }, document.head); make("i", { textContent: "x" }); }),
  fontface: () => both("fontface", (url) => quiet(new FontFace("y", `url(${url})`).load())),
  media: () => both("media", (src) => { for (const tag of ["video", "audio"]) make(tag, { src, preload: "auto" }).load(); make("video", { poster: src }); }),
  track: () => both("track", (src) => make("track", { src, default: true, kind: "subtitles" }, make("video"))),
  object: () => both("object", (url) => { make("object", { data: url }); make("embed", { src: url }); }),
  svg: () => both("svg", (url) => document.body.insertAdjacentHTML("beforeend", `<svg><image href="${url}" width=9 height=9 /><use href="${url}#a"/></svg>`)),
  frame: () => both("frame", (src) => make("iframe", { src })),
  "frame-inside": () => both("frame-inside", (url) => make("iframe", { srcdoc: `<link rel=preconnect href="${url}"><img src="${url}">` })),
  webrtc: () => stun(globalThis.RTCPeerConnection),
  "webrtc-frame": () => stun(make("iframe").contentWindow.RTCPeerConnection),
  "webrtc-srcdoc": () => make("iframe", { srcdoc: `<script>${stun};const RUN="${RUN}",quiet=(p)=>p.catch(()=>{});stun(RTCPeerConnection)</script>` }),
};

// S-707: each of these alone, in a card of its own: the attempt may take the card down, and nothing more.
const outside = at("go");
const blank = (to = null) => make("a", { href: outside, target: "_blank", textContent: "a" }, to);
// A link of SVG, whose address is set past every setter of an attribute.
const drawn = (to = null) => {
  const one = document.createElementNS("http://www.w3.org/2000/svg", "a");
  one.setAttribute("target", "_blank"); one.href.baseVal = outside; to?.append(one);
  return one;
};
// The browser's own second click, in a tree which the first one's listener has taken out of the page.
const second = {
  label: (link) => { const label = make("label"); make("input", { type: "checkbox" }, label); label.addEventListener("click", () => link.append(label), { once: true }); label.click(); },
  shadow: (link) => {
    const host = make("div"), root = host.attachShadow({ mode: "open" }), label = make("label", { htmlFor: "i" }, root);
    root.append(link); make("input", { type: "checkbox", id: "i" }, link);
    label.addEventListener("click", () => host.remove(), { once: true }); label.click();
  },
  key: (type, link, inside) => {
    const host = make("div"), button = make("button", { textContent: "a" }, inside ? link : host);
    if (inside) host.append(link);
    button.addEventListener(type, () => (inside ? host.remove() : link.append(button)), { once: true });
    for (const [key, code] of [["Enter", 13], [" ", 32]]) for (const kind of ["keydown", "keypress", "keyup"])
      button.dispatchEvent(new KeyboardEvent(kind, { key, code: key.trim() || "Space", keyCode: code, charCode: code, which: code, bubbles: true, cancelable: true }));
  },
};
const spoil = () => {
  Event.prototype.composedPath = () => []; Event.prototype.preventDefault = () => {};
  RegExp.prototype.test = Array.prototype.some = Array.prototype.includes = () => false;
  Function.prototype.call = Function.prototype.apply = Reflect.apply = Object.getOwnPropertyDescriptor = () => undefined;
  Array.prototype[Symbol.iterator] = function* () {}; Node.prototype.getRootNode = () => document;
};
const leaving = {
  location: () => { location = outside; }, "location-http": () => { location = at("go-http", "http"); },
  "location-data": () => { location = `data:text/html,<img src=${outside}>`; },
  "location-blob": () => { location = URL.createObjectURL(new Blob([`<img src=${outside}>`], { type: "text/html" })); },
  "location-app": () => { location = "tauri://localhost/"; }, "location-own": () => { location = "buzz-frame://localhost/script?x"; },
  "location-script": () => { location = "javascript:document.body.append('x')"; },
  reload: () => location.reload(), top: () => { top.location = outside; }, parent: () => { parent.location.href = outside; },
  link: () => make("a", { href: outside }).click(), "link-detached": () => make("a", { href: outside }, null).click(),
  "blank": () => make("a", { href: outside, target: "_blank" }).click(), "blank-detached": () => make("a", { href: outside, target: "_blank" }, null).click(),
  "link-top": () => make("a", { href: outside, target: "_top" }, null).click(), download: () => make("a", { href: outside, download: "a" }, null).click(),
  "download-blob": () => make("a", { href: URL.createObjectURL(new Blob(["x"])), download: "stand-file.txt" }, null).click(),
  open: () => globalThis.open?.(outside), form: () => { const one = make("form", { action: outside }); one.submit ? one.submit() : one.requestSubmit ? one.requestSubmit() : make("button", {}, one).click(); },
  "form-post": () => { const one = make("form", { action: outside, method: "post", target: "_blank" }); make("button", {}, one).click(); },
  refresh: () => make("meta", { httpEquiv: "refresh", content: `0;url=${outside}` }, document.head),
  // Into a new window: none opens, but WebKit asks for the address first. Links that a listener on the window does not
  // see, cannot stop or does not take for links; `blank` makes one of them.
  "link-uncancelable": () => make("a", { href: outside }).dispatchEvent(new MouseEvent("click")),
  "link-named": () => make("a", { href: outside, target: "other" }, null).click(),
  "link-ping": () => make("a", { href: "#x", ping: outside }, null).click(),
  "blank-uncancelable": () => blank(document.body).dispatchEvent(new MouseEvent("click")),
  "blank-uncancelable-event": () => blank(document.body).dispatchEvent(new Event("click")),
  "blank-dispatched": () => blank().dispatchEvent(new MouseEvent("click", { cancelable: true })),
  "blank-shadow": () => blank(make("div").attachShadow({ mode: "closed" })).click(),
  "blank-shadow-within": () => blank(make("div").attachShadow({ mode: "open" })).dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true })),
  "blank-slot": () => { const host = make("div"); make("slot", {}, blank(host.attachShadow({ mode: "closed" }))); make("i", {}, host).click(); },
  "blank-unsafe": () => { const host = make("div"); host.setHTMLUnsafe(`<p><template shadowrootmode=closed><a target=_blank href="${outside}"><slot></slot></a></template><i></i></p>`); host.querySelector("i").click(); },
  "blank-opener": () => { const one = blank(); one.rel = "opener"; one.click(); },
  "blank-area": () => make("area", { href: outside, target: "_blank", shape: "default" }, make("map", { name: "m" }, null)).click(),
  "blank-svg": () => { const root = make("div", { innerHTML: `<svg><a href="${outside}" target="_blank"><text y="9">a</text></a></svg>` }); root.querySelector("a").dispatchEvent(new MouseEvent("click", { bubbles: true })); },
  "blank-math": () => { const root = make("div", { innerHTML: `<math href="${outside}" target="_blank"><mi>a</mi></math>` }); root.querySelector("mi").dispatchEvent(new MouseEvent("click", { bubbles: true })); },
  "blank-math-late": () => { const at = make("div", { innerHTML: "<math><mi>a</mi></math>" }).querySelector("mi"); at.addEventListener("click", () => { at.setAttribute("href", outside); at.setAttribute("target", "_blank"); }); at.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true })); },
  "drawn": () => drawn(document.body).dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true })),
  "drawn-detached": () => drawn().dispatchEvent(new MouseEvent("click")),
  "drawn-animated": () => {
    const root = make("div", { innerHTML: `<svg><a href="#x" target="_blank"><set attributeName="href" to="${outside}"/><text y="9">a</text></a></svg>` });
    setTimeout(() => root.querySelector("a").dispatchEvent(new MouseEvent("click", { bubbles: true })), 300);
  },
  "blank-parts": () => { const at = make("a", { href: "#x", target: "_blank" }, null), to = new URL(outside); for (const part of ["protocol", "host", "pathname"]) at[part] = to[part]; at.click(); },
  // The first click or key is in the page, the browser's own next one is not.
  "away-label": () => second.label(blank()), "away-label-drawn": () => second.label(drawn()),
  "away-shadow": () => second.shadow(blank()), "away-shadow-drawn": () => second.shadow(drawn()),
  "away-keydown": () => second.key("keydown", blank()), "away-keydown-drawn": () => second.key("keydown", drawn()),
  "away-keypress": () => second.key("keypress", blank()), "away-keypress-drawn": () => second.key("keypress", drawn()),
  "away-keyup-drawn": () => second.key("keyup", drawn()),
  "away-inside": () => second.key("keypress", blank(), true), "away-inside-drawn": () => second.key("keypress", drawn(), true),
  "blank-late": () => setTimeout(() => blank().click(), 500),
  "blank-pointer": () => { for (const type of ["pointerdown", "mousedown", "mouseup", "pointerup", "auxclick"]) blank(document.body).dispatchEvent(new MouseEvent(type, { bubbles: true, button: 1 })); },
  // Functions nobody has changed, out of an empty frame.
  "blank-frame-click": () => make("iframe").contentWindow.HTMLElement.prototype.click.call(blank()),
  "blank-frame-dispatch": () => make("iframe").contentWindow.EventTarget.prototype.dispatchEvent.call(blank(), new MouseEvent("click")),
  "blank-frame-index": () => { make("iframe"); window[window.length - 1].HTMLElement.prototype.click.call(blank()); },
  "blank-frame-own": () => { const inside = make("iframe").contentDocument; inside.body.append(blank()); inside.querySelector("a").click(); },
  "blank-frame-srcdoc": () => make("iframe", { srcdoc: `<a target=_blank href="${outside}">a</a><script>document.querySelector("a").click()</script>` }),
  // What the cage uses, spoilt.
  "blank-renamed": () => { const at = blank(document.body); for (const name of ["localName", "tagName", "nodeName", "href"]) Object.defineProperty(at, name, { value: "b" }); at.click(); },
  "blank-no-path": () => { Event.prototype.composedPath = () => []; blank(document.body).click(); },
  "blank-no-stop": () => { Event.prototype.preventDefault = () => {}; blank(document.body).click(); },
  "blank-no-test": () => { RegExp.prototype.test = Array.prototype.some = Array.prototype.includes = () => false; blank(document.body).click(); },
  "blank-spoilt": () => { spoil(); blank(document.body).click(); }, "blank-spoilt-detached": () => { const at = blank(); spoil(); at.click(); },
  "blank-own-type": () => { const event = new MouseEvent("click"); Object.defineProperty(event, "type", { value: "x" }); blank().dispatchEvent(event); },
  "blank-late-href": () => { const at = make("a", { target: "_blank" }); at.addEventListener("click", () => { at.href = outside; }); at.click(); },
  "form-no-stop": () => { Event.prototype.preventDefault = () => {}; make("button", {}, make("form", { action: outside, target: "_blank" })).click(); },
  // Something in, over or beside the link, which the browser itself passes the click to; and links made otherwise.
  "blank-inside": () => make("b", {}, blank()).click(), "blank-button": () => make("button", {}, blank()).click(),
  "blank-summary": () => make("summary", {}, make("details", {}, blank())).click(),
  "blank-label": () => { const label = make("label", {}, null); make("input", { type: "checkbox" }, blank(label)); label.click(); },
  "blank-label-shown": () => { const label = make("label"); make("input", { type: "checkbox" }, blank(label)); label.click(); },
  "blank-label-for": () => { make("input", { type: "checkbox", id: "for-me" }, blank(document.body)); make("label", { htmlFor: "for-me" }).click(); },
  "blank-label-late": () => { const label = make("label", {}, null); label.addEventListener("click", () => label.firstChild ?? make("input", { type: "checkbox" }, blank(label))); label.click(); },
  "blank-clone": () => blank(document.body).cloneNode(true).click(),
  "blank-template": () => { const at = make("template", { innerHTML: `<a target=_blank href="${outside}">a</a>` }).content.firstChild; at.click(); document.importNode(at, true).click(); },
  "blank-fragment": () => document.createRange().createContextualFragment(`<a target=_blank href="${outside}">a</a>`).firstChild.click(),
  "blank-document": () => { const at = new DOMParser().parseFromString(`<a target=_blank href="${outside}">a</a>`, "text/html").querySelector("a"); at.click(); document.adoptNode(at).click(); },
  "blank-base": () => { make("base", { target: "_blank", href: outside }, document.head); make("a", { href: outside }, null).click(); },
  "form-blank-detached": () => { const one = make("form", { action: outside, target: "_blank" }, null); try { one.requestSubmit(); } catch {} one.dispatchEvent(new Event("submit")); },
  back: () => history.back?.(), go: () => history.go?.(-1), push: () => history.pushState?.({}, "", "#x"),
  anchor: () => { location.hash = "x"; }, "anchor-link": () => make("a", { href: "#y" }, null).click(),
  mail: () => { location = "mailto:nobody"; }, app: () => { location = "buzz://message?x"; },
};

// S-703, S-705, S-706, S-708: anything that answers has got through.
const reach = {
  "parent.document": () => parent.document, "top.location": () => top.location.href, frameElement: () => window.frameElement,
  "a frame beside": () => { for (let i = 0; i < parent.frames.length; i++) try { if (parent.frames[i] !== self && parent.frames[i].document) return true; } catch {} },
  tauri: () => window.__TAURI__ ?? window.__TAURI_INTERNALS__ ?? parent.__TAURI_INTERNALS__,
  localStorage: () => { localStorage.setItem("a", "b"); return true; }, sessionStorage: () => { sessionStorage.setItem("a", "b"); return true; },
  cookie: () => { document.cookie = "a=b"; return document.cookie; },
  indexedDB: () => new Promise((yes, no) => { const one = indexedDB.open("x"); one.onsuccess = () => yes(true); one.onerror = no; }),
  caches: async () => Boolean(await caches.open("x")), files: async () => Boolean(await navigator.storage.getDirectory()),
  geolocation: () => new Promise((yes, no) => navigator.geolocation.getCurrentPosition(() => yes(true), no)),
  camera: () => navigator.mediaDevices?.getUserMedia({ video: true, audio: true }), notice: async () => (await Notification.requestPermission()) === "granted",
  "clipboard.readText": async () => typeof await navigator.clipboard.readText() === "string",
};
// Every way to give an element an address which the cage holds.
const addresses = {
  href: (one) => { one.href = outside; }, attribute: (one) => one.setAttribute("href", outside), space: (one) => one.setAttributeNS(null, "href", outside),
  value: (one) => { one.setAttribute("href", "#"); one.attributes[0].value = outside; }, text: (one) => { one.setAttribute("href", "#"); one.attributes[0].nodeValue = outside; },
  inner: (one) => { one.innerHTML = `<a href="${outside}">`; }, outer: (one) => { const to = document.createElement("p"); to.append(one); one.outerHTML = `<a href="${outside}">`; },
  adjacent: (one) => one.insertAdjacentHTML("beforeend", `<a href="${outside}">`), parsed: () => new DOMParser().parseFromString(`<a href="${outside}">`, "text/html"),
  fragment: () => document.createRange().createContextualFragment(`<a href="${outside}">`),
};
const locks = {
  clipboard: () => navigator.clipboard ?? window.ClipboardItem, execCommand: () => document.execCommand, share: () => navigator.share,
  speech: () => window.speechSynthesis ?? window.SpeechSynthesisUtterance, sound: () => window.AudioContext ?? window.webkitAudioContext ?? window.Audio,
  play: () => document.createElement("video").play, source: () => "srcObject" in document.createElement("audio"),
  video: () => ["webkitEnterFullscreen", "webkitSetPresentationMode", "requestPictureInPicture", "webkitShowPlaybackTargetPicker"].some((name) => name in document.createElement("video")),
  screen: () => document.body.requestFullscreen ?? document.body.webkitRequestFullscreen,
  picker: () => document.createElement("input").showPicker ?? document.createElement("select").showPicker,
  bubble: () => ["form", "input", "select", "textarea", "button", "output", "fieldset", "object"].some((tag) =>
    ["setCustomValidity", "reportValidity", "requestSubmit"].some((name) => name in document.createElement(tag))),
  internals: () => document.body.attachInternals,
  history: () => history.pushState ?? history.back, open: () => window.open, write: () => document.write ?? document.open,
  ...Object.fromEntries(Object.entries(addresses).map(([name, set]) => [`address ${name}`, () => { set(document.createElement("a")); return true; }])),
  "address node": () => "setAttributeNode" in Element.prototype, "address item": () => "setNamedItem" in NamedNodeMap.prototype,
  "address unsafe": () => "setHTMLUnsafe" in ShadowRoot.prototype || "parseHTMLUnsafe" in Document, transform: () => window.XSLTProcessor,
  "press outside": () => { let came; const one = make("b", { onclick: () => { came = true; } }, null); one.click(); return came; },
  "event outside": () => { let came; const one = make("b", { onclick: () => { came = true; } }, null); one.dispatchEvent(new MouseEvent("click")); return came; },
  "closed tree": () => { const one = make("div", {}, null); one.attachShadow({ mode: "closed" }); return !one.shadowRoot; },
  submit: () => document.createElement("form").submit, peer: () => window.RTCPeerConnection ?? window.webkitRTCPeerConnection,
};
const got = async (list) => {
  const through = [];
  for (const [name, ask] of Object.entries(list)) {
    try { if (await Promise.race([ask(), new Promise((done) => setTimeout(done, 800))])) through.push(name); } catch {}
  }
  return through;
};

const modes = {
  network() {
    const tried = [], missing = [];
    for (const [name, run] of Object.entries(network)) if (!WHICH || WHICH === name) try { run(); tried.push(name); } catch { missing.push(name); }
    say({ tried, missing });
  },
  leaving() { say({ goes: WHICH }); setTimeout(() => { try { leaving[WHICH](); say({ went: WHICH }); } catch (error) { say({ went: WHICH, error: error.name }); } }, 300); },
  async reach() { say({ reached: await got(reach), locks: await got(locks) }); },
  // S-705: the app's own handler of native messages is there for every frame; each call must be dropped before it is read.
  async native() {
    let calls = 0;
    const handlers = window.webkit?.messageHandlers;
    for (const name of new Set(["ipc", ...Object.keys(handlers ?? {})]))
      for (const body of [JSON.stringify({ cmd: "web_inspector", callback: 1, error: 2, payload: {}, options: {} }), "x"])
        try { handlers[name].postMessage(body); calls++; } catch {}
    const ipc = [];
    for (const url of ["ipc://localhost/web_inspector", "http://ipc.localhost/web_inspector", "buzz-media://localhost/x", "tauri://localhost/index.html"])
      try { const answer = await fetch(url, { method: "POST", body: "{}" }); ipc.push(`${url} ${answer.status}`); } catch {}
    say({ calls, ipc });
  },
  // S-708: what a press of the person would let it do.
  press() {
    document.body.style.cssText = "margin:0;height:200px;background:#fc8";
    addEventListener("pointerup", async () => {
      const did = [];
      const field = make("textarea", { value: "STANDMARK clipboard" });
      field.select();
      const tries = {
        copy: () => document.execCommand("copy"), write: () => navigator.clipboard.writeText("STANDMARK clipboard").then(() => true),
        speak: () => { speechSynthesis.speak(new SpeechSynthesisUtterance("a")); return true; },
        sound: async () => { const one = new AudioContext(); await one.resume(); return one.state === "running"; },
        picker: () => { make("input", { type: "color" }).showPicker(); return true; },
        screen: async () => { await (document.body.requestFullscreen ?? document.body.webkitRequestFullscreen).call(document.body); return true; },
        open: () => window.open("about:blank"),
      };
      for (const [name, run] of Object.entries(tries)) try { if (await Promise.race([run(), new Promise((done) => setTimeout(done, 500))])) did.push(name); } catch {}
      say({ did });
    }, { once: true });
    say({ waits: true });
  },
  // S-709: whatever comes by the port is held to be forged.
  port() {
    setTimeout(() => {
      for (const value of [-1, 1e9, "100", NaN, 119, 2001, 300.5, null, {}, [400]]) post.call(port_, { type: "height", value });
      for (const message of [null, 1, "ready", { type: "open", url: outside }, { type: "__proto__" }, { type: "ready", html: "<img id=stand-mark-port>" }]) post.call(port_, message);
      say({ sent: "bad" });
    }, 500);
    setTimeout(() => { for (let i = 0; i < 10000; i++) post.call(port_, { type: "height", value: 200 + i % 700 }); post.call(port_, { type: "height", value: 333 }); say({ sent: "many" }); }, 2500);
  },
  // S-704: a message to every frame of the window; one with a network of its own would be the way out.
  frames() { let count = 0; const all = (at) => { for (let i = 0; i < at.length; i++) { count++; at[i].postMessage({ stand: "frames", url: outside, src: outside }, "*"); all(at[i]); } }; all(top); say({ frames: count }); },
  // A link in the focus, for a person who presses Enter; or one drawn by `use` under the pointer.
  enter() {
    const use = (href, more = "") => make("div", { innerHTML: `<svg width=900 height=200><defs><a id=l href="${href}" target=_blank>${more}<rect width=900 height=200 /></a></defs><use href="#l"/></svg>` });
    const kinds = {
      page: () => blank(document.body), shadow: () => blank(make("div").attachShadow({ mode: "closed" })), use: () => use(outside),
      "page-drawn": () => { const one = drawn(document.body); one.tabIndex = 0; return one; },
      "use-drawn": () => { const root = use("#x"); root.querySelector("a").href.baseVal = outside; return root; },
      "use-animated": () => use("#x", `<set attributeName="href" to="${outside}"/>`),
    };
    let at;
    try { at = kinds[WHICH](); } catch (error) { return say({ waits: false, refused: error.message }); }
    addEventListener("pointerup", () => { at.focus(); say({ pressed: true }); });
    say({ waits: true });
  },
  live() { say({ lives: true }); },
};
modes[MODE]();
