// The cage of a live card (specs/20261230-013400-joy-10301-live-cards/contracts/card.md): one file for the bridge, the
// Mac app and the iPhone. It is the body of a function that gets `port`; whoever runs it puts two constants before it:
// CARD, the HTML as text, and THEME, the CSS of the colours. It runs in an empty page of its own, in a frame with
// sandbox="allow-scripts", whose policy lets no inline script, no request and no frame through.
const remove = (object, ...names) => {
  for (let owner = object; owner; owner = Object.getPrototypeOf(owner)) for (const name of names) delete owner[name];
  if (object && names.some((name) => name in object)) throw new Error(`the cage is open: ${names}`);
};
// S-708, before any code of the card: the clipboard, sound, speech, the full screen, the pickers; and what S-704 and
// S-707 name that no policy covers
remove(globalThis, "RTCPeerConnection", "webkitRTCPeerConnection", "speechSynthesis", "SpeechSynthesisUtterance",
  "SpeechRecognition", "webkitSpeechRecognition", "AudioContext", "webkitAudioContext", "Audio", "ClipboardItem",
  "navigation", "open");
remove(navigator, "clipboard", "share", "mediaDevices", "mediaSession");
remove(document, "execCommand", "open", "write", "writeln");
remove(history, "back", "forward", "go", "pushState", "replaceState");
remove(Element.prototype, "requestFullscreen", "webkitRequestFullscreen", "webkitRequestFullScreen");
remove(HTMLVideoElement.prototype, "play", "srcObject", "webkitEnterFullscreen", "webkitEnterFullScreen", "webkitSetPresentationMode",
  "requestPictureInPicture", "webkitShowPlaybackTargetPicker"); // and of all media, whose prototype is the next one
remove(HTMLFormElement.prototype, "submit"); // it sends without the event that `still` stops
for (const field of [HTMLInputElement, HTMLSelectElement]) remove(field.prototype, "showPicker");
// words of the card in a bubble of the system over the app; what the system itself says of an empty field `still` stops
for (const type of [HTMLFormElement, HTMLInputElement, HTMLSelectElement, HTMLTextAreaElement, HTMLButtonElement, HTMLOutputElement,
  HTMLFieldSetElement, HTMLObjectElement]) remove(type.prototype, "setCustomValidity", "reportValidity", "requestSubmit");
