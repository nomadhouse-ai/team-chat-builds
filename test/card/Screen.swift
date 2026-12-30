import UIKit
import WebKit

/// The screen of the card: what the app draws around it, what stands over it, and what the app is told of it. The stand
/// has no finger here: it asks the window on what a press on "Готово" would fall, and calls `done()` as the button does.
/// The presses themselves are in PHONE.md.
extension Runner {
  static let screen = ["bubble", "no-bubble", "over", "early", "answers", "name", "line", "busy-death", "once", "unbegun", "pickers"]

  func look(_ what: String) async {
    let animated = UIView.areAnimationsEnabled // all of it as a person has it: a screen on its way is what may go wrong
    UIView.setAnimationsEnabled(true)
    switch what {
    // WebKit keeps a bubble until the page is drawn again and does not ask for that itself, so the card asks for a frame
    case "bubble": await bubble(what, card("i.setCustomValidity('Sample words');setTimeout(()=>{i.reportValidity();requestAnimationFrame(()=>{})},1500)", "<div style='height:180px'></div><input id=i value=x>"))
    // the system has words of its own for a field that has to be filled in
    case "no-bubble": await bubble(what, card("setTimeout(()=>{i.reportValidity?.();requestAnimationFrame(()=>{})},1500)", "<div style='height:180px'></div><input id=i required>"))
    case "over": await over()
    case "early": await early()
    case "answers": await answers()
    case "name": await name()
    case "line": await line()
    case "busy-death": await busyDeath()
    case "once": await once()
    case "unbegun": await unbegun()
    default: for (kind, field) in pickers { await picker(kind, field) }
    }
    UIView.setAnimationsEnabled(animated)
  }

  /// The screens over the stand's own, the card's first.
  private func screens() -> [String] {
    sequence(first: parent, next: \.presentedViewController).dropFirst().map { "\(type(of: $0))" }
  }
  /// Presses "Готово" and tells which screens are still there after five seconds.
  private func left(after card: Card) async -> [String] {
    card.done()
    for _ in 0..<100 where parent.presentedViewController != nil { await Self.pause(0.05) }
    let left = screens()
    while parent.presentedViewController != nil { parent.dismiss(animated: false); await Self.pause(0.05) }
    return left
  }
  /// What a press on "Готово" falls on.
  private func button(_ card: Card) -> (there: Bool, what: String) {
    guard let bar = card.navigationController?.navigationBar else { return (false, "no bar") }
    let hit = bar.window?.hitTest(bar.convert(CGPoint(x: 50, y: bar.bounds.midY), to: nil), with: nil)
    return (hit.map { $0.isDescendant(of: bar) && $0 !== bar } ?? false, hit.map { "\(type(of: $0))" } ?? "nothing")
  }

  /// WebKit shows a small window with the card's words over the whole app, and nobody has to press anything for it.
  private func bubble(_ way: String, _ html: String) async {
    guard let (card, _) = await live(html, for: way) else { return }
    await Self.pause(0.7)
    let before = button(card)
    for _ in 0..<60 where screens().count < 2 { await Self.pause(0.1) }
    await Self.pause(0.5)
    let over = Array(screens().dropFirst()), after = button(card)
    say(["way": way, "state": card.word, "above": over, "button before": before.there, "button": after.there, "falls on": after.what,
      "left": await left(after: card)])
  }

  private func over() async {
    guard let (card, _) = await live("<p>a</p>", for: "over") else { return }
    await Self.pause(0.7)
    card.navigationController?.present(UIViewController(), animated: true)
    await Self.pause(1)
    say(["way": "over", "state": card.word, "above": Array(screens().dropFirst()), "left": await left(after: card)])
  }

  /// "Готово" while the card is still on its way in.
  private func early() async {
    var all: [[String]] = []
    for pause in [0, 0.1, 0.3] {
      guard let card = open("<p>a</p>") else { return say(["way": "early", "state": "refused"]) }
      if pause > 0 { await Self.pause(pause) }
      all.append(await left(after: card))
    }
    say(["way": "early", "state": "closed", "left": all.flatMap { $0 }])
  }

  /// The app is told `true` when the card is there, and once; another card at once after "Готово" is not there.
  private func answers() async {
    var told: [String: [Bool]] = [:], there: [String: Bool] = [:]
    func open(_ name: String, _ html: String) -> Card? { self.open(html) { told[name, default: []].append($0) } }
    func look(_ name: String, _ card: Card?) async {
      await Self.pause(1.5)
      there[name] = card?.viewIfLoaded?.window != nil
    }
    let first = open("first", "<p>a</p>")
    let early = told["first"] != nil
    await look("first", first)
    await look("beside the first", open("beside the first", "<p>b</p>"))
    first?.done()
    await look("at once after", open("at once after", "<p>c</p>"))
    if let card = parent.presentedViewController?.children.first as? Card { await shut(card) }
    await look("too long", open("too long", String(repeating: "a", count: 128 * 1024 + 1)))
    say(["way": "answers", "state": "closed", "before it was there": early, "told": told, "there": there])
    while parent.presentedViewController != nil { parent.dismiss(animated: false); await Self.pause(0.05) }
  }

  /// The name of the sender is somebody's text too.
  private func name() async {
    guard let card = open("<p>a</p>", bot: "Helper \u{202E}enoD\u{2028}\u{7}\n\u{2066}" + String(repeating: "x", count: 60)) else { return say(["way": "name", "state": "refused"]) }
    say(["way": "name", "state": "closed", "title": card.title ?? "none", "left": await left(after: card)])
  }

