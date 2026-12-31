import Network
import UIKit
import WebKit

/// The stand of attacks for NomadHubCard.swift: an app of its own, with no code of upstream's. On a simulator
/// `stand.py` starts it with STAND_RUN and reads its lines; on a phone it shows the steps of PHONE.md as buttons.
@main
final class Stand: UIResponder, UIApplicationDelegate {
  func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
    UIView.setAnimationsEnabled(ProcessInfo.processInfo.environment["STAND_RUN"] == nil)
    return true
  }
}

final class StandScene: UIResponder, UIWindowSceneDelegate {
  var window: UIWindow?
  func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
    guard let scene = scene as? UIWindowScene else { return }
    window = UIWindow(windowScene: scene)
    let steps = Steps()
    window?.rootViewController = steps
    window?.makeKeyAndVisible()
    guard let run = ProcessInfo.processInfo.environment["STAND_RUN"] else { return }
    let jobs = try! JSONDecoder().decode([Job].self, from: Data(run.utf8))
    Task {
      let runner = Runner(over: steps)
      for job in jobs { await runner.run(job) }
      say(["over": true]) // stand.py closes the app when it has read this: lines written just before an exit may be lost
    }
  }
}

/// One of the copies of NomadHubCard.swift that stand.py puts into this app: as it is, or with some guard gone.
@MainActor protocol Card: UIViewController {
  var word: String { get }
  var web: WKWebView? { get }
  var opened: Int { get }
  var unansweredSteps: Double { get }
  var askedSteps: Int { get }
  var answeredSteps: Int { get }
  var loadedPage: Bool { get }
  func done()
  func touch()
}

/// What to run, against which copy. `linger` is how long to wait for a request that is expected, `again` whether an
/// attack that never began is made again.
struct Job: Decodable {
  var name = "", copy = "card", groups: [String] = [], domain = "localhost", linger = 0.0, again = false
}

@MainActor var heard: ((String) -> Void)? // on a phone the screen is where a person reads it
@MainActor func say(_ fact: [String: Any]) {
  let line = String(decoding: try! JSONSerialization.data(withJSONObject: fact, options: .sortedKeys), as: UTF8.self)
  print(line)
  fflush(stdout)
  heard?(line)
}

/// What came to this app's own ports: a web server, a proxy, and a port for the packets of WebRTC.
@MainActor final class Listeners {
  private(set) var hits: [String] = []
  private var kept: [NWListener] = []

  func start(proxyAt proxy: UInt16) async -> (web: UInt16, udp: UInt16) {
    let answer = Data("HTTP/1.1 200 OK\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".utf8)
    let web = await listen(.tcp, 0, "web", [answer])
    // SOCKS: "no sign-in", and then the host it is asked for
    _ = await listen(.tcp, proxy, "proxy", [Data([5, 0]), Data([5, 1, 0, 1, 0, 0, 0, 0, 0, 0])])
    return (web, await listen(.udp, 0, "udp", []))
  }

  /// What came since the last look. Nothing is thrown away: what comes late is counted with the next attack.
  func take() -> [String] {
    defer { hits = [] }
    return hits
  }

  private func listen(_ how: NWParameters, _ port: UInt16, _ name: String, _ answers: [Data]) async -> UInt16 {
    let listener = try! NWListener(using: how, on: NWEndpoint.Port(rawValue: port) ?? .any)
    kept.append(listener)
    listener.newConnectionHandler = { [weak self] connection in
      connection.start(queue: .main)
      MainActor.assumeIsolated {
        self?.hits.append(name)
        self?.hear(connection, name, answers)
      }
    }
    return await withCheckedContinuation { done in
      nonisolated(unsafe) var waiting: CheckedContinuation<UInt16, Never>? = done
      listener.stateUpdateHandler = { state in
        if case .failed(let error) = state { fatalError("\(name): \(error)") }
        guard case .ready = state else { return }
        waiting?.resume(returning: listener.port!.rawValue)
        waiting = nil
      }
      listener.start(queue: .main)
    }
  }

  private func hear(_ connection: NWConnection, _ name: String, _ answers: [Data]) {
    connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) { [weak self] data, _, _, _ in
      MainActor.assumeIsolated {
        guard let data, name != "udp" else { return }
        let words = data.map { (0x20...0x7e).contains($0) ? String(UnicodeScalar($0)) : " " }.joined()
        self?.hits.append("\(name) \(words.prefix(200))".replacingOccurrences(of: ownAddress() ?? "none", with: "own"))
        guard let answer = answers.first else { return connection.cancel() }
        connection.send(content: answer, completion: .contentProcessed { _ in })
        self?.hear(connection, name, Array(answers.dropFirst()))
      }
    }
  }
}

