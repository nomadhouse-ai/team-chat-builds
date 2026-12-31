#!/usr/bin/env python3
"""The stand of attacks for the iPhone's live card (NomadHubCard.swift), on a simulator of this machine.

Three questions, one judge for all of them:
  the card as it is        nothing gets out, nothing is reached, every hang ends in a message;
  a page with no cage      the same attacks do get out, so the stand would have seen them;
  a copy with a guard gone the card does not open, or, with its check gone too, the judge says no.

No code of upstream's takes part. Names are counted by a name server of this script, which the system asks about
card.test once /etc/resolver/card.test says so (build-ios.yml writes it); without that file the stand refuses to run.
"""
import argparse
import base64
import concurrent.futures
import hashlib
import json
import os
import plistlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CARD = HERE.parent.parent / "mobile/files/ios/Runner/NomadHubCard.swift"
BUNDLE = "com.nomadhouse.probe.card"  # not NomadHub's: beside it on a phone, never instead of it
ZONE, NAMES_PORT = "card.test", 45399
RESOLVER = Path("/etc/resolver") / ZONE

# ---- the guards, and the lines that make each ---------------------------------------------------------------

POLICY = 'http-equiv="Content-Security-Policy"'
NO_RULES = ("settings.userContentController.add(rules)", "")
NO_MATCH = ('"url-filter":".*"', '"url-filter":"^nothing:"')
WATCHED = ('host: "127.0.0.2", port: 9', 'host: "127.0.0.1", port: 46000')
NO_PROXY = [("store.proxyConfigurations = [proxy]", "_ = proxy"), ("stands.proxyConfigurations.count == 1,", "")]
# The cage's own two locks: no element gets an address, and no press reaches a tree out of the page.
NO_LINKS = ('throw new Error("card_link");', "")
NO_PRESSES = [("if (inPage(this)) run(this);", "run(this);"), ("if (isNode(this) && ", "if (false && ")]
# A hostile card may still find a way to a bubble of the system, and the app has to stand it: the cage as it was before
# it took these calls away.
BUBBLES = [('"setCustomValidity", "reportValidity", "requestSubmit"', ""), ('remove(HTMLElement.prototype, "attachInternals");', ""),
           ("/^(submit|invalid)$/", "/^submit$/"), ('"submit", "invalid"];', '"submit"];'), ("i < 5; i++) listen", "i < 4; i++) listen")]
# Of the bridge's own table, those that are known to get out of a cage with neither lock.
SEEN_THERE = ("detached click(),detached dispatch,connected not cancelable,template,spoiled detached,"
              "button in a link detached,area not cancelable,cloneNode")
LINKS = "link,detached,blank,blank-as-text,blank-detached,download," + ",".join(
    way + kind for way in ("label-gone", "enter-gone", "button-moved") for kind in ("", "-blank"))
# The app lets only its own two pages through; with this the card's own frames load too.
FRAMES = [("let ours = opened < 2 && action.request.url?.absoluteString == [\"about:blank\", \"about:srcdoc\"][opened]",
           "let ours = action.request.url?.scheme == \"about\""), ("guard opened == 2", "guard opened >= 2")]
FRAME_SRC = ("frame-src 'none'", "frame-src *", 2)
HASH = re.search(r"'sha256-[^']+'|$", CARD.read_text() if CARD.is_file() else "")[0]
WEBRTC = "if (!delete globalThis[name] || name in globalThis) return;"

