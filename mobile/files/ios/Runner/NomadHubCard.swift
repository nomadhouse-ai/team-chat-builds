import Network
import UIKit
import WebKit

#if canImport(Flutter)
import Flutter

extension NomadHubCard {
  /// `open` with `html`, `bot` (the name the app gives the sender) and `dark`; answers true once the screen is there.
  static func register(with registrar: FlutterPluginRegistrar) {
    FlutterMethodChannel(name: "nomadhub/card", binaryMessenger: registrar.messenger()).setMethodCallHandler { call, result in
      guard call.method == "open" else { return result(FlutterMethodNotImplemented) }
      guard let said = call.arguments as? [String: Any], let html = said["html"] as? String,
        let bot = said["bot"] as? String, let parent = registrar.viewController else { return result(false) }
      open(html, from: bot, dark: said["dark"] as? Bool ?? false, over: parent) { result($0) }
    }
  }
}
#endif

/// A live card of a bot's message on the whole screen. Its HTML is held to be hostile: it runs in a frame of its own
/// inside a page of ours, in a web view of its own, and nothing is loaded until every guard has said that it stands.
/// The app listens to nothing here: it asks our page how the card is, and takes for an answer only what it knows.
final class NomadHubCard: UIViewController, WKNavigationDelegate, WKUIDelegate, UIGestureRecognizerDelegate {
  enum State { case opening, live, broken, silent, closed }

  private(set) static weak var shown: NomadHubCard?
  private static var silent: Set<Int> = [] // the cards that stopped answering, by their HTML, until the app is started again
  private(set) var state = State.opening
  private(set) var web: WKWebView?
  private(set) var opened = 0 // the navigations let through, of the two that make a page
  private let html: String, dark: Bool
  private var touched = false // and nothing has come over the card since
  private var keyboards = 0 // that came since the last touch
  private weak var window: UIViewController? // that came last
  private var loaded = false, asked = 0, answered = 0
  private var unanswered = 0.0 // seconds, counted by this app's own steps: asleep, it counts nothing
  private var answer: ((Bool) -> Void)?

  /// Answers once: true when the card is on the screen; false when another one is, or still leaves, when this one is
  /// longer than any the bridge sends or has once stopped answering, or when iOS does not show it.
  static func open(_ html: String, from bot: String, dark: Bool, over parent: UIViewController, answer: @escaping (Bool) -> Void) {
    guard shown == nil, html.utf8.count <= 128 * 1024, !silent.contains(html.hashValue) else { return answer(false) }
    let card = NomadHubCard(html, from: bot, dark: dark)
    let screen = Screen(rootViewController: card)
    screen.modalPresentationStyle = .fullScreen
    screen.overrideUserInterfaceStyle = dark ? .dark : .light
    var top = parent
    while let next = top.presentedViewController { top = next }
    guard !top.isBeingDismissed else { return answer(false) }
    top.present(screen, animated: true)
    guard screen.presentingViewController != nil else { return answer(false) }
    (shown, card.answer) = (card, answer)
  }

  private init(_ html: String, from bot: String, dark: Bool) {
    (self.html, self.dark) = (html, dark)
    super.init(nibName: nil, bundle: nil)
    // The name is somebody's text: nothing in it may turn the line round, break it or push the button away.
    title = String(String(String.UnicodeScalarView(bot.unicodeScalars.filter {
      ![.control, .lineSeparator, .paragraphSeparator].contains($0.properties.generalCategory) && !$0.properties.isBidiControl
    })).prefix(40))
    navigationItem.leftBarButtonItem = UIBarButtonItem(
      title: "Готово", primaryAction: UIAction { [weak self] _ in self?.done() })
  }

  required init?(coder: NSCoder) { nil }