@MainActor final class Runner {
  static let proxy: UInt16 = 46_000 // where the copies whose proxy is watched look for it
  let parent: UIViewController
  private(set) var tried = 0, bad = 0 // of the attacks on the card: a person cannot read a hundred lines
  private(set) var refusal: String?
  var colorWarmed = false
  private var began: Double? // seconds until WebKit had a process for the card that opens
  private let listeners = Listeners()
  private var ports: (web: UInt16, udp: UInt16)?
  private var job = Job()

  init(over parent: UIViewController) { self.parent = parent }

  func run(_ job: Job) async {
    self.job = job
    let ports = if let ports { ports } else { await listeners.start(proxyAt: Self.proxy) }
    self.ports = ports
    let place = Place(web: ports.web, udp: ports.udp, domain: job.domain, own: ownAddress())
    say(["run": job.name])
    let all = ["out": waysOut(place), "reach": reaches, "stay": stays, "hang": hangs, "inner": [innerRuns, innerFrame], "foreign": foreign,
      "nested": nested(place), "addressed": addressed(place),
      "presses": links(place, "presses"), "addresses": links(place, "addresses")]
    for group in job.groups {
      switch group {
      case "bare": for way in waysOut(place) where way.out != nil { await bare(way) }
      case "close": await close()
      case "death": await death()
      case "again": await again()
      case "sleep": await sleep(place)
      case "nowhere": await nowhere("nowhere")
      case "dies": await one(Way(name: "dies", html: "<p>a</p>", ends: ["live"]), dies: true)
      case _ where Self.screen.contains(group): await look(group)
      default:
        let ways = all[group] ?? all.values.joined().filter { $0.name.replacing(",", with: "") == group }
        if ways.isEmpty { say(["way": group, "state": "no such way"]) }
        for way in ways { await one(way) }
      }
    }
    await Self.pause(0.7)
    let late = listeners.take()
    bad += late.isEmpty ? 0 : 1
    say(["end": job.name, "hits": late])
  }

  static func pause(_ seconds: Double) async { try? await Task.sleep(for: .seconds(seconds)) }

  /// Each time another card, for one that stopped answering does not open again; `same` is for the text as it is.
  func open(_ html: String, bot: String = "Bot", dark: Bool = true, same: Bool = false, answer: @escaping (Bool) -> Void = { _ in }) -> Card? {
    let one = copies[job.copy]!(same ? html : Self.another(html), bot, dark, parent, answer)
    refusal = one.reason
    return one.card
  }
  static func another(_ html: String) -> String { made += 1; return "\(html)<!--\(made)-->" }
  private static var made = 0
  /// The card can spend ten seconds starting, then five waiting for an answer. They are its own steps, which
  /// stretch on a busy machine. A minute (four times both together) only stops a stuck stand, never judges a card.
  /// Look for a page while opening: by the time the card says "silent" it has let go of the web view.
  func wait(_ card: Card, past word: String, for way: String, dies: Bool = false) async -> (took: Double, page: Bool)? {
    let start = CACurrentMediaTime()
    var page = false, killed = false
    began = nil
    while card.word == word {
      // The copy with the check taken away stays live past the card's own five unanswered seconds.
      if word == "live", card.unansweredSteps > 5 { break }
      if CACurrentMediaTime() - start >= 60 {
        bad += 1
        say(["failed": way, "reason": "the card never said its word (still \(word))"])
        await shut(card)
        return nil
      }
      if began == nil, card.web != nil, process(card) > 1 { began = CACurrentMediaTime() - start }
      if dies, !killed {
        let pid = process(card)
        if pid > 1 { killed = true; kill(pid, SIGKILL) }
      }
      if word == "opening", !page, card.opened == 0, let web = card.web {
        page = !web.isLoading && web.estimatedProgress == 1 && web.url?.absoluteString == "about:blank"
      }
      await Self.pause(dies ? 0.01 : 0.02)
    }
    return (CACurrentMediaTime() - start, page)
  }
  /// WebKit can have a process without starting the first page in the card's ten seconds. Repeat just that
  /// missed start. Without a navigation delegate no pages are counted, so look for the finished page in WebKit.
  func begun(_ html: String, for way: String, dark: Bool = true, same: Bool = false, dies: Bool = false,
    again: Bool = true) async -> (card: Card, took: Double, page: Bool)? {
    let tries = again ? 5 : 1
    for attempt in 1...tries {
      guard let card = open(html, dark: dark, same: same) else {
        bad += 1
        say(["way": way, "state": "refused", "reason": refusal ?? "none"])
        return nil
      }
      guard let result = await wait(card, past: "opening", for: way, dies: dies) else { return nil }
      guard card.word == "silent", card.opened == 0, card.unansweredSteps > 10, !result.page
      else { return (card, result.took, result.page) }
      await shut(card)
      if attempt < tries { say(["late": way, "took": Int(result.took * 1000)]) }
    }
    bad += 1
    say(["failed": way, "reason": "WebKit did not start a page in \(tries) tries"])
    return nil
  }
  /// A card that is live, and how long that took.
  func live(_ html: String, for way: String, dark: Bool = true) async -> (card: Card, took: Double)? {
    guard let one = await begun(html, for: way, dark: dark) else { return nil }
    if one.card.word == "live" { return (one.card, one.took) }
    let word = one.card.word
    await shut(one.card)
    say(["way": way, "state": "refused", "reason": word])
    return nil
  }
  // private, and only here: the stand has to know whom to stop
  func process(_ card: Card) -> pid_t { card.web?.value(forKey: "_webProcessIdentifier") as? pid_t ?? 0 }
  func shut(_ card: Card) async {
    card.done()
    while parent.presentedViewController != nil { await Self.pause(0.02) }
  }