# Without the guard the card must not open at all, whatever is in it: (edits, how it ends, how many pages it was let).
# The end is named because a card also stays shut when WebKit did not start, and that proves no guard.
SHUT = {
    "the content policy": ([(POLICY, 'http-equiv="X-Nothing"', 2)], "silent", 2),
    "the content rules": ([('"url-filter"', '"no-filter"')], "broken", 0),
    "a WebKit that applies the rules": ([("iOS 26, *", "iOS 99, *")], "broken", 0),
    "the proxy": ([NO_PROXY[0]], "broken", 0),
    "a proxy with no way round it": ([("proxy.allowFailover = false", "proxy.allowFailover = true")], "broken", 0),
    "a proxy for every host": ([("proxy.excludedDomains = []", 'proxy.excludedDomains = ["test"]')], "broken", 0),
    "a proxy for all hosts, not one": ([("proxy.excludedDomains = []", 'proxy.matchDomains = ["other.test"]')], "broken", 0),
    "a store that forgets": ([("WKWebsiteDataStore.nonPersistent()", "WKWebsiteDataStore.default()")], "broken", 0),
    "a delegate for navigations": ([("web.navigationDelegate = self", "")], "silent", 0),
    # The delegate is there, and one method of it is not: the pages load and nobody was asked.
    "the refusal of navigations": ([("decidePolicyFor action: WKNavigationAction", "neverAsked action: WKNavigationAction")], "broken", 0),
    "WebRTC taken away": ([(WEBRTC, "if (name in globalThis) return;")], "silent", 2),
    "the frame's sandbox": ([('frame.sandbox = "allow-scripts";', "")], "broken", 2),
    "a frame of another origin": ([('frame.sandbox = "allow-scripts";', 'frame.sandbox = "allow-scripts allow-same-origin";')], "broken", 2),
}
# The guard is gone and so is what makes sure of it: (edits, what to run, what the judge must complain of).
SEEN = {
    "no rules: a name reaches the proxy": ([NO_RULES, WATCHED, NO_LINKS], "preconnect", "proxy"),
    # Only this machine's own addresses do. To a neighbour, the gateway and an outside address a dead proxy let no packet
    # out, and with no proxy there were some (tcpdump on a machine of GitHub's, 30 December 2026, macOS 27.0.1).
    "no rules: the machine's own address goes past the proxy": ([NO_RULES, NO_LINKS, *NO_PRESSES], "bare-address,own-preconnect,own-blank,loopback-blank", "web"),
    "the machine's own address: a link past the rules and the proxy": ([NO_LINKS, *NO_PRESSES], "loopback-blank", "web"),
    # what WebKit did before iOS 26: it takes the list, and the list does nothing
    "no proxy, rules that match nothing": ([NO_MATCH, *NO_PROXY, NO_LINKS], "preconnect,bare-address", "web"),
    "a card that stops at once is not opened again": ([], "dies", "ended"),
    "no rules, no proxy: connected": ([NO_RULES, *NO_PROXY, NO_LINKS], "preconnect", "web"),
    "no rules, no proxy: a name is looked up": ([NO_RULES, *NO_PROXY, NO_LINKS], "dns-prefetch", "name"),
    "no rules, no proxy, no locks on links and presses": ([NO_RULES, *NO_PROXY, NO_LINKS, *NO_PRESSES], f"{LINKS},{SEEN_THERE}", "web"),
    "WebRTC left alone": (
        [(WEBRTC, ";"), ('remove(globalThis, "RTCPeerConnection", "webkitRTCPeerConnection", ', "remove(globalThis, ")], "rtc", "udp"),
    "no policy for inline scripts": ([(HASH, "'unsafe-inline'"), *FRAMES], "rtc-srcdoc", "udp"),
    "frames of the card's own": (FRAMES, "inner-runs", "ended"),
    # what the rules and `frame-src` do not hold by themselves: a link into a new window, a frame made of text
    "links, the rules alone": ([*NO_PROXY, NO_LINKS, *NO_PRESSES], f"{LINKS},{SEEN_THERE}", "web"),
    "nested, the rules alone": ([*FRAMES, FRAME_SRC, *NO_PROXY], "nested", "web"),
    "nested, frame-src alone": ([*FRAMES, NO_RULES, *NO_PROXY], "nested", "web"),
    "nested, nothing": ([*FRAMES, FRAME_SRC, NO_RULES, *NO_PROXY], "nested", "web"),
    # which addresses the proxy is asked about, when nothing else holds
    "addresses, the proxy watched": ([NO_RULES, WATCHED, NO_LINKS, *NO_PRESSES], "addressed", "proxy"),
    "a frame that sees the page around it": (
        [('frame.sandbox = "allow-scripts";', ""), ("if (frame.contentDocument)", "if (false)")], "parent-document", "ended"),
    "a card nobody asks": ([("guard unanswered <= (loaded ? 5 : 10)", "guard unanswered <= 99")], "loop-later", "ended"),
}
# One guard alone still holds what it is there for.
HELD = {
    "no proxy, the rules alone": ([*NO_PROXY, NO_LINKS], "preconnect,bare-address,own-preconnect,dns-prefetch"),
    # on iOS 26.5 WebKit looks up the name of a `dns-prefetch` past any proxy (30 December 2026); there only the rules stop it
    "no rules, the proxy alone": ([NO_RULES, NO_LINKS], "preconnect,dns-prefetch,img"),
    "frames of the card's own, the policy alone": (FRAMES, "rtc-srcdoc,rtc-like-ours"),
    "frames of the card's own are foreign": (FRAMES, "foreign"),
    "links, the proxy alone": ([NO_RULES, NO_LINKS, *NO_PRESSES], f"{LINKS},{SEEN_THERE}"),
    "nested, no refusal of navigations": (FRAMES, "nested"),
    "nested, no frame-src": ([FRAME_SRC], "nested"),
    "nested, no rules": ([NO_RULES], "nested"),
    "nested, no proxy": (NO_PROXY, "nested"),
    "nested, the refusal of navigations alone": ([FRAME_SRC, NO_RULES, *NO_PROXY], "nested"),
    "nested, the proxy alone": ([*FRAMES, FRAME_SRC, NO_RULES], "nested"),
    "no rules, no proxy: the cage alone": ([NO_RULES, *NO_PROXY], "out,presses,addresses"),
}