  override func viewDidLoad() {
    super.viewDidLoad()
    view.backgroundColor = .systemBackground
    contentUnavailableConfiguration = UIContentUnavailableConfiguration.loading()
    NotificationCenter.default.addObserver(self, selector: #selector(keyboard), name: UIResponder.keyboardWillShowNotification, object: nil)
    ask()
    // Before iOS 26 WebKit takes the rules, but does not apply them to `preconnect`.
    guard #available(iOS 26, *), let rules = WKContentRuleListStore.default() else { return end(.broken) }
    rules.compileContentRuleList(
      forIdentifier: "nomadhub-card",
      encodedContentRuleList: #"[{"trigger":{"url-filter":".*"},"action":{"type":"block"}}]"#
    ) { [weak self] list, error in
      guard let self, state == .opening else { return }
      guard let list, error == nil, let web = guarded(by: list) else { return end(.broken) }
      show(web)
      web.loadHTMLString(page(), baseURL: nil)
    }
  }

  /// A web view that can reach nothing, or none.
  private func guarded(by rules: WKContentRuleList) -> WKWebView? {
    let settings = WKWebViewConfiguration()
    settings.userContentController.add(rules)
    let store = WKWebsiteDataStore.nonPersistent()
    // What the rules might miss is asked of a proxy that cannot be. No iPhone has 127.0.0.2, so no program can listen
    // there, and what is sent to it stays on the phone. A port of our own would be lost each time iOS puts the app to sleep.
    // Shown on a Mac's network stack: a name, a neighbour and an outside address are not reached past it, the machine's own
    // addresses are. To those the rules let no `preconnect`; a link into a new window they do let, and only the cage stops it.
    var proxy = ProxyConfiguration(socksv5Proxy: .hostPort(host: "127.0.0.2", port: 9))
    proxy.allowFailover = false
    proxy.excludedDomains = []
    store.proxyConfigurations = [proxy]
    settings.websiteDataStore = store
    let web = WKWebView(frame: view.bounds, configuration: settings)
    web.navigationDelegate = self
    web.uiDelegate = self
    web.allowsLinkPreview = false
    let stands = web.configuration.websiteDataStore
    guard !stands.isPersistent, stands.proxyConfigurations.count == 1,
      stands.proxyConfigurations.allSatisfy({ proxy in
        var exceptions = !proxy.matchDomains.isEmpty // and `excludedDomains` reads this same list, so the other is asked of C
        nw_proxy_config_enumerate_excluded_domains(proxy._nw) { _ in exceptions = true }
        return !proxy.allowFailover && !exceptions
      }) else { return nil }
    return web
  }

  private func show(_ web: WKWebView) {
    self.web = web
    let line = UIView() // where the app ends and the card begins; in the page it would scroll away
    line.backgroundColor = .opaqueSeparator
    line.translatesAutoresizingMaskIntoConstraints = false
    view.addSubview(line)
    web.alpha = 0 // until it is live
    web.isOpaque = false
    web.translatesAutoresizingMaskIntoConstraints = false
    view.addSubview(web)
    let touches = UITapGestureRecognizer() // recognizes nothing, only sees them
    touches.delegate = self
    web.addGestureRecognizer(touches)
    let safe = view.safeAreaLayoutGuide
    NSLayoutConstraint.activate([
      line.topAnchor.constraint(equalTo: safe.topAnchor), line.heightAnchor.constraint(equalToConstant: 1),
      line.leadingAnchor.constraint(equalTo: view.leadingAnchor), line.trailingAnchor.constraint(equalTo: view.trailingAnchor),
      web.topAnchor.constraint(equalTo: line.bottomAnchor), web.bottomAnchor.constraint(equalTo: view.bottomAnchor),
      web.leadingAnchor.constraint(equalTo: safe.leadingAnchor), web.trailingAnchor.constraint(equalTo: safe.trailingAnchor),
    ])
  }

  override func viewDidAppear(_ animated: Bool) {
    super.viewDidAppear(animated)
    answer?(true)
    answer = nil
  }

  func gestureRecognizer(_ gesture: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
    (touched, keyboards) = (true, 0)
    return false
  }

  /// WebKit shows its own small windows over the card: a list, a date, a color, a bubble with the card's words. One for each
  /// touch of the card: they take the first press on "Готово", so a card that opens the next by itself could not be closed.
  private func admits(_ other: UIViewController) -> Bool {
    guard touched, window?.presentingViewController == nil else { calm(); return false }
    (touched, window) = (false, other)
    if other.modalPresentationStyle == .popover, let bar = navigationController?.navigationBar,
      let over = other.popoverPresentationController { over.passthroughViews = [bar] + (over.passthroughViews ?? []) } // first: the card's own view reaches under the bar
    return true
  }
  /// Each field that takes the focus brings the keyboard anew. Many in a row, and iOS has no time left for a press on "Готово".
  @objc private func keyboard() {
    guard UIApplication.shared.applicationState == .active else { return } // it comes back with the app
    keyboards += 1
    if keyboards >= 20 { touched = false; web?.endEditing(true) } // at once: a queued block waits behind all that WebKit has gathered
  }
  override func viewWillTransition(to size: CGSize, with coordinator: UIViewControllerTransitionCoordinator) {
    super.viewWillTransition(to: size, with: coordinator)
    coordinator.animate(alongsideTransition: nil) { [weak self] _ in self?.keyboards = 0 } // the phone was turned
  }
  /// Takes the focus away. While a field has it, WebKit lets the card's code open the next one; without it only a touch does.
  /// Must stay on the main queue: calling endEditing inside WebKit's own present(_:) hangs iOS 26.5 on a focus burst.
  private func calm() {
    DispatchQueue.main.async { [weak self] in
      guard let self, !touched else { return }
      web?.endEditing(true)
    }
  }
  // WebKit asks the card for a list and a bubble, and the topmost screen for a date, a color and a list of many choices.
  override func present(_ other: UIViewController, animated: Bool, completion: (() -> Void)? = nil) {
    if admits(other) { super.present(other, animated: animated, completion: completion) }
  }
  private final class Screen: UINavigationController {
    // While the card lives, or WebKit would ask the window on top for the next one, past us.
    override var presentedViewController: UIViewController? { (viewControllers.first as? NomadHubCard)?.web == nil ? super.presentedViewController : nil }
    override func present(_ other: UIViewController, animated: Bool, completion: (() -> Void)? = nil) {
      if let card = viewControllers.first as? NomadHubCard, card.admits(other) { super.present(other, animated: animated, completion: completion) }
    }
  }

  // MARK: How the card is

  private func ask() {
    let pause = state == .opening ? 0.2 : 1
    DispatchQueue.main.asyncAfter(deadline: .now() + pause) { [weak self] in
      guard let self, state == .opening || state == .live else { return }
      // In the background iOS stops the card, and a call may keep this app awake: neither says anything of the card.
      guard UIApplication.shared.applicationState != .background else { return ask() }
      unanswered += pause
      // WebKit itself may be slow to start; from then on the card has five seconds.
      guard unanswered <= (loaded ? 5 : 10) else { return end(.silent) }
      if loaded {
        asked += 1
        web?.evaluateJavaScript("ask(\(asked))") { [weak self] said, _ in self?.heard(said) }
      }
      ask()
    }
  }

  /// Our page is asked, but a card may have found its way there: known words only, and numbers within their limits.
  private func heard(_ said: Any?) {
    guard state == .opening || state == .live, let said else { return } // no answer is not a wrong one: time runs on
    guard let said = said as? [Any], said.count == 2, let word = said[0] as? String, let pong = said[1] as? Int,
      (0...asked).contains(pong), ["opening", "live"].contains(word) else { return end(.broken) }
    if pong > answered { (answered, unanswered) = (pong, 0) }
    guard word == "live", state == .opening else { return }
    guard opened == 2 else { return end(.broken) } // a delegate nobody asked
    (state, unanswered) = (.live, 0) // the card just spoke; a slow start before the first pong is not silence
    contentUnavailableConfiguration = nil
    web?.alpha = 1
  }

  private func end(_ how: State) {
    guard state == .opening || state == .live else { return }
    state = how
    web?.stopLoading()
    web?.removeFromSuperview()
    web = nil
    // Its loop runs on after it is closed, and another would take one more core. Closed while it is silent for two seconds
    // already, it is such a card too; a slow one that a person did not wait for is not.
    if how == .silent ? opened > 0 : how == .closed && loaded && unanswered > 2 { Self.silent.insert(html.hashValue) }
    guard how != .closed else { return }
    var message = UIContentUnavailableConfiguration.empty()
    message.text = how == .broken ? "Карточка не открылась." : "Карточка не отвечает."
    message.secondaryText = how == .broken ? "Числа — на картинке в сообщении." : "Закройте её и сверните приложение на минуту: иначе она тратит батарею."
    contentUnavailableConfiguration = message
  }

  func done() {
    end(.closed)
    answer?(false)
    (answer, Self.shown) = (nil, nil)
    navigationController?.presentingViewController?.dismiss(animated: true) // and whatever stands over the card
  }

  // MARK: What WebKit asks of the app

  func webView(
    _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void
  ) {
    let ours = opened < 2 && action.request.url?.absoluteString == ["about:blank", "about:srcdoc"][opened]
    if ours { (opened, unanswered) = (opened + 1, 0) } // WebKit began late, the card did not
    decisionHandler(ours ? .allow : .cancel)
  }

  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { (loaded, unanswered) = (true, 0) }
  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { end(.silent) }

  func webView(
    _ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo,
    type: WKMediaCaptureType, decisionHandler: @escaping @MainActor @Sendable (WKPermissionDecision) -> Void
  ) { decisionHandler(.deny) }

  @available(iOS 18.4, *)
  func webView(
    _ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
    completionHandler: @escaping @MainActor @Sendable ([URL]?) -> Void
  ) { completionHandler(nil) }

  // MARK: The pages

  /// Our own page around the cage. It keeps what it hears until the app asks.
  private func page() -> String {
    """
    <!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
    \(Self.policy)<style>:root{color-scheme:light dark}html,body{margin:0;height:100%}iframe{display:block;width:100%;min-height:100%;border:0}</style>
    <body><script>
    const { port1, port2 } = new MessageChannel(), frame = document.createElement("iframe");
    let word = "opening", asked = 0, pong = 0;
    const whole = (n, from, to) => Number.isInteger(n) && n >= from && n <= to;
    port1.onmessage = ({ data }) => {
      if (data?.type === "ready" && word === "opening") word = "live";
      if (data?.type === "error") word = "error";
      if (data?.type === "height" && whole(data.value, 120, 2000)) frame.style.height = data.value + "px";
      if (data?.type === "pong" && whole(data.n, pong, asked)) pong = data.n;
    };
    const ask = (n) => {
      port1.postMessage({ type: "ping", n: asked = n });
      return [word, pong];
    };
    addEventListener("message", function start(event) {
      if (event.source !== frame.contentWindow || event.data !== "ready") return;
      removeEventListener("message", start);
      if (frame.contentDocument) return void (word = "error"); // we can see into it, so it can see us
      frame.contentWindow.postMessage(\(Self.text("const CARD = \(Self.text(html)), THEME = \(Self.text(Self.theme(dark: dark)));\n\(Self.frame)\n")), "*", [port2]);
    });
    addEventListener("securitypolicyviolation", () => word = "error"); // the card tried to go elsewhere, and its frame is lost
    frame.sandbox = "allow-scripts";
    frame.srcdoc = \(Self.text(Self.cage));
    document.body.append(frame);
    </script>
    """
  }

  /// A string as JavaScript writes it, which can end no script of the page it is put into.
  private static func text(_ string: String) -> String {
    String(decoding: try! JSONEncoder().encode(string), as: UTF8.self).replacingOccurrences(of: "<", with: "\\u003c")
  }

  /// The first of the cage's two policies: nothing that has an address.
  private static var policy: Substring { cage[cage.range(of: "<meta http-equiv")!.lowerBound..<cage.ranges(of: "<meta http-equiv")[1].lowerBound] }

  /// The names are Orca's (contracts/card.md of the bridge). Plain colours: a card may read them for a canvas.
  private static let colors = [
    "background": ("fff", "1a1a1a"), "foreground": ("171717", "f2f2f2"), "card": ("fff", "242424"),
    "card-foreground": ("171717", "f2f2f2"), "muted": ("f5f5f5", "2e2e2e"), "muted-foreground": ("737373", "a3a3a3"),
    "border": ("d4d4d4", "3a3a3a"), "primary": ("171717", "f2f2f2"), "primary-foreground": ("fff", "1a1a1a"),
    "accent": ("f0f0f0", "333"), "accent-foreground": ("171717", "f2f2f2"), "destructive": ("dc2626", "ff6b6b"),
    "chart-1": ("2563eb", "8ec1ff"), "chart-2": ("15803d", "7fd6a4"), "chart-3": ("b45309", "ffc46b"),
    "chart-4": ("7c3aed", "d3a4ff"), "chart-5": ("be123c", "ff9d9d"),
  ]
  private static func theme(dark: Bool) -> String {
    ":root{color-scheme:\(dark ? "dark" : "light");--radius:10px;--font-sans:-apple-system,system-ui,sans-serif;"
      + "--font-mono:ui-monospace,Menlo,monospace;" + colors.map { "--\($0.key):#\(dark ? $0.value.1 : $0.value.0)" }.joined(separator: ";") + "}"
  }

  // Both are the bridge's, letter for letter (CAGE of card-view.ts and card-frame.js); test/apply.test holds their sums.
  static let cage = #"""
<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; frame-src 'none'; worker-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-mCMfcWCxfJLZpq745C0dovRQ/zsujuD3f7KC57Hb+X8=' 'unsafe-eval'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; frame-src 'none'; worker-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"><body><script>(() => {
  for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection"]) if (!delete globalThis[name] || name in globalThis) return;
  const host = parent;
  addEventListener("message", function start(event) {
    if (event.source !== host) return;
    removeEventListener("message", start);
    event.stopImmediatePropagation();
    new Function("port", event.data)(event.ports[0]);
  });
  // ready only if the policy is there to refuse this
  addEventListener("securitypolicyviolation", () => host.postMessage("ready", "*"), { once: true });
  new Image().src = "http://policy.invalid/";
})()</script>
"""#
  static let frame = #"""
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
"""#
}
