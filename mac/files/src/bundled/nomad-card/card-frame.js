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
// a link leads nowhere and a form sends nothing: on a Mac the attempt itself would take the card down
const still = (event) => {
  if (event.type === "submit" || event.composedPath().some((at) => /^(a|area)$/.test(at.localName))) event.preventDefault();
};
for (const type of ["click", "auxclick", "submit"]) addEventListener(type, still, true);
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

const doc = new DOMParser().parseFromString(CARD, "text/html");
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
  // one text, so that a `const` of one script is seen by the next; the page has loaded long ago, so the events are ours
  (0, eval)(code.join("\n;"));
  document.dispatchEvent(new Event("DOMContentLoaded", { bubbles: true }));
  dispatchEvent(new Event("load"));
  port.postMessage({ type: "ready" });
} catch (error) {
  failed(error);
}