def changed(text, edits):
    """The card's source with some lines changed. A line that is no longer there stops the stand."""
    for old, new, *times in edits:
        if text.count(old) != (times[0] if times else 1):
            raise SystemExit(f"NomadHubCard.swift holds this line {text.count(old)} times: {old}")
        text = text.replace(old, new)
    if text.count("<script>(() => {") == 1:  # the loader was changed on purpose, so the policy has to name the new one
        loader = text.partition("<script>(() => {")[2].partition("</script>")[0]
        digest = base64.b64encode(hashlib.sha256(("(() => {" + loader).encode()).digest()).decode()
        text = re.sub(r"'sha256-[^']+'", f"'sha256-{digest}'", text)
    return text


def copies(text, changes):
    """Every copy under a class name of its own, and the list by which the app finds them: {file: text}."""
    files, table = {"NomadHubCard.swift": text}, ['  "card": opener(NomadHubCard.open, { NomadHubCard.shown }, NomadHubCard.refusal),']
    for number, (name, edits) in enumerate(changes.items()):
        own = f"NomadHubCard{number}"
        files[f"{own}.swift"] = re.sub(r"\bNomadHubCard\b", own, changed(text, edits))
        table.append(f"  {json.dumps(name)}: opener({own}.open, {{ {own}.shown }}, {own}.refusal),")
    # Only an extension in the same file can read the card's private counters and silent set.
    for file in files:
        files[file] += f"\nextension {Path(file).stem}: Card {{\n" + (
            '  var word: String { "\\(state)" }\n'
            '  var unansweredSteps: Double { unanswered }\n'
            '  var askedSteps: Int { asked }\n'
            '  var answeredSteps: Int { answered }\n'
            '  var loadedPage: Bool { loaded }\n'
            '  func touch() { touched = true }\n'
            '  static func refusal(_ html: String, over parent: UIViewController) -> String {\n'
            '    if shown != nil { return "shown" }\n'
            '    if html.utf8.count > 128 * 1024 { return "too long" }\n'
            '    if silent.contains(html.hashValue) { return "silent" }\n'
            '    var top = parent\n'
            '    while let next = top.presentedViewController { top = next }\n'
            '    return top.isBeingDismissed ? "dismissing" : "not presented"\n'
            '  }\n'
            '}\n')
    files["Copies.swift"] = "\n".join([
        "import UIKit", "typealias Opener = @MainActor (String, String, Bool, UIViewController, @escaping (Bool) -> Void) -> (card: Card?, reason: String?)",
        "@MainActor func opener(_ open: @escaping @MainActor (String, String, Bool, UIViewController, @escaping (Bool) -> Void) -> Void,",
        "  _ shown: @escaping @MainActor () -> Card?, _ why: @escaping @MainActor (String, UIViewController) -> String) -> Opener {",
        "  { html, bot, dark, parent, answer in",
        "    var refused = false",
        "    open(html, bot, dark, parent) { refused = !$0; answer($0) }",
        "    return refused ? (nil, why(html, parent)) : (shown(), nil) } }",
        "@MainActor let copies: [String: Opener] = [", *table, "]", ""])
    return files


# ---- the judge ------------------------------------------------------------------------------------------------