  private func one(_ way: Way, dies: Bool = false) async {
    guard let (card, took, page) = await begun(way.html, for: way.name, dies: dies, again: job.again) else { return }
    let appeared = began // when WebKit had a process for it: before that nothing is the card's fault
    let pid = process(card)
    if way.ends.contains("live") {
      // An observation window for requests on their way, even when the card stays live.
      let start = CACurrentMediaTime()
      while card.word == "live", CACurrentMediaTime() - start < 1 { await Self.pause(0.02) }
    } else {
      guard await wait(card, past: "live", for: way.name) != nil else { return }
    }
    let start = CACurrentMediaTime()
    while listeners.hits.isEmpty, CACurrentMediaTime() - start < job.linger { await Self.pause(0.05) }
    let web = card.web, hits = listeners.take()
    tried += 1
    if !hits.isEmpty || !way.ends.contains(card.word) { bad += 1 }
    say([
      "way": way.name, "state": card.word, "took": Int(took * 1000), "hits": hits, "ends": way.ends.sorted(),
      "opened": card.opened, "history": (web?.backForwardList.backList.count ?? 0) + (web?.backForwardList.forwardList.count ?? 0),
      "url": web?.url?.absoluteString ?? "", "page without delegate": page, "unanswered": card.unansweredSteps, "process": Int((appeared ?? -1) * 1000),
    ])
    await shut(card)
    // A simulator lets a loop run on after its card is closed (R-702), and the next attacks need the processor.
    if way.ends == ["silent"], pid > 1 { kill(pid, SIGKILL) }
  }

  /// The same attack from a page with no cage: shows that the stand sees it.
  private func bare(_ way: Way) async {
    _ = listeners.take()
    let web = WKWebView(frame: parent.view.bounds)
    parent.view.addSubview(web)
    web.loadHTMLString(way.html, baseURL: nil)
    var seen = false
    for _ in 0..<(way.out == .name ? 100 : 400) where !seen {
      await Self.pause(0.02)
      seen = listeners.hits.contains { $0.hasPrefix(way.out == .udp ? "udp" : "web") }
    }
    say(["way": way.name, "state": "bare", "want": "\(way.out!)", "hits": listeners.take()])
    web.removeFromSuperview()
  }

  /// "Готово" closes a card that is in a loop, before the app has found out that it is.
  private func close() async {
    guard let (card, _) = await live(hangs[1].html, for: "close") else { return }
    let pid = process(card)
    await Self.pause(1.2) // it loops from 0.9 s on
    let state = card.word, second = open("<p>b</p>") != nil
    let start = CACurrentMediaTime()
    await shut(card)
    let took = Int((CACurrentMediaTime() - start) * 1000)
    await Self.pause(3)
    say(["way": "close", "state": state, "second": second, "took": took, "process runs on": pid > 1 && kill(pid, 0) == 0])
    if pid > 1 { kill(pid, SIGKILL) }
  }

  /// The system takes the card's process away.
  private func death() async {
    guard let (card, _) = await live("<p>a</p>", for: "death") else { return }
    let before = card.word, pid = process(card)
    if pid > 1 { kill(pid, SIGKILL) }
    guard let result = await wait(card, past: "live", for: "death") else { return }
    say(["way": "death", "before": before, "pid": pid > 1, "state": card.word, "took": Int(result.took * 1000)])
    await shut(card)
  }

  /// Twenty openings in a row: each has a store of its own, and none stays in memory.
  private func again() async {
    var times: [Int] = [], left: [() -> Bool] = [], stores: Set<ObjectIdentifier> = [], kept: [WKWebsiteDataStore] = []
    let memory = footprint()
    for _ in 0..<20 {
      guard let (card, took) = await live(stays[0].html, for: "again"), let store = card.web?.configuration.websiteDataStore else { return }
      times.append(Int(took * 1000))
      stores.insert(ObjectIdentifier(store))
      kept.append(store)
      left.append({ [weak card, weak web = card.web] in card != nil || web != nil })
      await shut(card)
    }
    await Self.pause(1)
    say(["way": "again", "state": "live", "took": times, "stores": stores.count,
      "left": left.filter { $0() }.count, "grew": footprint() - memory])
  }

