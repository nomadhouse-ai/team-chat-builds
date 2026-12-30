import UIKit

/// What a person sees: the steps for a real phone (PHONE.md), one button each, and under them what the stand said.
final class Steps: UIViewController {
  private let log = UITextView()
  private var runner: Runner!

  override func viewDidLoad() {
    super.viewDidLoad()
    view.backgroundColor = .systemBackground
    runner = Runner(over: self)
    let zone = ProcessInfo.processInfo.environment["STAND_DOMAIN"] ?? "localhost"
    guard ProcessInfo.processInfo.environment["STAND_RUN"] == nil else { return }
    heard = { [weak self] line in self?.log.text = line + "\n" + (self?.log.text ?? "") }
    let steps: [(String, () async -> Void)] = [
      ("1 Attacks", { [unowned self] in await sum(["out", "reach", "inner", "nested", "foreign", "stay"]) }),
      ("2 No cage", { [unowned self] in await sum(["bare"]) }),
      ("3 Loop at once", { [unowned self] in await watch(hangs[0].html) }),
      ("4 Loop on a press", { [unowned self] in await watch("<button onclick='' id=b style='font-size:40px'>Loop</button><script>document.getElementById('b').onclick=()=>{for(;;);}</script>") }),
      ("5 Memory", { [unowned self] in await watch("<p>Memory</p><script>const all=[];setInterval(()=>all.push(new Uint8Array(5e7).fill(1)),50)</script>") }),
      ("6 Keyboard", { [unowned self] in await watch("<p style='height:900px'>Scroll down</p><input style='font-size:20px' placeholder='Type here'>") }),
      ("7 Twenty", { [unowned self] in await sum(["again", "close"]) }),
      ("8 Names", { [unowned self] in
        for copy in ["card", "no rules, the proxy alone", "no rules, no proxy: connected"] {
          await runner.run(Job(name: copy, copy: copy, groups: ["preconnect", "dns-prefetch", "img"], domain: zone, linger: 2))
        }
      }),
      ("9 Links", { [unowned self] in
        for (copy, way) in [("links, the proxy alone", "blank-detached"), ("links, the rules alone", "blank-detached"),
          ("nested, the refusal of navigations alone", "nested-blank"), ("nested, the proxy alone", "nested-blank"), ("nested, the rules alone", "nested-blank")] {
          await runner.run(Job(name: copy, copy: copy, groups: [way], domain: zone, linger: 2))
        }
      }),
      ("10 Address", { [unowned self] in await sum(["nowhere"]) }),
      ("11 Sleep", { [unowned self] in await sum(["sleep"]) }),
    ]
    let buttons = UIStackView()
    buttons.axis = .vertical
    for (name, step) in steps {
      buttons.addArrangedSubview(UIButton(configuration: .gray(), primaryAction: UIAction(title: name) { _ in
        Task { say(["step": name]); await step(); say(["done": name]) }
      }))
    }
    log.isEditable = false
    log.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
    let all = UIStackView(arrangedSubviews: [buttons, log])
    all.axis = .vertical
    all.frame = view.bounds.inset(by: UIEdgeInsets(top: 60, left: 12, bottom: 30, right: 12))
    all.autoresizingMask = [.flexibleWidth, .flexibleHeight]
    view.addSubview(all)
  }

  private func sum(_ groups: [String]) async { await runner.run(Job(name: "card", groups: groups)) }

  /// Opens a card for a person to handle and writes down how it ended and how busy the phone was: before, while the
  /// card was there, and in the minute after it was closed. A process that goes on in its loop is one whole core.
  private func watch(_ html: String) async {
    let before = await cores(3)
    guard NomadHubCard.open(html, from: "Card stand", dark: false, over: self), let card: Card = NomadHubCard.shown else { return say(["state": "refused"]) }
    var states: [String] = [], after: [Double] = []
    let start = CACurrentMediaTime()
    while card.word != "closed", presentedViewController != nil {
      let state = card.word
      if states.last?.hasPrefix(state) != true { states.append("\(state) \(Int(CACurrentMediaTime() - start)) s") }
      await Runner.pause(0.05)
    }
    for _ in 0..<6 { after.append(await cores(10)) }
    say(["states": states, "cores before": before, "cores after, each 10 s": after])
  }

  /// How many cores of the phone were busy, all programs together.
  private func cores(_ seconds: Double) async -> Double {
    func ticks() -> (busy: Double, all: Double) {
      var info = host_cpu_load_info_data_t()
      var count = mach_msg_type_number_t(MemoryLayout<host_cpu_load_info_data_t>.size / MemoryLayout<integer_t>.size)
      _ = withUnsafeMutablePointer(to: &info) {
        $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { host_statistics(mach_host_self(), HOST_CPU_LOAD_INFO, $0, &count) }
      }
      let (user, system, idle, nice) = info.cpu_ticks
      let busy = Double(user) + Double(system) + Double(nice)
      return (busy, busy + Double(idle))
    }
    let from = ticks()
    await Runner.pause(seconds)
    let to = ticks()
    let share = (to.busy - from.busy) / max(1, to.all - from.all)
    return (share * Double(ProcessInfo.processInfo.processorCount) * 100).rounded() / 100
  }
}