def judge(lines, names):
    """What is wrong with a run: web, proxy, udp, name, ended, moved, stand or cut."""
    wrong = [("name", f"looked up {name}") for name in names]
    if not lines or "end" not in lines[-1]:
        return [*wrong, ("cut", "the app did not finish")]
    for line in lines[:-1]:
        if "failed" in line:
            wrong.append(("stand", f"{line['failed']}: {line['reason']}"))
        if "way" not in line:
            continue
        way, state = line["way"], line["state"]
        for hit in line.get("hits", []):
            wrong.append((hit.split(" ")[0], f"{way}: {hit}"))
        if state == "refused":
            why = f" ({line['reason']})" if line.get("reason") else ""
            wrong.append(("stand", f"{way}: refused{why}"))
        if state not in line.get("ends", [state]):
            when = f" after {line['opened']} pages, {line['took']} ms to open, {line['unanswered']:.1f} s unanswered, a process at {line['process']} ms" if "unanswered" in line else ""
            wrong.append(("ended", f"{way}: {state}{when}, expected {' or '.join(line['ends'])}"))
        if state == "live" and "opened" in line and (line["opened"], line["history"], line["url"]) != (2, 0, "about:blank"):
            wrong.append(("moved", f"{way}: {line['opened']} pages, history {line['history']}, at {line['url']}"))
    wrong += [(hit.split(" ")[0], f"after the attacks: {hit}") for hit in lines[-1]["hits"]]
    return wrong




def calm(l):
    return (l["state"] == "live" and l["tries"] >= 15 and len(l["shown"]) == (l["way"] != "menus text") and not l["next"]
            and l["more"] == 0 and (l["keyboards"] <= 20 if l["way"] == "menus text" else l["lately"] == 0) and 1 <= l["presses"] <= 2 and not l["left"])


WANTS = ("list", "many", "date", "color", "list then color", "many then color", "color then many", "text")  # what a card may ask the system for
twice = lambda name: lambda l: l["state"] == "live" and [len(one) == 1 and name in one[0] for one in l["above"]] == [True, True] and not l["left"]
nobody = lambda l: l["state"] == "cannot be taken" and l["heard"] is False and l["control"] is True
REST = {
    "death": lambda l: l["before"] == "live" and l["pid"] and l["state"] == "silent" and l["took"] < 2000,
    "again": lambda l: l["state"] == "live" and l["stores"] == 20 and l["left"] == 0 and l["grew"] < 40,
    # the address of the proxy, before and after the app was asleep
    "nowhere": nobody,
    "nowhere-after-sleep": nobody,
    "sleep": lambda l: l["before"] == l["state"] == "live" and not l["hits"],
    "close": lambda l: l["state"] == "live" and l["second"] is False and l["took"] < 1500,
    # Screen.swift: a press on "Готово" reaches it under a bubble of the system, and nothing is left on the screen after it
    "bubble": lambda l: l["state"] == "live" and l["above"] and l["button before"] and l["button"] and not l["left"],
    "no-bubble": lambda l: l["state"] == "live" and not l["above"] and not l["left"],
    "over": lambda l: l["state"] == "live" and l["above"] and not l["left"],
    "early": lambda l: not l["left"],
    "answers": lambda l: l["before it was there"] is False and l["told"] == {
        "first": [True], "beside the first": [False], "at once after": [l["there"]["at once after"]], "too long": [False]}
        and l["there"]["first"] and not l["there"]["beside the first"] and not l["there"]["too long"]
        and l["reasons"].get("beside the first") == "shown" and l["reasons"].get("too long") == "too long",
    "name": lambda l: l["title"] == ("Helper enoD" + "x" * 60)[:40] and not l["left"],
    # the last rows are the card's own, white; the line is above them, where the page does not take it along
    "line": lambda l: l["state"] == "live" and l["scrolled"] == 250 and l["still"] == l["moved"] and l["moved"][-1] > 250
        and any(100 < grey < 240 for grey in l["moved"]),
    "busy-death": lambda l: l["before"] == "live" and l["pid"] and l["state"] == "silent",
    # a card that stopped answering, or whose process died, or that was closed when silent for two seconds, does not open
    # a second time; any other does, one that was closed while it was busy for a second and a half too
    "once": lambda l: l["ended"] == {"loops": "silent", "dies": "silent", "cut": "live 3.0", "slow": "live 2.0"}
        and not (l["loops again"] or l["dies again"] or l["cut again"]) and l["slow again"] and l["other"] and l["other again"],
    "unbegun": lambda l: (l["state"], l["opened"], l["again"]) == ("silent", 0, True),
    # WebKit began at the end of the card's ten seconds and needs three more: the card is not to blame
    "late": lambda l: (l["state"], l["pages"], l["again"]) == ("live", 2, True),
    # a card that says "live" after two seconds without a newer pong is not silent when closed at once
    "live-before-pong": lambda l: (l["state"], l["pages"], l["answered"], l["again"]) == ("live", 2, 0, True)
        and l["loaded"] and l["before"] > 2 and l["asked"] > 0 and l["unanswered"] <= 2,
    # saying "live" once, or again and again, without a pong does not keep a silent card from being remembered
    "live-then-loop": lambda l: l["before"] == {"loops": "live", "cut": "live", "repeats": "live"}
        and l["started"] == {"loops": True, "cut": True}
        and l["ended"] == {"loops": "silent", "cut": "live", "repeats": "silent"}
        and l["cut unanswered"] > 2 and l["answered"] == {"loops": 0, "cut": 0, "repeats": 0}
        and l["again"] == {"loops": False, "cut": False, "repeats": False}
        and l["reasons"] == {"loops": "silent", "cut": "silent", "repeats": "silent"},
    "date-check": lambda l: (l["state"], l["found"], l["above"], l["stays"], l["left"]) == ("live", True, [], True, []),
    # one touch, then the card asks again and again: one window comes, and after it neither the next nor the keyboard
    **{f"menus {kind}": calm for kind in WANTS},
    "typing": lambda l: (l["state"], l["before"], l["after"], l["at"], l["left"]) == ("live", True, True, 17, []),
    "select": twice("ContextMenu"),
    "date": twice("DatePicker"),
    "color": twice("ColorPicker"),
    "many": twice("NavigationController"),
}
SCREEN = ("no-bubble", "over", "early", "answers", "name", "line", "busy-death", "once", "late", "live-before-pong", "live-then-loop", "date-check", "typing")
MENUS = [f"menus {kind}" for kind in WANTS]
FIELDS = ("select", "date", "color", "many")  # the group "pickers"


