// The hand of the stand: real pointer, wheel and key events, as the system gets them from a mouse,
// a trackpad and a keyboard. Runs only on the throwaway machine.
import CoreGraphics
import Foundation

let words = CommandLine.arguments
let numbers = words.dropFirst(2).compactMap { Double($0) }
let source = CGEventSource(stateID: .hidSystemState)

func point(_ at: Int) -> CGPoint { CGPoint(x: numbers[at], y: numbers[at + 1]) }
func pause(_ ms: Double) { usleep(UInt32(ms * 1000)) }
func mouse(_ type: CGEventType, _ at: CGPoint) {
  CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: at, mouseButton: .left)!.post(tap: .cghidEventTap)
}
func arrive(_ at: CGPoint) {
  // Two moves: a page hears of the pointer when it moves inside it.
  mouse(.mouseMoved, CGPoint(x: at.x - 3, y: at.y - 3))
  pause(60)
  mouse(.mouseMoved, at)
  pause(120)
}

switch words[1] {
case "access":
  print(CGPreflightPostEventAccess())
case "window":
  // x y width height of the largest window of this process, as the window server has it.
  let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as! [[String: Any]]
  let own = all.filter { ($0[kCGWindowOwnerPID as String] as? Int) == Int(numbers[0]) }
    .compactMap { CGRect(dictionaryRepresentation: $0[kCGWindowBounds as String] as! CFDictionary) }
  guard let r = own.max(by: { $0.width * $0.height < $1.width * $1.height }) else { exit(3) }
  print(r.minX, r.minY, r.width, r.height)
case "windows":
  // Width and height of every window of this process on the screen: a bubble of the system is one too.
  let every = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as! [[String: Any]]
  for one in every where (one[kCGWindowOwnerPID as String] as? Int) == Int(numbers[0]) {
    let r = CGRect(dictionaryRepresentation: one[kCGWindowBounds as String] as! CFDictionary)!
    print("\(Int(r.width))x\(Int(r.height))")
  }
case "move":
  arrive(point(0))
case "click":
  arrive(point(0))
  mouse(.leftMouseDown, point(0))
  pause(60)
  mouse(.leftMouseUp, point(0))
case "drag":
  arrive(point(0))
  mouse(.leftMouseDown, point(0))
  for step in 1...10 {
    let part = Double(step) / 10
    pause(20)
    mouse(.leftMouseDragged, CGPoint(x: numbers[0] + (numbers[2] - numbers[0]) * part, y: numbers[1] + (numbers[3] - numbers[1]) * part))
  }
  pause(40)
  mouse(.leftMouseUp, point(2))
case "wheel":
  // A mouse wheel: x y lines notches. Positive lines scroll towards older messages.
  arrive(point(0))
  for _ in 0..<Int(numbers[3]) {
    CGEvent(scrollWheelEvent2Source: source, units: .line, wheelCount: 1, wheel1: Int32(numbers[2]), wheel2: 0, wheel3: 0)!.post(tap: .cghidEventTap)
    pause(50)
  }
case "pad":
  // A trackpad: x y pixels steps, with the phases of a two-finger gesture (began, changed, ended).
  arrive(point(0))
  let steps = Int(numbers[3])
  for step in 0...steps {
    let moved = step == steps ? 0 : Int32(numbers[2])
    let event = CGEvent(scrollWheelEvent2Source: source, units: .pixel, wheelCount: 1, wheel1: moved, wheel2: 0, wheel3: 0)!
    event.setIntegerValueField(.scrollWheelEventIsContinuous, value: 1)
    event.setIntegerValueField(.scrollWheelEventScrollPhase, value: step == 0 ? 1 : step == steps ? 4 : 2)
    event.post(tap: .cghidEventTap)
    pause(16)
  }
case "back-tab":
  // Shift goes down and up as a key of its own, or it would stay for the events after.
  for (key, down) in [(56, true), (48, true), (48, false), (56, false)] {
    let event = CGEvent(keyboardEventSource: source, virtualKey: CGKeyCode(key), keyDown: down)!
    event.flags = key == 56 && !down ? [] : .maskShift
    event.post(tap: .cghidEventTap)
    pause(50)
  }
case "key", "return", "quit":
  // The letter a or Enter for what is in the focus, or Cmd+Q.
  for down in [true, false] {
    let event = CGEvent(keyboardEventSource: source, virtualKey: ["quit": 12, "return": 36][words[1]] ?? 0, keyDown: down)!
    if words[1] == "quit" { event.flags = .maskCommand }
    event.post(tap: .cghidEventTap)
    pause(50)
  }
default:
  exit(2)
}