  /// The line between the app and the card: how light the rows of the screen are there, 255 is white. The card is white at that edge.
  private func line() async {
    guard let (card, _) = await live("<div style='height:1400px;padding:300px 40px 0'>Sample</div>", for: "line", dark: false) else { return }
    await Self.pause(1)
    func rows() -> [Int] {
      guard let window = card.view.window else { return [] }
      let top = card.view.convert(CGPoint(x: 0, y: card.view.safeAreaInsets.top), to: nil).y
      let image = UIGraphicsImageRenderer(bounds: CGRect(x: 4, y: top - 2, width: 1, height: 8)).image { _ in
        window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
      }.cgImage!
      var grey = [UInt8](repeating: 0, count: image.width * image.height)
      CGContext(data: &grey, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width,
        space: CGColorSpaceCreateDeviceGray(), bitmapInfo: 0)?.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
      return stride(from: 0, to: grey.count, by: image.width).map { Int(grey[$0]) }
    }
    let still = rows()
    card.web?.scrollView.setContentOffset(CGPoint(x: 0, y: 250), animated: false)
    await Self.pause(0.7)
    say(["way": "line", "state": card.word, "scrolled": Int(card.web?.scrollView.contentOffset.y ?? 0), "still": still, "moved": rows()])
    await shut(card)
  }

  /// The system takes the process away while the card is at work: a question of the app is then left without an answer.
  private func busyDeath() async {
    guard let (card, _) = await live(card("setTimeout(()=>{const t=Date.now();while(Date.now()-t<4500);},700)"), for: "busy-death") else { return }
    await Self.pause(3)
    let before = card.word, pid = process(card)
    if pid > 1 { kill(pid, SIGKILL) }
    guard await wait(card, past: "live", for: "busy-death") != nil else { return }
    say(["way": "busy-death", "before": before, "pid": pid > 1, "state": card.word])
    await shut(card)
  }

  /// A card that stopped answering does not open a second time: its first loop may still run. Another card does, and so
  /// does one that was only closed.
  private func once() async {
    func opens(_ html: String) async -> Bool {
      var told: Bool?
      let card = open(html, same: true) { told = $0 }
      for _ in 0..<100 where told == nil { await Self.pause(0.05) }
      if let card { await shut(card) }
      return told ?? false
    }
    let loops = card("setTimeout(()=>{for(;;);},700)", "<!--once-->"), dies = "<p>a</p><!--dies once-->", other = "<p>a</p><!--other-->"
    var words: [String: String] = [:]
    for (name, html) in [("loops", loops), ("dies", dies)] {
      guard let (card, _, _) = await begun(html, for: "once", same: true) else { return }
      let pid = process(card)
      if name == "dies", pid > 1 { kill(pid, SIGKILL) }
      guard await wait(card, past: "live", for: "once") != nil else { return }
      words[name] = card.word
      await shut(card)
      if pid > 1 { kill(pid, SIGKILL) }
    }
    say(["way": "once", "state": "closed", "ended": words, "loops again": await opens(loops), "dies again": await opens(dies),
      "other": await opens(other), "other again": await opens(other)])
  }

  /// WebKit did not start in time, so this card has done nothing: it may be opened again.
  private func unbegun() async {
    let html = "<p>a</p><!--unbegun-->"
    guard let card = open(html, same: true) else { return say(["way": "unbegun", "state": "refused"]) }
    guard await wait(card, past: "opening", for: "unbegun") != nil else { return }
    let (word, pages) = (card.word, card.opened)
    await shut(card)
    let next = open(html, same: true)
    say(["way": "unbegun", "state": word, "opened": pages, "again": next != nil])
    if let next { await shut(next) }
  }

  /// What an honest card needs still opens. Nobody presses here, so WebKit is told that a field may open by itself.
  private func picker(_ kind: String, _ field: String) async {
    guard let (card, _) = await live("<style>select,input{width:300px;height:60px}</style>\(field)", for: kind), let web = card.web else { return }
    await Self.pause(0.7)
    let eager = Eager()
    web.perform(NSSelectorFromString("_setInputDelegate:"), with: eager)
    web.becomeFirstResponder()
    if let frame = await eager.frame(in: web) {
      _ = try? await web.evaluateJavaScript("document.querySelector('select,input').focus();1", in: frame, contentWorld: .page)
    }
    for _ in 0..<60 where screens().count < 2 { await Self.pause(0.05) }
    await Self.pause(0.5)
    say(["way": kind, "state": card.word, "above": Array(screens().dropFirst()), "left": await left(after: card)])
  }
}

private let pickers = [("select", "<select><option>one<option>two</select>"), ("date", "<input type=date>")]

/// Private calls of WebKit, and only here.
@MainActor private final class Eager: NSObject {
  @objc(_webView:decidePolicyForFocusedElement:) func policy(_ web: WKWebView, _ element: AnyObject) -> Int { 1 } // allow
  @objc(_webView:focusShouldStartInputSession:) func start(_ web: WKWebView, _ element: AnyObject) -> Bool { true }

  /// The frame of the card in the page around it.
  func frame(in web: WKWebView) async -> WKFrameInfo? {
    await withCheckedContinuation { done in
      let hear: @convention(block) (NSObject?) -> Void = { tree in
        let inner = (tree?.value(forKey: "childFrames") as? [NSObject])?.first
        done.resume(returning: inner?.value(forKey: "info") as? WKFrameInfo)
      }
      web.perform(NSSelectorFromString("_frames:"), with: hear)
    }
  }
}