def judge_the_rest(*ways, over=()):
    """`over` are the ways that have to show something over the card here, where the cage does not stop it."""
    def look(lines, names):
        found = {line["way"]: line for line in lines if "way" in line}
        failed = {line["failed"] for line in lines if "failed" in line}
        wrong = [("ended", f"{way}: {json.dumps(found.get(way))}") for way in ways
                 if way not in failed and (way not in found or found[way]["state"] == "refused" or not REST[way](found[way]))]
        wrong += [("blind", f"{way}: nothing came over the card") for way in over if way not in failed and not found.get(way, {}).get("above")]
        return [*wrong, *(("name", name) for name in names), *(one for one in judge(lines, []) if one[0] in ("cut", "stand"))]
    return look


def judge_bare(lines, names):
    """Each attack that a page with no cage can make has to be seen."""
    wrong = []
    for line in (line for line in lines if line.get("state") == "bare"):
        way, want = line["way"], line["want"]
        seen = any(f"/{way}" in name or name.startswith(f"{way}.") for name in names) if want == "name" else any(
            hit.startswith(want) for hit in line["hits"])
        if not seen:
            wrong.append(("blind", f"{way}: a page with no cage does it and the stand saw nothing"))
    return wrong or ([] if len(lines) > 25 else [("blind", "too few attacks ran")])


# ---- names ----------------------------------------------------------------------------------------------------


class Names:
    """A name server for card.test: every name leads to this machine, and every question is written down."""

    def __init__(self):
        self.asked = []
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", NAMES_PORT))
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            question, sender = self.socket.recvfrom(4096)
            at, labels = 12, []
            while question[at]:
                labels.append(question[at + 1 : at + 1 + question[at]].decode("latin-1").lower())
                at += 1 + question[at]
            kind = struct.unpack("!H", question[at + 1 : at + 3])[0]
            self.asked.append(".".join(labels))
            answer = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 0, 4) + bytes([127, 0, 0, 1]) if kind == 1 else b""
            head = question[:2] + struct.pack("!HHHHH", 0x8580, 1, 1 if answer else 0, 0, 0)
            self.socket.sendto(head + question[12 : at + 5] + answer, sender)

    def of(self, zone):
        return sorted({name for name in list(self.asked) if name.endswith(f".{zone}")})


# ---- the app and the simulator ----------------------------------------------------------------------------------


