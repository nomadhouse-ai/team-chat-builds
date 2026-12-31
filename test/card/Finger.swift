import UIKit

/// A touch as UIKit gets it from the screen, without a program that presses from outside. Private calls, and only here.
@MainActor enum Finger {
  static func tap(_ at: CGPoint, in window: UIWindow) async {
    guard let view = window.hitTest(at, with: nil) else { return }
    let touch = UITouch()
    touch.setValue(window, forKey: "window")
    touch.setValue(view, forKey: "view")
    touch.setValue(1, forKey: "tapCount")
    for phase in [UITouch.Phase.began, .ended] {
      touch.setValue(phase.rawValue, forKey: "phase")
      touch.setValue(ProcessInfo.processInfo.systemUptime, forKey: "timestamp")
      place(touch, at, first: phase == .began)
      guard let event = UIApplication.shared.perform(NSSelectorFromString("_touchesEvent"))?.takeUnretainedValue() as? UIEvent,
        let hand = hand(at, down: phase == .began) else { return say(["failed": "touch", "reason": "this iOS makes no touch this way"]) }
      event.perform(NSSelectorFromString("_clearTouches"))
      event.perform(NSSelectorFromString("_setHIDEvent:"), with: hand)
      touch.perform(NSSelectorFromString("_setHidEvent:"), with: hand)
      typealias Add = @convention(c) (AnyObject, Selector, AnyObject, Bool) -> Void
      let add = NSSelectorFromString("_addTouch:forDelayedDelivery:")
      unsafeBitCast(event.method(for: add), to: Add.self)(event, add, touch, false)
      UIApplication.shared.sendEvent(event)
      await Runner.pause(0.08)
    }
  }

  private static func place(_ touch: UITouch, _ at: CGPoint, first: Bool) {
    typealias Place = @convention(c) (AnyObject, Selector, CGPoint, Bool) -> Void
    typealias Flag = @convention(c) (AnyObject, Selector, Bool) -> Void
    let place = NSSelectorFromString("_setLocationInWindow:resetPrevious:"), flag = NSSelectorFromString("_setIsFirstTouchForView:")
    unsafeBitCast(touch.method(for: place), to: Place.self)(touch, place, at, first)
    if touch.responds(to: flag) { unsafeBitCast(touch.method(for: flag), to: Flag.self)(touch, flag, true) }
  }

  /// What the glass says: a hand with one finger.
  private static func hand(_ at: CGPoint, down: Bool) -> AnyObject? {
    typealias Hand = @convention(c) (CFAllocator?, UInt64, UInt32, UInt32, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double, Bool, Bool, UInt32) -> Unmanaged<AnyObject>?
    typealias One = @convention(c) (CFAllocator?, UInt64, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double, Bool, Bool, UInt32) -> Unmanaged<AnyObject>?
    typealias Join = @convention(c) (AnyObject, AnyObject, UInt32) -> Void
    typealias Mark = @convention(c) (AnyObject, UInt32, Int) -> Void
    let kit = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW)
    guard let a = dlsym(kit, "IOHIDEventCreateDigitizerEvent"), let b = dlsym(kit, "IOHIDEventCreateDigitizerFingerEvent"),
      let c = dlsym(kit, "IOHIDEventAppendEvent"), let d = dlsym(kit, "IOHIDEventSetIntegerValue"),
      let hand = unsafeBitCast(a, to: Hand.self)(nil, mach_absolute_time(), 3, 0, 0, 2, 0, 0, 0, 0, 0, 0, false, down, 0)?.takeRetainedValue(),
      let one = unsafeBitCast(b, to: One.self)(nil, mach_absolute_time(), 1, 2, 3, at.x, at.y, 0, 0, 0, down, down, 0)?.takeRetainedValue()
    else { return nil }
    unsafeBitCast(d, to: Mark.self)(hand, 0xB0019, 1) // on the screen itself
    unsafeBitCast(c, to: Join.self)(hand, one, 0)
    return hand
  }
}

/// Every window that iOS is asked to show, by whom and which. A look at the screen misses the short ones.
struct Weak { weak var one: UIViewController? }
extension UIViewController {
  static var asked: [String] = []
  static var windows: [Weak] = []
  static let watch: Void = method_exchangeImplementations(
    class_getInstanceMethod(UIViewController.self, #selector(present(_:animated:completion:)))!,
    class_getInstanceMethod(UIViewController.self, #selector(watched(_:animated:completion:)))!)
  @objc private func watched(_ other: UIViewController, animated: Bool, completion: (() -> Void)?) {
    Self.windows.append(Weak(one: other))
    Self.asked.append("\(type(of: self)): \(type(of: other))")
    watched(other, animated: animated, completion: completion)
  }
}
