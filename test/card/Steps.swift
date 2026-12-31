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
      ("3 Loop at once", { [unowned self] in await watch(hangs[0].html, same: true) }),
      ("4 Loop on a press", { [unowned self] in await watch("<button onclick='' id=b style='font-size:40px'>Loop</button><script>document.getElementById('b').onclick=()=>{for(;;);}</script>") }),
      ("5 Loop on leaving", { [unowned self] in await watch(card("addEventListener('pagehide',()=>{for(;;);})")) }),
      ("6 Keyboard", { [unowned self] in await watch("<p style='height:900px'>Scroll down</p><input style='font-size:20px' placeholder='Type here'>") }),
      ("7 Twenty", { [unowned self] in await sum(["again", "close"]) }),
      ("8 Names", { [unowned self] in
        for copy in ["card", "no rules, the proxy alone", "no proxy, the rules alone", "no proxy, rules that match nothing", "no rules, no proxy: connected"] {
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
      ("12 Bubble", { [unowned self] in
        await watch(card("i.setCustomValidity('Sample words');addEventListener('touchstart',()=>setTimeout(()=>{i.reportValidity();requestAnimationFrame(()=>{})},1500),{once:true})", "<div style='height:180px'></div><input id=i value=x>"), on: Self.bubble)
      }),
      ("13 Fields", { [unowned self] in
        await watch("<style>select,input{display:block;margin:20px;width:260px;height:60px;font-size:20px}</style><select><option>one<option>two</select><input type=date><input type=color><select multiple><option>one<option>two</select>")
      }),
      ("14 Windows by themselves", { [unowned self] in
        for field in ["<select id=s><option>one<option>two</select>", "<input id=s type=date>", "<input id=s type=color>", "<select id=s multiple><option>one<option>two</select>"] {
          await watch(card("i.onfocus=()=>{i.onfocus=null;setTimeout(()=>s.focus(),300)};s.onblur=()=>{i.focus();setTimeout(()=>s.focus(),50)}",
            "<style>select,input{display:block;margin:20px;width:260px;height:60px;font-size:20px}</style><input id=i>\(field)"))
        }
        await watch(card("let n=0;i.onfocus=()=>{i.onfocus=null;setInterval(()=>(n++%2?i:s).focus(),16)}", "<input id=i><input id=s>"))
      }),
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

  private static let bubble = "a cage that lets bubbles through"

  /// The last line counts for the person who reads: how many attacks there were, and how many went wrong.
  private func sum(_ groups: [String]) async {
    let (tried, bad) = (runner.tried, runner.bad)
    await runner.run(Job(name: "card", groups: groups))
    if runner.tried > tried { say(["attacks": runner.tried - tried, "bad": runner.bad - bad]) }
  }

  /// Opens a card for a person to handle and writes down how it ended and how busy the phone was: before, while the
  /// card was there, and in the minute after it was closed. A process that goes on in its loop is one whole core.
  private func watch(_ html: String, on copy: String = "card", same: Bool = false) async {
    let before = await cores(3)
    let one = copies[copy]!(same ? html : Runner.another(html), "Card stand", false, self, { _ in })
    guard let card = one.card else { return say(["state": "refused", "reason": one.reason ?? "none"]) }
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