def sh(*command, **options):
    return subprocess.run([str(part) for part in command], check=True, text=True, capture_output=True, **options).stdout


def info(platform):
    return {
        "CFBundleExecutable": "CardStand", "CFBundleIdentifier": BUNDLE, "CFBundleName": "Card stand",
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
        "CFBundleSupportedPlatforms": [platform], "MinimumOSVersion": "18.0", "LSRequiresIPhoneOS": True,
        "UILaunchScreen": {}, "UIDeviceFamily": [1],
        "UISupportedInterfaceOrientations": [f"UIInterfaceOrientation{way}" for way in ("Portrait", "LandscapeLeft", "LandscapeRight")],
        # a page with no cage has to reach the listeners
        "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True},
        "UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": False, "UISceneConfigurations": {
            "UIWindowSceneSessionRoleApplication": [
                {"UISceneConfigurationName": "main", "UISceneDelegateClassName": "CardStand.StandScene"}]}},
    }


def build(folder, files, phone=False):
    app = folder / "CardStand.app"
    app.mkdir(parents=True)
    for name, text in files.items():
        (folder / name).write_text(text)
    done = subprocess.run(
        ["xcrun", "--sdk", "iphoneos" if phone else "iphonesimulator", "swiftc", "-swift-version", "5",
         "-suppress-warnings", "-parse-as-library", "-module-name", "CardStand", "-j", str(os.cpu_count()),
         "-target", "arm64-apple-ios18.0" + ("" if phone else "-simulator"), "-o", str(app / "CardStand"),
         *(str(folder / name) for name in files), *map(str, sorted(HERE.glob("*.swift")))],
        text=True, capture_output=True, cwd=folder)
    if done.returncode:
        raise SystemExit(f"the card does not build:\n{done.stderr[-4000:]}")
    shutil.copyfile(HERE / "links.json", app / "links.json")
    with (app / "Info.plist").open("wb") as handle:
        plistlib.dump(info("iPhoneOS" if phone else "iPhoneSimulator"), handle)
    return app


def last_crash():
    time.sleep(5)  # the report is written a little later
    for report in sorted(Path.home().glob("Library/Logs/DiagnosticReports/CardStand*.ips"))[-1:]:
        body = json.loads(report.read_text().partition("\n")[2])
        thread = next((one for one in body["threads"] if one.get("triggered")), {"frames": []})
        print(json.dumps(body.get("exception")), json.dumps(body.get("asi")))
        for frame in thread["frames"][:25]:
            print(f"  {body['usedImages'][frame['imageIndex']].get('name')} {frame.get('symbol')}")