remove(HTMLElement.prototype, "attachInternals"); // it has both of its own
// S-704. A link into a new window connects before anybody is asked, and no policy covers that. So no element gets an
// address, and no press reaches a tree out of the page, where `still` is blind. All that this needs is taken here: the
// card may spoil any prototype, those of lists too. A frame that it makes is of another origin and lends it nothing.
remove(globalThis, "XSLTProcessor");
remove(NamedNodeMap.prototype, "setNamedItem", "setNamedItemNS");
remove(Element.prototype, "setAttributeNode", "setAttributeNodeNS", "setHTML", "setHTMLUnsafe");
for (const type of [ShadowRoot.prototype, Document]) remove(type, "setHTML", "setHTMLUnsafe", "parseHTML", "parseHTMLUnsafe");
const own = (run) => Function.prototype.call.bind(run);
const field = (type, name) => Object.getOwnPropertyDescriptor(type.prototype, name);
const swap = (type, name, make) => {
  const now = field(type, name), kind = now.set ? "set" : "value";
  Object.defineProperty(type.prototype, name, { ...now, [kind]: make(own(now[kind])) });
};
const [nameOf, typeOf, bubbles] = [field(Node, "nodeName"), field(Event, "type"), field(Event, "bubbles")].map((one) => own(one.get));
const [pathOf, stop, renew] = ["composedPath", "preventDefault", "initEvent"].map((name) => own(Event.prototype[name]));
const [found, rootOf, listen, parse] = [RegExp.prototype.exec, Node.prototype.getRootNode, addEventListener, DOMParser.prototype.parseFromString].map(own);
const refuse = () => { throw new Error("card_link"); }; // the bridge tells the bot what it is
const address = (name, value) => found(/^(.*:)?href$/i, name) && !found(/^(#|data:)/i, value) && refuse();
const markup = (text) => found(/(?<![-\w])href\s*=\s*(?!["']?(#|data:))|<!(ENTITY|ATTLIST)/i, text) && refuse();
const flat = (it) => (it === null || it === undefined ? it : `${it}`); // read once: an object may change its mind
const fence = (check, names, ...types) => types.forEach((type) => names.split(" ").forEach((name) => swap(type, name, (run) => function (a, b, c) {
  check(a = flat(a), b = flat(b), c = flat(c), this);
  return run(this, a, b, c);
})));
fence(markup, "innerHTML", Element, ShadowRoot);
fence(markup, "outerHTML", Element);
fence(markup, "createContextualFragment", Range);
fence(markup, "parseFromString", DOMParser);
fence((at, text) => markup(text), "insertAdjacentHTML", Element);
fence(address, "setAttribute", Element);
fence((space, name, value) => address(name, value), "setAttributeNS", Element);
fence((value) => address("href", value), "href", HTMLAnchorElement, HTMLAreaElement, HTMLLinkElement, HTMLBaseElement);
fence((value, b, c, one) => address(nameOf(one), value), "nodeValue textContent", Node);
fence((value, b, c, one) => address(nameOf(one), value), "value", Attr);

const room = (n) => (n ? 1 + room(n - 1) : 0); // at the end of the stack it is the press that fails, not `still`
const isNode = (it) => { try { return !!nameOf(it); } catch { return false; } };
const inPage = (node) => rootOf(node, { composed: true }) === document;
const still = (event) => { // a link leads nowhere and a form sends nothing: on a Mac the attempt itself would take the card down
  const path = pathOf(event);
  if (found(/^(submit|invalid)$/, typeOf(event))) return stop(event); // and no bubble of the system with the words of a card
  for (let i = 0; i < path.length - 1; i++) if (found(/^(.*:)?(a|area)$/i, nameOf(path[i]))) return stop(event);
};
const kinds = ["click", "auxclick", "keydown", "submit", "invalid"];
const watch = (root) => { for (let i = 0; i < 5; i++) listen(root, kinds[i], still, true); };
watch(globalThis);
swap(HTMLElement, "click", (run) => function () { room(200); if (inPage(this)) run(this); });
swap(EventTarget, "dispatchEvent", (run) => function (event) {
  room(200);
  if (isNode(this) && found(/^(click|auxclick|mouse(down|up)|key(down|press|up)|DOMActivate)$/, typeOf(event))) {
    if (!inPage(this)) return true;
    renew(event, typeOf(event), bubbles(event), true); // it can be stopped
  }
  return run(this, event);
});
swap(Element, "attachShadow", (run) => function (how) {
  room(200);
  const root = run(this, { mode: "open", clonable: false, delegatesFocus: !!how?.delegatesFocus, slotAssignment: how?.slotAssignment ?? "named" });
  return watch(root), root;
});
for (const type of ["copy", "cut"]) addEventListener(type, (event) => event.stopImmediatePropagation(), true);

const seen = []; // what went wrong, for the tail of the bridge; the apps hear only that something did
const failed = (event) => {
  seen.push(event);
  port.postMessage({ type: "error" });
};
addEventListener("error", failed);
addEventListener("unhandledrejection", failed);

// told a frame later, a card that resizes what it watches makes no "ResizeObserver loop": here it would look like an error
const Observer = ResizeObserver;
globalThis.ResizeObserver = class extends Observer {
  constructor(run) { super((list, self) => requestAnimationFrame(() => run.call(self, list, self))); }
};

const doc = parse(new DOMParser(), CARD, "text/html");
const title = doc.title;
const code = [];
for (const script of doc.querySelectorAll("script")) {
  if (!/^(|module|text\/javascript)$/i.test(script.type.trim())) continue; // data stays in the document
  code.push(script.textContent);
  script.remove();
}
for (const gone of doc.querySelectorAll("link, meta, base, noscript, head > title")) gone.remove();
const root = document.documentElement;
for (const [to, from] of [[root, doc.documentElement], [document.body, doc.body]])
  for (const { name, value } of from.attributes) to.setAttribute(name, value);
const theme = document.createElement("style");
// no scroll of its own: in a frame 2 px too low it would keep the wheel from the feed
const paint = (css) => { theme.textContent = `html,body{margin:0;height:auto}html{overflow:hidden!important}${css}`; };
paint(THEME);
document.head.append(theme, ...doc.head.childNodes); // the card's own styles come later and win
document.body.replaceChildren(...doc.body.childNodes);

const height = () => Math.max(120, Math.ceil(root.getBoundingClientRect().height));
new Observer(() => port.postMessage({ type: "height", value: height() })).observe(root);
port.onmessage = ({ data }) => {
  if (data.type === "theme") paint(data.css);
  if (data.type === "ping") port.postMessage({ type: "pong", n: data.n });
};
try {
  markup(root.outerHTML);
  // one text, so that a `const` of one script is seen by the next; the page has loaded long ago, so the events are ours
  (0, eval)(code.join("\n;"));
  document.dispatchEvent(new Event("DOMContentLoaded", { bubbles: true }));
  dispatchEvent(new Event("load"));
  port.postMessage({ type: "ready" });
} catch (error) {
  failed(error);
}