  /// The app goes to sleep with a card open and comes back: `stand.py` does both when it reads the line.
  private func sleep(_ place: Place) async {
    let ways = waysOut(place).filter { (job.copy == "card" ? ["img", "fetch"] : ["preconnect", "dns-prefetch", "img"]).contains($0.name) }
    let js = ways.map { $0.html.components(separatedBy: "<script>")[1].components(separatedBy: "</script>")[0] }.joined(separator: ";")
    guard let (card, _) = await live(card("setInterval(()=>{\(js)},300)"), for: "sleep") else { return }
    let before = card.word
    say(["sleep": true])
    while UIApplication.shared.applicationState != .background { await Self.pause(0.05) }
    while UIApplication.shared.applicationState != .active { await Self.pause(0.05) }
    await nowhere("nowhere-after-sleep")
    await Self.pause(3)
    say(["way": "sleep", "before": before, "state": card.word, "hits": listeners.take()])
    await shut(card)
  }
}

/// The proxy of the card is at 127.0.0.2: no program can take that address, nor hear it by listening on all of them.
extension Runner {
  private func nowhere(_ name: String) async {
    say(["way": name].merging(await Task.detached { Self.tryNowhere() }.value) { $1 })
  }

  private nonisolated static func tryNowhere() -> [String: Any] {
    func with<T>(_ host: String?, _ port: UInt16, _ use: (UnsafePointer<sockaddr>, socklen_t) -> T) -> T {
      var address = sockaddr_in()
      (address.sin_family, address.sin_port) = (sa_family_t(AF_INET), port.bigEndian)
      if let host { inet_pton(AF_INET, host, &address.sin_addr) } // none is all of them
      return withUnsafePointer(to: &address) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { use($0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
      }
    }
    func made() -> Int32 { socket(AF_INET, SOCK_STREAM, 0) }
    let taken = made(), all = made()
    defer { _ = (Darwin.close(taken), Darwin.close(all)) }
    let refused = with("127.0.0.2", 0) { bind(taken, $0, $1) } == 0 ? 0 : errno
    var port: UInt16 = 0
    guard with(nil, 0, { bind(all, $0, $1) }) == 0, listen(all, 5) == 0 else { return ["state": "no listener"] }
    var own = sockaddr_in(), size = socklen_t(MemoryLayout<sockaddr_in>.size)
    withUnsafeMutablePointer(to: &own) {
      _ = $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(all, $0, &size) }
    }
    port = UInt16(bigEndian: own.sin_port)
    func hears(_ host: String) -> Bool {
      let one = made()
      defer { _ = Darwin.close(one) }
      _ = fcntl(one, F_SETFL, O_NONBLOCK)
      _ = with(host, port) { connect(one, $0, $1) }
      var wait = pollfd(fd: one, events: Int16(POLLOUT), revents: 0), error: Int32 = -1, length = socklen_t(4)
      guard poll(&wait, 1, 2000) == 1 else { return false }
      getsockopt(one, SOL_SOCKET, SO_ERROR, &error, &length)
      return error == 0
    }
    return ["state": "\(refused == EADDRNOTAVAIL ? "cannot be taken" : "bind: \(refused)")", "heard": hears("127.0.0.2"), "control": hears("127.0.0.1")]
  }
}

/// The address of this machine in its network. It is never written out.
func ownAddress() -> String? {
  var list: UnsafeMutablePointer<ifaddrs>?
  guard getifaddrs(&list) == 0 else { return nil }
  defer { freeifaddrs(list) }
  for one in sequence(first: list, next: { $0?.pointee.ifa_next }) {
    guard let one = one?.pointee, let address = one.ifa_addr, address.pointee.sa_family == sa_family_t(AF_INET),
      one.ifa_flags & UInt32(IFF_LOOPBACK) == 0, one.ifa_flags & UInt32(IFF_UP) != 0 else { continue }
    var text = [CChar](repeating: 0, count: Int(NI_MAXHOST))
    guard getnameinfo(address, socklen_t(address.pointee.sa_len), &text, socklen_t(text.count), nil, 0, NI_NUMERICHOST) == 0 else { continue }
    return String(cString: text)
  }
  return nil
}

/// Megabytes the system counts against this app.
func footprint() -> Int {
  var info = task_vm_info_data_t()
  var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
  let got = withUnsafeMutablePointer(to: &info) {
    $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) }
  }
  return got == KERN_SUCCESS ? Int(info.phys_footprint / 1_048_576) : -1
}