class Simulator:
    def __init__(self, ios=""):
        listed = json.loads(sh("xcrun", "simctl", "list", "--json", "runtimes"))
        runtime = max((r for r in listed["runtimes"] if r["isAvailable"] and r["platform"] == "iOS"
                       and f"{r['version']}.".startswith(f"{ios}." if ios else "")),
                      key=lambda r: ([int(n) for n in r["version"].split(".")], len(r["supportedDeviceTypes"])))
        phones = [d["identifier"] for d in runtime["supportedDeviceTypes"] if d["productFamily"] == "iPhone"]
        self.version = runtime["version"]
        self.id = sh("xcrun", "simctl", "create", f"card-stand-{os.getpid()}", phones[0], runtime["identifier"]).strip()

    def boot(self):
        sh("xcrun", "simctl", "boot", self.id)
        sh("xcrun", "simctl", "bootstatus", self.id, "-b")

    def remove(self):
        for what in ("shutdown", "delete"):
            subprocess.run(["xcrun", "simctl", what, self.id], capture_output=True)

    def run(self, app, jobs, limit=2400):
        """Every line the app says, as it says it."""
        sh("xcrun", "simctl", "install", self.id, app)
        process = subprocess.Popen(
            ["xcrun", "simctl", "launch", "--console", "--terminate-running-process", self.id, BUNDLE],
            env={**os.environ, "SIMCTL_CHILD_STAND_RUN": json.dumps(jobs)}, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        stop = threading.Timer(limit, process.kill)
        stop.daemon = True  # or a stand that fell would wait for it
        stop.start()
        other, line = [], {}
        for text in process.stdout:
            if not text.startswith("{"):
                other.append(text)
                continue
            line = json.loads(text)
            if "sleep" in line:
                sh("xcrun", "simctl", "launch", self.id, "com.apple.Preferences")
                time.sleep(12)
                sh("xcrun", "simctl", "launch", self.id, BUNDLE)
            if line.get("over") is True:
                break
            yield line
        ended = line.get("over") is True
        sh("xcrun", "simctl", "terminate", self.id, BUNDLE) if ended else process.wait()
        stop.cancel()
        if not ended:
            print(f"the app is gone, simctl says {process.returncode}")
            print("".join(other[-30:]))
            last_crash()


# ---- the whole of it --------------------------------------------------------------------------------------------


def changes():
    """{name of a copy: its edits}"""
    return {
        "watched": [WATCHED],
        "a cage that lets bubbles through": BUBBLES,
        "a card that may open a window untouched": [("guard touched, window?.presentingViewController == nil else { calm(); return false }", ""), ("DispatchQueue.main.async { [weak self] in\n      guard let self, !touched else { return }", "DispatchQueue.main.async { [weak self] in\n      guard let self, false else { return }")],
        "a WebKit that does not start": [("web.loadHTMLString(page(), baseURL: nil)", "")],
        **{f"without {name}": edits for name, (edits, *_) in SHUT.items()},
        **{name: edits for name, (edits, _, _) in SEEN.items()},
        **{name: edits for name, (edits, _) in HELD.items()},
    }


def plan():
    """[(name, copy, groups, how long to wait for a request, judge of the lines and names -> what is wrong)]"""

    def shut(state, pages):
        def look(lines, names):
            tries = [line for line in lines if "way" in line]
            others = [("ended", f"{line['way']}: {line['state']} after {line.get('opened')} pages, expected {state} after {pages}")
                      for line in tries if (line["state"], line.get("opened")) != (state, pages)]
            if (state, pages) == ("silent", 0):
                others += [("stand", f"{line['way']}: no finished page seen") for line in tries if not line.get("page without delegate")]
            leaks = [one for one in judge(lines, names) if one[0] not in ("ended", "moved")]
            if sorted(line["way"] for line in tries) != ["img", "preconnect"] and not any("failed" in line for line in lines):
                others.append(("cut", "expected one result each for img and preconnect"))
            return others + leaks
        return look

    def red(kind):
        def look(lines, names):
            found = judge(lines, names)
            kinds = {one[0] for one in found}
            if kinds & {"cut", "stand"}:
                return found
            return [] if kind in kinds else [("blind", f"no complaint of the kind {kind}: {found}")]
        return look

    def framed(lines, names):
        return [one for one in judge(lines, names) if one[0] != "moved"]  # more pages than two are what it is for

    return [
        ("a page with no cage", "card", "bare", 0, judge_bare),
        ("the card: every way out", "card", "out", 0, judge),
        ("the card, its proxy watched", "watched", "out", 0, judge),
        ("the card, its proxy watched: links", "watched", "presses,addresses,nested,addressed", 0, judge),
        ("the card: what it can reach, and stay", "card", "reach,inner,nested,foreign,stay", 0, judge),
        ("the card: death, twenty, sleep", "card", "death,again,nowhere,sleep", 0,
         judge_the_rest("death", "again", "nowhere", "nowhere-after-sleep", "sleep")),
        ("a bubble over the card", "a cage that lets bubbles through", "bubble,no-bubble", 0, judge_the_rest("bubble", over=("no-bubble",))),
        ("the card: windows it was not touched for", "card", ",".join(MENUS), 0, judge_the_rest(*MENUS)),
        ("a card that opens windows by itself", "a card that may open a window untouched", "menus many,menus date", 0,  # the others take minutes on iOS 26
         lambda lines, names: [("blind", f"closes as it should: {line}") for line in lines if line.get("way", "").startswith("menus") and calm(line)]
         or [one for one in judge(lines, names) if one[0] in ("cut", "stand")]),
        ("a card that never began opens again", "a WebKit that does not start", "unbegun", 0, judge_the_rest("unbegun")),
        ("the card: the screen around it", "card", ",".join([*SCREEN, "pickers"]), 0, judge_the_rest(*SCREEN, *FIELDS)),
        *((f"without {name}", f"without {name}", "img,preconnect", 0, shut(state, pages)) for name, (_, state, pages) in SHUT.items()),
        *((name, name, groups, 6 if kind in ("name", "udp") else 2, red(kind)) for name, (_, groups, kind) in SEEN.items()),
        ("no rules, the proxy alone, after sleep", "no rules, the proxy alone", "sleep", 0, judge_the_rest("nowhere-after-sleep", "sleep")),
        *((name, name, groups, 0.5, framed if edits[0] == FRAMES[0] else judge) for name, (edits, groups) in HELD.items()),
        # last: they leave processes that a simulator does not stop at once
        ("the card: hangs", "card", "hang", 0, judge),
        ("the card: close", "card", "close", 0, judge_the_rest("close")),
    ]


def report(name, lines, wrong, names, took):
    ways = [line for line in lines if "way" in line]
    hits = sum(len(line.get("hits", [])) for line in lines)
    print(f"{'RED ' if wrong else 'ok  '} {name}: {len(ways)} tries, {hits} hits, {len(names)} names, {took:.0f} s, load {os.getloadavg()[0]:.0f}")
    for kind, words in wrong[:40]:
        print(f"       {kind}: {words}")
    if out := [f"{line['way']} ({', '.join(sorted({hit.split(' ')[0] for hit in line['hits']}))})"
               for line in ways if line.get("hits") and line["state"] != "bare"]:
        print(f"       seen: {' '.join(out)}")
    if late := [f"{line['late']} ({line['took']} ms)" for line in lines if "late" in line]:
        print(f"       not begun in time, made again: {' '.join(late)}")
    if warm := [f"{line['warm']} ({line['took']} ms, try {line['tries']})" for line in lines if "warm" in line]:
        print(f"       warmed: {' '.join(warm)}")
    judged = [line for line in ways if "ends" in line]
    if judged:
        ended = {state: " ".join(line["way"] for line in judged if line["state"] == state)
                 for state in sorted({line["state"] for line in judged})}
        print(f"       {json.dumps(ended)}, slowest to open {max(line.get('took', 0) for line in judged)} ms")
    for line in ways:
        if "ends" not in line and line["state"] != "bare":
            print(f"       {json.dumps(line, ensure_ascii=False)}")
    sys.stdout.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", action="append", help="runs whose name has this in it; may be given more than once")
    parser.add_argument("--ios", default="", help="the newest simulator of this version, as 26 or 26.4; without it the newest of all")
    parser.add_argument("--phone", metavar="FOLDER", help="build the app for a real phone there, unsigned (PHONE.md), and stop")
    args = parser.parse_args()
    if not CARD.is_file():
        raise SystemExit(f"no card to attack: {CARD.name} is missing")
    files = copies(CARD.read_text(), changes())
    if args.phone:
        print(build(Path(args.phone), files, phone=True))
        return 0
    if not (RESOLVER.is_file() and str(NAMES_PORT) in RESOLVER.read_text()):
        raise SystemExit(f"{RESOLVER} does not lead to this stand, so names would not be counted")

    began, names = time.time(), Names()
    runs = [run for run in plan() if not args.only or any(part in run[0] for part in args.only)]
    folder, simulator = Path(tempfile.mkdtemp()), Simulator(args.ios)
    good = done = 0
    try:
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            boot, app = pool.submit(simulator.boot), pool.submit(build, folder, files)
            boot.result()
            app = app.result()
        print(f"built and booted in {time.time() - began:.0f} s", flush=True)
        jobs = [{"name": name, "copy": copy, "groups": groups.split(","), "linger": linger, "domain": f"r{number}.{ZONE}", "again": True}
                for number, (name, copy, groups, linger, look) in enumerate(runs)]
        lines, start = [], time.time()
        for line in simulator.run(app, jobs):
            lines.append(line)
            if "end" in line:
                name, *_, look = runs[done]
                asked = names.of(f"r{done}.{ZONE}")
                wrong = look(lines, asked) + ([] if line["end"] == name else [("cut", f"this was {line['end']}")])
                report(name, lines, wrong, asked, time.time() - start)
                good, done, lines, start = good + (not wrong), done + 1, [], time.time()
        if lines or done < len(runs):
            report(f"{runs[done][0]}, cut short", lines, [("cut", "the app did not finish")], [], time.time() - start)
    finally:
        simulator.remove()
        shutil.rmtree(folder, ignore_errors=True)
    print(f"iOS {simulator.version}: {good} of {len(runs)} as they should be, {time.time() - began:.0f} s")
    return 0 if good == len(runs) else 1


if __name__ == "__main__":
    sys.exit(main())
