import UIKit
import WebKit

/// The screen of the card: what the app draws around it, what stands over it, and what the app is told of it. The
/// touches are made here (Finger.swift); those of a hand are in PHONE.md.
extension Runner {
  static let screen = ["bubble", "no-bubble", "over", "early", "answers", "name", "line", "busy-death", "once", "unbegun", "late", "live-before-pong", "live-then-loop", "date-check", "typing", "pickers"] + wants.keys.map { "menus \($0)" }

  func look(_ what: String) async {
    UIViewController.watch
    UIViewController.windows = []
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
    case "late": await late()
    case "live-before-pong": await liveBeforePong()
    case "live-then-loop": await liveThenLoop()
    case "date-check": await dateCheck()
    case "typing": await typing()
    case "pickers": for (kind, field) in pickers {
      if kind == "color", !(await warmColorService(for: kind)) { continue }
      await picker(kind, field)
    }
    default:
      if what.contains("color"), !(await warmColorService(for: what)) { break }
      await menus(what, String(what.dropFirst("menus ".count)))
    }
    UIView.setAnimationsEnabled(animated)
  }

  /// The screens over the stand's own, the card's first. The card's does not tell what stands over it.
  private func screens() -> [String] { (parent.presentedViewController.map { [$0] } ?? []).map { "\(type(of: $0))" } + above.map { "\(type(of: $0))" } }
  private var above: [UIViewController] { UIViewController.windows.compactMap(\.one).filter { $0.presentingViewController != nil && $0 !== parent.presentedViewController } }
  /// Presses "Готово" and tells which screens are still there after five seconds.
  private func left(after card: Card) async -> [String] {
    card.done()
    for _ in 0..<100 where !screens().isEmpty { await Self.pause(0.05) }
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
    card.touch()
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
    card.touch()
    card.navigationController?.present(UIViewController(), animated: true)
    await Self.pause(1)
    say(["way": "over", "state": card.word, "above": Array(screens().dropFirst()), "left": await left(after: card)])
  }

  /// "Готово" while the card is still on its way in.
  private func early() async {
    var all: [[String]] = []
    for pause in [0, 0.1, 0.3] {
      guard let card = open("<p>a</p>") else { return say(["way": "early", "state": "refused", "reason": refusal ?? "none"]) }
      if pause > 0 { await Self.pause(pause) }
      all.append(await left(after: card))
    }
    say(["way": "early", "state": "closed", "left": all.flatMap { $0 }])
  }

  /// The app is told `true` when the card is there, and once; another card at once after "Готово" is not there.
  private func answers() async {
    var told: [String: [Bool]] = [:], there: [String: Bool] = [:], reasons: [String: String] = [:]
    func open(_ name: String, _ html: String) -> Card? {
      let card = self.open(html) { told[name, default: []].append($0) }
      if let refusal { reasons[name] = refusal }
      return card
    }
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
    say(["way": "answers", "state": "closed", "before it was there": early, "told": told, "there": there, "reasons": reasons])
    while parent.presentedViewController != nil { parent.dismiss(animated: false); await Self.pause(0.05) }
  }

  /// The name of the sender is somebody's text too.
  private func name() async {
    guard let card = open("<p>a</p>", bot: "Helper \u{202E}enoD\u{2028}\u{7}\n\u{2066}" + String(repeating: "x", count: 60)) else { return say(["way": "name", "state": "refused", "reason": refusal ?? "none"]) }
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
    // closed by a person before the app has given it up: the one is silent for two seconds by then, the other only slow
    let cut = card("setTimeout(()=>{for(;;);},700)", "<!--cut-->")
    let slow = card("setInterval(()=>{const t=Date.now();while(Date.now()-t<1500);},2500)", "<!--slow-->")
    for (name, html, steps) in [("cut", cut, 3.0), ("slow", slow, 2.0)] {
      guard let (card, _, _) = await begun(html, for: "once", same: true) else { return }
      let pid = process(card), start = CACurrentMediaTime()
      while card.word == "live", card.unansweredSteps < steps, CACurrentMediaTime() - start < 30 { await Self.pause(0.01) }
      words[name] = "\(card.word) \(card.unansweredSteps)"
      await shut(card)
      if pid > 1 { kill(pid, SIGKILL) }
    }
    say(["way": "once", "state": "closed", "ended": words, "loops again": await opens(loops), "dies again": await opens(dies),
      "cut again": await opens(cut), "slow again": await opens(slow), "other": await opens(other), "other again": await opens(other)])
  }

  /// WebKit did not start in time, so this card has done nothing: it may be opened again.
  private func unbegun() async {
    let html = "<p>a</p><!--unbegun-->"
    guard let card = open(html, same: true) else { return say(["way": "unbegun", "state": "refused", "reason": refusal ?? "none"]) }
    guard await wait(card, past: "opening", for: "unbegun") != nil else { return }
    let (word, pages, unanswered, asked, answered) = (card.word, card.opened, card.unansweredSteps, card.askedSteps, card.answeredSteps)
    await shut(card)
    let next = open(html, same: true)
    var fact: [String: Any] = ["way": "unbegun", "state": word, "opened": pages, "again": next != nil,
      "unanswered": unanswered, "asked": asked, "answered": answered]
    if let refusal { fact["reason"] = refusal }
    say(fact)
    if let next { await shut(next) }
  }

  /// The system is slow to start WebKit: its process is held until the card has waited nine of its ten seconds, and for
  /// three more once the pages began.
  private func late() async {
    for _ in 1...5 {
      let html = Self.another("<p>a</p>")
      guard let card = open(html, same: true) else { return say(["way": "late", "state": "refused", "reason": refusal ?? "none"]) }
      var pid = process(card)
      while pid < 2, card.word == "opening" { await Self.pause(0.002); pid = process(card) }
      if pid > 1 { kill(pid, SIGSTOP) }
      let soon = card.opened == 0
      while soon, card.word == "opening", card.unansweredSteps < 9 { await Self.pause(0.02) }
      if pid > 1 { kill(pid, SIGCONT) }
      while card.word == "opening", card.opened < 2 { await Self.pause(0.001) }
      guard pid > 1, soon, card.opened == 2 else { await shut(card); continue }
      kill(pid, SIGSTOP)
      await Self.pause(3)
      kill(pid, SIGCONT)
      guard await wait(card, past: "opening", for: "late") != nil else { return }
      let (word, pages, loaded, unanswered, asked, answered) = (
        card.word, card.opened, card.loadedPage, card.unansweredSteps, card.askedSteps, card.answeredSteps)
      await shut(card)
      let next = open(html, same: true)
      var fact: [String: Any] = [
        "way": "late", "state": word, "pages": pages, "again": next != nil,
        "loaded": loaded, "unanswered": unanswered, "asked": asked, "answered": answered,
      ]
      if let refusal { fact["reason"] = refusal }
      say(fact)
      if let next { await shut(next) }
      return
    }
    say(["failed": "late", "reason": "WebKit was never caught before its first page"])
  }

  /// A slow start whose first answer is "live" with no newer pong, closed at that moment: it is not a silent card.
  private func liveBeforePong() async {
    let html = Self.another(card("""
      const send=MessagePort.prototype.postMessage;
      MessagePort.prototype.postMessage=function(m){
        if(m?.type==='ready'){window.go=()=>send.call(this,m);return}
        if(m?.type==='pong')return;
        return send.call(this,m);
      };
      """))
    for attempt in 1...5 {
      guard let card = open(html, same: true) else { return say(["way": "live-before-pong", "state": "refused", "reason": refusal ?? "none"]) }
      let start = CACurrentMediaTime()
      while card.word == "opening", !card.loadedPage || card.unansweredSteps < 2.4 || card.askedSteps == 0 {
        if CACurrentMediaTime() - start >= 60 {
          await shut(card)
          return say(["failed": "live-before-pong", "reason": "the card never reached two unanswered seconds"])
        }
        await Self.pause(0.02)
      }
      if card.word == "silent", card.opened == 0, card.unansweredSteps > 10 {
        await shut(card)
        if attempt < 5 { say(["late": "live-before-pong", "took": Int((CACurrentMediaTime() - start) * 1000)]) }
        continue
      }
      let before = card.unansweredSteps
      var sent = 0
      while card.word == "opening", sent == 0, let web = card.web {
        if CACurrentMediaTime() - start >= 60 {
          await shut(card)
          return say(["failed": "live-before-pong", "reason": "the card never got ready to speak"])
        }
        sent = await inner(web, "typeof go==='function'?(go(),1):0")
        if sent == 0 { await Self.pause(0.05) }
      }
      guard await wait(card, past: "opening", for: "live-before-pong") != nil else { return }
      let (word, pages, loaded, unanswered, asked, answered) = (
        card.word, card.opened, card.loadedPage, card.unansweredSteps, card.askedSteps, card.answeredSteps)
      await shut(card)
      let next = open(html, same: true)
      var fact: [String: Any] = [
        "way": "live-before-pong", "state": word, "pages": pages, "again": next != nil,
        "loaded": loaded, "before": before, "unanswered": unanswered, "asked": asked, "answered": answered,
      ]
      if let refusal { fact["reason"] = refusal }
      say(fact)
      if let next { await shut(next) }
      return
    }
    say(["failed": "live-before-pong", "reason": "WebKit did not start a page in 5 tries"])
  }

  /// Saying "live" once (or again and again) without answering a ping must still leave the card remembered as silent,
  /// both when the app gives it up and when a person closes it after two silent seconds.
  private func liveThenLoop() async {
    let silentPong = "const send=MessagePort.prototype.postMessage;MessagePort.prototype.postMessage=function(m){if(m?.type==='pong'&&!window.go)return;return send.call(this,m)};"
    let loops = Self.another(card(silentPong)), cut = Self.another(card(silentPong))
    let repeats = Self.another(card("""
      const send=MessagePort.prototype.postMessage;
      MessagePort.prototype.postMessage=function(m){
        if(m?.type==='pong')return;
        send.call(this,m);
        if(m?.type==='ready'&&!window.again){window.again=setInterval(()=>send.call(this,{type:'ready'}),200)}
      };
      """))
    var before: [String: String] = [:], started: [String: Bool] = [:], ended: [String: String] = [:], answered: [String: Int] = [:], again: [String: Bool] = [:], reasons: [String: String] = [:]
    var cutUnanswered = 0.0
    for (name, html) in [("loops", loops), ("cut", cut), ("repeats", repeats)] {
      guard let (card, _, _) = await begun(html, for: "live-then-loop", same: true) else { return }
      let pid = process(card)
      before[name] = card.word
      if name != "repeats", card.word == "live", let web = card.web {
        started[name] = await inner(web, "setTimeout(()=>{for(;;);},0);setTimeout(()=>{window.go=1},200);1") == 1
      }
      if name == "cut" {
        let start = CACurrentMediaTime()
        while card.word == "live", card.unansweredSteps <= 2, CACurrentMediaTime() - start < 30 { await Self.pause(0.01) }
        cutUnanswered = card.unansweredSteps
      } else {
        guard await wait(card, past: "live", for: "live-then-loop") != nil else {
          if name != "repeats", pid > 1 { kill(pid, SIGKILL) }
          return
        }
      }
      ended[name] = card.word
      answered[name] = card.answeredSteps
      await shut(card)
      if name != "repeats", pid > 1 { kill(pid, SIGKILL) }
      let next = open(html, same: true)
      again[name] = next != nil
      reasons[name] = refusal ?? "none"
      if let next { await shut(next) }
    }
    say(["way": "live-then-loop", "state": "closed", "before": before, "started": started, "ended": ended,
      "cut unanswered": cutUnanswered, "answered": answered, "again": again, "reasons": reasons])
  }

  /// Cold-starting ColorPickerUIService on an overloaded simulator can drop the very first presentation of
  /// UIColorPickerViewController (with or without NomadHubCard). Warm it once with a plain system picker so the
  /// card's own rows test the card rather than the simulator's service startup.
  private func warmColorService(for way: String) async -> Bool {
    if colorWarmed { return true }
    while parent.presentedViewController != nil {
      parent.dismiss(animated: false)
      await Self.pause(0.05)
    }
    let start = CACurrentMediaTime()
    for attempt in 1...3 {
      let picker = UIColorPickerViewController()
      parent.present(picker, animated: true)
      let limit = CACurrentMediaTime() + 10
      var ready = false
      while CACurrentMediaTime() < limit {
        if picker.presentingViewController != nil, !picker.isBeingPresented, picker.viewIfLoaded?.window != nil {
          ready = true
          break
        }
        await Self.pause(0.05)
      }
      if ready {
        let took = Int((CACurrentMediaTime() - start) * 1000)
        parent.dismiss(animated: false)
        for _ in 0..<60 where parent.presentedViewController != nil { await Self.pause(0.05) }
        UIViewController.windows = []
        UIViewController.asked = []
        colorWarmed = true
        say(["warm": "color", "took": took, "tries": attempt])
        return true
      }
      if parent.presentedViewController != nil {
        parent.dismiss(animated: false)
        for _ in 0..<60 where parent.presentedViewController != nil { await Self.pause(0.05) }
      }
      await Self.pause(0.5)
    }
    UIViewController.windows = []
    UIViewController.asked = []
    say(["failed": way, "reason": "ColorPickerUIService never appeared in a window"])
    return false
  }

  /// One touch of the check mark in the date window closes the window, while the card stays and remains live.
  private func dateCheck() async {
    guard let (card, _) = await live("<style>body{margin:0}input{display:block;width:300px;height:60px}</style><input type=date>", for: "date-check"),
      let web = card.web, let window = web.window else { return }
    await Self.pause(0.7)
    await Finger.tap(web.convert(CGPoint(x: 150, y: 30), to: nil), in: window)
    for _ in 0..<100 where screens().count < 2 { await Self.pause(0.05) }
    await Self.pause(0.7)
    guard let pop = above.last, let popWindow = pop.viewIfLoaded?.window else {
      say(["way": "date-check", "state": card.word, "found": false, "above": Array(screens().dropFirst()), "stays": false, "left": await left(after: card)])
      return
    }
    func checkmark(in view: UIView) -> UIButton? {
      if view.isHidden || view.alpha < 0.01 { return nil }
      if let button = view as? UIButton {
        let image = button.currentImage?.description ?? button.configuration?.image?.description ?? ""
        if image.contains("checkmark") { return button }
      }
      for sub in view.subviews { if let found = checkmark(in: sub) { return found } }
      return nil
    }
    let mark = checkmark(in: pop.view)
    if let mark {
      await Finger.tap(mark.convert(CGPoint(x: mark.bounds.midX, y: mark.bounds.midY), to: nil), in: popWindow)
      for _ in 0..<100 where pop.presentingViewController != nil { await Self.pause(0.05) }
      await Self.pause(1.5)
    }
    let aboveAfter = Array(screens().dropFirst()), stays = card.viewIfLoaded?.window != nil, state = card.word
    say(["way": "date-check", "state": state, "found": mark != nil, "above": aboveAfter, "stays": stays, "left": await left(after: card)])
  }

  /// A window of the system takes the first press on "Готово", so a card must not open the next by itself; two fields that
  /// take the keyboard from each other keep the whole phone busy. One touch of the first field, then what a person does:
  /// closes the window that came, and presses "Готово". The card goes on asking all the time.
  private func menus(_ way: String, _ kind: String) async {
    let html = card("let tries=0;i.onfocus=()=>{i.onfocus=null;setInterval(()=>{tries++;i.focus();s.focus();window.c?.focus()},\(kind == "text" ? 16 : 400))};window.tries=()=>tries",
      "<style>p{display:none}body{margin:0}select,input{display:block;width:300px;height:60px}</style><input id=i>\(Self.wants[kind]!)")
    guard let (card, _) = await live(html, for: way), let web = card.web, let window = web.window else { return }
    await Self.pause(0.7)
    UIViewController.asked = []
    var keyboards = 0
    let hear = NotificationCenter.default.addObserver(forName: UIResponder.keyboardWillShowNotification, object: nil, queue: nil) { _ in keyboards += 1 }
    await Finger.tap(web.convert(CGPoint(x: 150, y: 30), to: nil), in: window)
    await Self.pause(5)
    let first = Array(screens().dropFirst())
    await person(closes: self.above.last)
    await Self.pause(3)
    let next = Array(screens().dropFirst()), shown = UIViewController.asked
    let before = keyboards
    await Self.pause(2)
    let more = UIViewController.asked.count - shown.count, lately = keyboards - before, tries = await inner(web, "tries()")
    let state = card.word, falls = button(card).what
    var presses = 0
    while presses < 4, let bar = card.navigationController?.navigationBar, !(parent.presentedViewController?.isBeingDismissed ?? true) {
      presses += 1
      await Finger.tap(bar.convert(CGPoint(x: 50, y: bar.bounds.midY), to: nil), in: window)
      await Self.pause(1)
    }
    NotificationCenter.default.removeObserver(hear)
    say(["way": way, "state": state, "tries": tries, "first": first, "next": next, "shown": shown, "more": more, "keyboards": keyboards, "lately": lately, "presses": presses, "falls on": falls, "left": await left(after: card)])
  }
  static let wants = ["list": "<select id=s><option>one<option>two</select>", "many": "<select id=s multiple><option>one<option>two</select>",
    "date": "<input id=s type=date>", "color": "<input id=s type=color>",
    "list then color": "<select id=s><option>one<option>two</select><input id=c type=color>",
    "many then color": "<select id=s multiple><option>one<option>two</select><input id=c type=color>",
    "color then many": "<input id=s type=color><select id=c multiple><option>one<option>two</select>", "text": "<input id=s>"]

  /// What a person does to a window over the card: pulls a sheet down, presses beside a small one.
  private func person(closes one: UIViewController?) async {
    guard let one, let window = one.viewIfLoaded?.window, let about = one.presentationController else { return }
    let name = "\(type(of: one))", small = name.contains("ContextMenu") || name.contains("DatePicker")
    if name.contains("DatePicker") { await Finger.tap(CGPoint(x: 200, y: window.bounds.height - 60), in: window) } else { one.dismiss(animated: !small) }
    for _ in 0..<60 where one.presentingViewController != nil { await Self.pause(0.05) }
    if !small { about.delegate?.presentationControllerDidDismiss?(about) }
  }
  /// Whether the keyboard is the card's.
  private func focused(_ view: UIView) -> Bool { view.isFirstResponder || view.subviews.contains { focused($0) } }
  /// A number that the card's own frame knows.
  private func inner(_ web: WKWebView, _ js: String) async -> Int {
    guard let frame = await frame(in: web) else { return -1 }
    return (try? await web.evaluateJavaScript(js, in: frame, contentWorld: .page)) as? Int ?? -1
  }

  /// What an honest card needs still opens, at the first touch and at the next.
  private func picker(_ kind: String, _ field: String) async {
    guard let (card, _) = await live("<style>body{margin:0}select,input{display:block;width:300px;height:60px}</style>\(field)", for: kind),
      let web = card.web, let window = web.window else { return }
    await Self.pause(0.7)
    var above: [[String]] = []
    for _ in 1...2 {
      await Finger.tap(web.convert(CGPoint(x: 150, y: 30), to: nil), in: window)
      for _ in 0..<100 where screens().count < 2 { await Self.pause(0.05) }
      await Self.pause(2.5) // the app looks at the card once a second
      above.append(Array(screens().dropFirst()))
      await person(closes: self.above.last)
      await Self.pause(0.7)
    }
    say(["way": kind, "state": card.word, "above": above, "left": await left(after: card)])
  }

  /// A person types, and the card or the arrow over the keyboard takes them from field to field: no touch in between.
  private func typing() async {
    guard let (card, _) = await live("<style>body{margin:0}input{display:block;width:300px;height:40px}</style>" + String(repeating: "<input>", count: 18), for: "typing"),
      let web = card.web, let window = web.window else { return }
    await Self.pause(0.7)
    await Finger.tap(web.convert(CGPoint(x: 150, y: 20), to: nil), in: window)
    await Self.pause(1.5)
    let before = focused(web)
    for number in 1..<18 {
      _ = await inner(web, "document.querySelectorAll('input')[\(number)].focus();1")
      await Self.pause(0.3)
    }
    say(["way": "typing", "state": card.word, "before": before, "after": focused(web), "at": await inner(web, "[...document.querySelectorAll('input')].indexOf(document.activeElement)"),
      "left": await left(after: card)])
  }

  /// The frame of the card in the page around it. A private call of WebKit, and only here.
  private func frame(in web: WKWebView) async -> WKFrameInfo? {
    await withCheckedContinuation { done in
      let hear: @convention(block) (NSObject?) -> Void = { tree in
        let inner = (tree?.value(forKey: "childFrames") as? [NSObject])?.first
        done.resume(returning: inner?.value(forKey: "info") as? WKFrameInfo)
      }
      web.perform(NSSelectorFromString("_frames:"), with: hear)
    }
  }
}

private let pickers = [("select", "<select><option>one<option>two</select>"), ("date", "<input type=date>"), ("color", "<input type=color>"), ("many", "<select multiple><option>one<option>two</select>")]
