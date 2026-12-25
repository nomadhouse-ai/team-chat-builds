#!/usr/bin/env python3
"""Run the app beside stock Buzz and check what only running apps can show (T525, T519).

Only on a throwaway GitHub machine: it replaces the default keychain, edits
/etc/hosts and runs upstream code. The key it uses is made here and thrown away.

With --app (the unsigned build) the app is signed ad hoc with our own rights file
and the hardened runtime. That shows the rights are enough to run; it cannot show
how the Keychain treats a Developer ID signature. With --dmg (the signed release)
nothing is re-signed: the signature and notarisation are checked first.

macOS asks about the keychain in windows of its own. They are counted, read and
answered as a colleague would answer; what cannot be driven is reported as a
step for a person.
"""
import argparse
import json
import os
import plistlib
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OURS = "ai.nomadhouse.team.mac"
THEIRS = "xyz.block.buzz.desktop"
OUR_KEY = "ai.nomadhouse.team.mac.identity"
OUR_STORE = "ai.nomadhouse.team.mac.identity-store"
# Block's own two records of the key, the current one and the one from before 1.0.
BLOCK_KEYS = ["xyz.block.buzz.desktop.identity", "dev.local.buzz.foundation.identity"]
BLOCK_STORE = "dev.local.buzz.foundation.identity"
BLOCK_TEAM = "EYF346PHUG"
TEAM = "CB78CQ925X"
# What only our Developer ID signature satisfies (Apple's Developer ID markers, our team, our app).
REQUIREMENT = (
    f'=anchor apple generic and identifier "{OURS}"'
    " and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
    " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
    f" and certificate leaf[subject.OU] = {TEAM}"
)
APPLICATIONS = Path("/Applications")
FOR_A_PERSON = [
    "The first open of the downloaded app: macOS asks whether to open it; here the program is started directly.",
    "The microphone, camera and notification permission windows.",
    "The dashboard: Google sign-in, and staying signed in after a restart.",
    "Joining our server with a real account: this machine never connects to it.",
]
REFUSED = "NomadHub does not let other programs act as you"
UNKNOWN = "This Buzz credential was revoked"
HOSTS = ["team.nomadhouse.ai", "updates.nomadhouse.ai"]
NEVER = ("builderlab", "push.buzz.xyz", "sentry")
CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


class Failed(Exception):
    pass


def nsec(raw=None):
    """A new random key in the form the app saves (bech32, NIP-19)."""

    def polymod(values):
        chk = 1
        for value in values:
            top = chk >> 25
            chk = (chk & 0x1FFFFFF) << 5 ^ value
            for i, generator in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
                chk ^= generator if (top >> i) & 1 else 0
        return chk

    hrp = "nsec"
    bits = "".join(f"{byte:08b}" for byte in raw or secrets.token_bytes(32))
    bits += "0" * (-len(bits) % 5)
    data = [int(bits[i : i + 5], 2) for i in range(0, len(bits), 5)]
    expanded = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    check = polymod(expanded + data + [0] * 6) ^ 1
    data += [(check >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(CHARSET[d] for d in data)


def server_name(hello):
    """The host a TLS ClientHello asks for, or None."""
    try:
        if hello[0] != 0x16 or hello[5] != 0x01:
            return None
        at = 5 + 4 + 2 + 32
        at += 1 + hello[at]
        at += 2 + int.from_bytes(hello[at : at + 2], "big")
        at += 1 + hello[at]
        end = at + 2 + int.from_bytes(hello[at : at + 2], "big")
        at += 2
        while at < end:
            kind = int.from_bytes(hello[at : at + 2], "big")
            size = int.from_bytes(hello[at + 2 : at + 4], "big")
            if kind == 0:
                length = int.from_bytes(hello[at + 7 : at + 9], "big")
                return hello[at + 9 : at + 9 + length].decode("ascii")
            at += 4 + size
    except (IndexError, UnicodeDecodeError):
        pass
    return None


def listen(log, ports):
    """Note every connection to this machine's ports and the host it asked for."""

    def serve(family, address, port):
        server = socket.socket(family, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((address, port))
        server.listen(64)
        while True:
            client, _ = server.accept()
            threading.Thread(target=note, args=(client, port), daemon=True).start()

    def note(client, port):
        client.settimeout(5)
        try:
            data = client.recv(4096)
        except OSError:
            data = b""
        with open(log, "a") as out:
            out.write(f"{time.time():.0f} {port} {server_name(data) or '-'}\n")
        client.close()

    for port in ports:
        for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            threading.Thread(target=serve, args=(family, address, port), daemon=True).start()
    while True:
        time.sleep(3600)


def sh(*command, check=True, timeout=120, **more):
    result = subprocess.run(
        [str(part) for part in command], capture_output=True, text=True, timeout=timeout, **more
    )
    if check and result.returncode:
        # The command line can hold the throwaway key; name the program only.
        raise Failed(f"{command[0]} {command[1]} failed ({result.returncode}): {result.stderr.strip()[-800:]}")
    return result


class Run:
    def __init__(self, args):
        self.app = APPLICATIONS / "NomadHub.app"
        self.stock = APPLICATIONS / "Buzz.app"
        self.source = Path(args.dmg or args.app).resolve()
        self.signed = bool(args.dmg)
        self.stock_source = Path(args.stock).resolve()
        self.questions = {}
        self.person = []
        self.buzzodz = Path(args.buzzodz).resolve()
        self.out = Path(args.out).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.home = Path.home()
        self.data = self.home / "Library/Application Support"
        self.keychain = self.out.parent / "t525.keychain-db"
        self.password = secrets.token_hex(16)
        self.key = nsec()
        self.connections = self.out / "connections.log"
        self.results = {}
        self.remotes = set()
        self.process = None

    def passed(self, name, detail):
        self.results[name] = detail
        print(f"ok {name}: {detail}", flush=True)

    # The machine

    def hosts(self):
        """Point our two public hosts at this machine, so nothing live is touched."""
        lines = "".join(f"\n{address} {host}" for host in HOSTS for address in ("127.0.0.1", "::1"))
        sh("sudo", "tee", "-a", "/etc/hosts", input=lines + "\n")

    def new_keychain(self):
        sh("security", "create-keychain", "-p", self.password, self.keychain)
        sh("security", "set-keychain-settings", self.keychain)
        sh("security", "unlock-keychain", "-p", self.password, self.keychain)
        sh("security", "list-keychains", "-d", "user", "-s", self.keychain)
        sh("security", "default-keychain", "-d", "user", "-s", self.keychain)

    def has(self, service):
        return sh("security", "find-generic-password", "-s", service, "-a", "human", self.keychain, check=False).returncode == 0

    def add_block_key(self, anyone=False):
        """Block's two records of the key. As Buzz makes them, only Buzz reads them without a question;
        `anyone` also lets our app read them, for steps that are about something else."""
        self.delete_block_key(check=False)
        partitions = f"apple-tool:,teamid:{BLOCK_TEAM}"
        if anyone:
            partitions += f",apple:,unsigned:,teamid:{TEAM},cdhash:{self.cdhash}"
        for service in BLOCK_KEYS:
            self.add_record(service, ["-A"] if anyone else ["-T", self.stock], partitions)

    def add_record(self, service, access, partitions):
        sh("security", "add-generic-password", *access, "-s", service, "-a", "human", "-w", self.key, self.keychain)
        sh(
            "security", "set-generic-password-partition-list", "-S", partitions,
            "-s", service, "-a", "human", "-k", self.password, self.keychain,
        )

    def delete_block_key(self, check=True):
        for service in BLOCK_KEYS:
            sh("security", "delete-generic-password", "-s", service, "-a", "human", self.keychain, check=check)

    # The two apps

    def install(self):
        sh("ditto", self.stock_source, self.stock, timeout=300)
        if not self.signed:
            sh("ditto", self.source, self.app, timeout=300)
            return
        volume = self.out.parent / "signed-volume"
        sh("hdiutil", "attach", self.source, "-readonly", "-nobrowse", "-mountpoint", volume, timeout=300)
        try:
            sh("ditto", volume / "NomadHub.app", self.app, timeout=300)
        finally:
            sh("hdiutil", "detach", volume, check=False)

    def rights_of(self, path):
        got = sh("codesign", "--display", "--entitlements", "-", "--xml", path).stdout.strip()
        return plistlib.loads(got.encode()) if got else {}

    def tools(self):
        return [tool for tool in sorted((self.app / "Contents/Resources/bin").iterdir()) if tool.name != ".gitkeep"]

    def sign(self):
        """Ad hoc, hardened runtime, our rights; the helpers get no rights at all."""
        rights = ROOT / "mac/files/src-tauri/entitlements.plist"
        for tool in self.tools():
            sh("codesign", "--force", "--options", "runtime", "--sign", "-", tool)
        sh("codesign", "--force", "--options", "runtime", "--entitlements", rights, "--sign", "-", self.app)

    def check_release(self):
        """The signed release, as a colleague's Mac would judge it."""
        sh("codesign", "--verify", "--strict", "-R", REQUIREMENT, self.app)
        for tool in self.tools():
            if f"TeamIdentifier={TEAM}" not in sh("codesign", "--display", "--verbose=4", tool).stderr:
                raise Failed(f"{tool.name} is not signed by our team")
        # Asks Apple for the ticket, whatever Gatekeeper on this machine is set to.
        sh("codesign", "--verify", "--strict", "-R", "=notarized", "--check-notarization", self.app)
        assessed = sh("spctl", "--assess", "--type", "execute", "--verbose=4", self.app, check=False)
        said = (assessed.stderr + assessed.stdout).strip()
        if "security disabled" in said:
            self.person.append("Gatekeeper is switched off on GitHub's machine; a person sees the app open without a warning.")
        elif assessed.returncode or "source=Notarized Developer ID" not in said:
            raise Failed(f"Gatekeeper does not accept the app: {said}")
        sh("xcrun", "stapler", "validate", self.app)
        image = sh("xcrun", "stapler", "validate", self.source, check=False)
        self.passed("release", f"team {TEAM}, notarised and stapled; " + said.replace("\n", ", "))
        self.passed("disk image", "stapled" if image.returncode == 0 else "not stapled (the app inside is)")

    def check_signature(self):
        if self.signed:
            self.check_release()
        else:
            self.sign()
        sh("codesign", "--verify", "--strict", "--deep", self.app)
        rights = plistlib.loads((ROOT / "mac/files/src-tauri/entitlements.plist").read_bytes())
        if self.rights_of(self.app) != rights:
            raise Failed("the signed app does not carry exactly our rights")
        for tool in self.tools():
            if self.rights_of(tool):
                raise Failed(f"{tool.name} carries rights")
        details = sh("codesign", "--display", "--verbose=4", self.app).stderr
        if "runtime" not in re.search(r"flags=\S+", details)[0]:
            raise Failed("the app is not under the hardened runtime")
        self.cdhash = re.search(r"^CDHash=([0-9a-f]{40})", details, re.M)[1]
        kind = "Developer ID" if self.signed else "ad hoc"
        self.passed("signature", f"{kind}, hardened runtime, microphone and camera only; helpers have no rights")

    # What macOS asks, and what a person would click

    def ui(self, *command):
        """tools/mac_ui.js; None when macOS would not let it look or click."""
        try:
            result = sh("osascript", "-l", "JavaScript", ROOT / "tools/mac_ui.js", *command, check=False, timeout=90)
        except subprocess.TimeoutExpired:
            return None
        if result.returncode:
            print(f"ui {command[0]}: {result.stderr.strip()[-300:]}", flush=True)
            return None
        return json.loads(result.stdout)

    def shot(self, name):
        sh("screencapture", "-x", self.out / f"{name}.png", check=False)

    def until(self, seconds, condition, stage):
        """Wait for condition(), answering what macOS asks meanwhile. Returns its questions."""
        asked, known = [], set()
        end = time.monotonic() + seconds
        while True:
            windows = self.ui("windows") or []
            new = {w["id"] for w in windows if w["owner"] == "SecurityAgent"} - known
            if new:
                known |= new
                time.sleep(1)
                self.shot(f"{stage}-question-{len(asked) + 1}")
                answer = self.ui("answer", self.password) or {"texts": [], "pressed": ""}
                print(f"{stage}: macOS asks {answer}", flush=True)
                asked.append(answer)
                time.sleep(3)
            if condition() or time.monotonic() >= end:
                self.questions.setdefault(stage, []).extend(asked)
                return asked
            time.sleep(1)

    # Watching

    def start_watching(self):
        self.listener = subprocess.Popen(
            ["sudo", sys.executable, "-I", str(Path(__file__).resolve()), "listen", str(self.connections), "443", "19443", "19444"]
        )
        self.dns_log = self.out / "dns.log"
        self.dns = subprocess.Popen(
            ["sudo", "tcpdump", "-i", "any", "-n", "-l", "-s", "0", "udp", "port", "53"],
            stdout=self.dns_log.open("w"), stderr=subprocess.DEVNULL,
        )
        self.watching = True
        threading.Thread(target=self.sample, daemon=True).start()

    def sample(self):
        """Where the app's processes are connected, once a second."""
        while self.watching:
            listed = subprocess.run(["lsof", "+c", "0", "-nP", "-i"], capture_output=True, text=True).stdout
            for line in listed.splitlines():
                name = line.split(" ", 1)[0]
                if name.startswith(("Buzz", "buzz", "goose", "com.apple.WebKit")) and "->" in line:
                    self.remotes.add((name, line.split("->", 1)[1].split()[0]))
            time.sleep(1)

    def capture_works(self):
        """A lookup of our own shows up, so silence about the app means something."""
        sh("dscacheutil", "-q", "host", "-a", "name", "example.com", check=False)
        if not self.wait(20, lambda: "example.com" in self.names()):
            raise Failed("the DNS capture does not see lookups")

    def names(self, since=0):
        text = self.dns_log.read_text(errors="replace")[since:]
        return set(re.findall(r" (?:A|AAAA|HTTPS|Type65)\? (\S+?)\.? ", text))

    def seen(self, port, host=None, since=0):
        if not self.connections.is_file():
            return False
        rows = (line.split() for line in self.connections.read_text().splitlines())
        return any(int(t) >= since and int(p) == port and (host is None or h == host) for t, p, h in rows)

    def wait(self, seconds, condition):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(1)
        return condition()

    # The apps

    def start(self, app, label):
        environment = {
            "HOME": str(self.home), "PATH": "/usr/bin:/bin", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
            "USER": os.environ.get("USER", "runner"), "LOGNAME": os.environ.get("USER", "runner"),
        }
        self.label = label
        self.program = app / "Contents/MacOS/Buzz"
        log = (self.out / f"{label}.log").open("w")
        self.process = subprocess.Popen(
            [str(self.program)], stdout=log, stderr=log, cwd=self.home, env=environment
        )

    def stop(self):
        self.shot(self.label)
        if self.process.poll() is not None:
            tail = (self.out / f"{self.label}.log").read_text(errors="replace")[-1500:]
            raise Failed(f"{self.label}: the app had quit (code {self.process.returncode})\n{tail}")
        self.quit()

    def quit(self):
        """End the app we started, and one it may have restarted itself as."""
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(20)
        for pid in sh("pgrep", "-f", str(self.program), check=False).stdout.split():
            sh("kill", pid, check=False)
        time.sleep(3)

    def data_file(self, name):
        return self.data / name

    # The checks

    def press(self, label, steps):
        """Drive stock Buzz by its own buttons; the step it stopped at, or None."""
        for number, (needed, *command) in enumerate(steps, 1):
            done = self.ui(*command)
            # A screen may still be drawing, and a page does not always turn at the first press:
            # wait, press the step before again, then this one.
            for _ in range(3):
                if not needed or (done and done["found"]):
                    break
                if number > 1:
                    self.ui(*steps[number - 2][1:])
                self.until(8, lambda: False, label)
                done = self.ui(*command)
            self.until(4, lambda: False, label)
            self.shot(f"{label}-{number}")
            if needed and not (done and done["found"]):
                tree = self.ui("tree", "Buzz")
                (self.out / f"{label}-tree.json").write_text(json.dumps(tree, ensure_ascii=False, indent=1))
                # A typed step carries the throwaway key; name the step, not what it typed.
                return f"{number} ({command[0]} {command[2] if command[0] != 'type' else 'the key'})"
        return None

    def buzz_saves_the_key_itself(self):
        """The record a colleague's Mac has: made by stock Buzz, with Block's own access list."""
        self.start(self.stock, "buzz-before")
        self.until(30, lambda: False, "buzz-import")
        stopped = self.press("buzz-import", [
            (True, "press", "Buzz", "I’ve used Buzz before"),
            (False, "press", "Buzz", "Use my private key"),
            (True, "type", "Buzz", self.key),
        ])
        if stopped is None:
            self.until(60, lambda: self.has(BLOCK_KEYS[0]), "buzz-import")
        made = self.has(BLOCK_KEYS[0])
        self.quit()
        if made:
            self.passed("Buzz's own record", "stock Buzz imported the key and saved it itself")
            # A Mac that had Buzz from before 1.0 keeps a second record; its Sign out must remove both.
            self.add_record(BLOCK_KEYS[1], ["-T", self.stock], f"apple-tool:,teamid:{BLOCK_TEAM}")
            return
        self.person.append(
            f"Importing the key into the old Buzz could not be driven (stopped at step {stopped or 'after the key'}); "
            "its record was made by a command with the same access list. A person checks the first start on a real record."
        )
        self.add_block_key()

    def first_start_copies_the_key(self):
        started = int(time.time())
        self.start(self.app, "first-start")
        asked = self.until(120, lambda: self.has(OUR_KEY), "first-start")
        if not self.has(OUR_KEY):
            self.shot("first-start-stuck")
            if not asked:
                raise Failed("Block's key was not copied to ours, and macOS asked nothing")
            self.quit()
            self.person.append(
                "First start: the keychain question could not be answered from here. "
                "A person must type the Mac password, press Always Allow, and see the chat open with the same npub."
            )
            self.add_block_key(anyone=True)
            started = int(time.time())
            self.start(self.app, "first-start-allowed")
            if not self.wait(90, lambda: self.has(OUR_KEY)):
                raise Failed("Block's key was not copied to ours even when the app was allowed to read it")
        if not asked:
            raise Failed("macOS asked nothing at the first start: only a replaced record opens silently")
        self.passed("key copied", f"{BLOCK_KEYS[0]} -> {OUR_KEY}; macOS asked {len(asked)} times")
        for host in HOSTS:
            self.until(90, lambda: self.seen(443, host, started), "first-start")
            if not self.seen(443, host, started):
                self.shot("first-start-stuck")
                raise Failed(f"the app did not open a connection to {host}")
            self.passed(f"asks {host}", "TLS connection seen on this machine; nothing answers it")

    def start_asks_nothing(self, label, name):
        started = int(time.time())
        self.start(self.app, label)
        asked = self.until(60, lambda: False, label)
        reached = self.seen(443, "team.nomadhouse.ai", started)
        self.stop()
        if asked:
            raise Failed(f"{name}: macOS asked again: {asked}")
        if not self.has(OUR_KEY) or not reached:
            raise Failed(f"{name}: the app did not have its key, or did not go to the server")
        self.passed(name, "no question, our key is there, the app goes to the server")

    def press_sign_out(self):
        return self.press("sign-out", [
            (True, "menu", "Buzz", "Buzz", "Settings…"),
            (False, "press", "Buzz", "Identity"),
            # The button is on the back of the identity card.
            (True, "press", "Buzz", "More options"),
            (True, "press", "Buzz", "Remove from device"),
            (False, "press", "Buzz", "Copy private key"),
            (True, "press", "Buzz", "I have my key"),
            (True, "press", "Buzz", "Remove from device"),
        ])

    def sign_out_in_buzz(self):
        seen = self.data_file(f".{OUR_STORE}.sign-outs-seen")
        if not seen.is_file() or seen.read_text() != "0":
            raise Failed(f"no sign-out record under our name: {seen.name}")

        def gone():
            return not any(self.has(service) for service in BLOCK_KEYS)

        self.start(self.stock, "buzz-sign-out")
        self.until(30, lambda: False, "sign-out")
        stopped = self.press_sign_out()
        if stopped is None:
            self.until(30, gone, "sign-out")
            if not gone():
                # Buzz quits to sign out and finishes when it next starts, as on a person's Mac.
                self.quit()
                self.start(self.stock, "buzz-finishes-sign-out")
                self.until(60, gone, "sign-out")
        driven = gone()
        self.shot("buzz-signed-out")
        self.quit()
        if driven:
            self.passed("Sign out in Buzz", "pressed in Buzz itself; both of its records are gone")
        else:
            self.person.append(
                f"Sign out in the old Buzz could not be pressed from here (stopped at step {stopped or 'after the last button'}). "
                "A person must press Settings, Remove from device, confirm, and see that both of Buzz's records are gone."
            )
            # Its effect, so that the rest can be checked: both records gone, its count of sign-outs up.
            self.delete_block_key(check=False)
            self.data_file(f".{BLOCK_STORE}.sign-outs-finished").write_bytes(b"1")
        self.start_asks_nothing("after-buzz-sign-out", "key survives Sign out in Buzz")

    def own_sign_out_deletes_the_key(self):
        """The control: the same count under our own name does delete it."""
        self.data_file(f".{OUR_STORE}.sign-outs-finished").write_bytes(b"1")
        self.start(self.app, "control-own-sign-out")
        self.until(60, lambda: not self.has(OUR_KEY), "control-own-sign-out")
        deleted = not self.has(OUR_KEY)
        self.stop()
        if not deleted:
            raise Failed("control failed: our own sign-out record did not delete the key, so the check above proves nothing")
        self.passed("control", "our own sign-out record does delete the key")

    def pairing_is_refused(self):
        """The app is running from key_is_copied."""
        advert = self.home / f".buzz-foundation/credential-providers/{OURS}.json"
        if not self.wait(60, advert.is_file):
            raise Failed("the app did not advertise its local service")
        url = json.loads(advert.read_text())["url"]
        for label, method, params, token, expected in (
            ("pair", "pair", ["t525", "wss://team.nomadhouse.ai"], None, ("denied", REFUSED)),
            # A real earlier approval is refused in the unit tests; here only a token it never saw.
            ("a token it does not know", "get_public_key", [], secrets.token_hex(32), ("revoked", UNKNOWN)),
        ):
            headers = {"Buzz-Credential-Provider": "1", "Content-Type": "application/json"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            body = json.dumps({"id": "t525", "method": method, "params": params}).encode()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=20) as reply:
                    answer = json.load(reply)
            except urllib.error.HTTPError as error:
                answer = json.load(error)
            if (answer.get("error"), answer.get("message")) != expected:
                raise Failed(f"{label}: expected {expected}, got {answer}")
            self.passed(f"refuses {label}", expected[1])
        started = time.monotonic()
        tool = self.app / "Contents/Resources/bin/buzz"
        result = sh(tool, "--relay", "wss://team.nomadhouse.ai", "auth", "desktop", "pair", check=False, timeout=60)
        said = result.stdout + result.stderr
        if result.returncode == 0 or REFUSED not in said:
            raise Failed(f"buzz auth desktop pair: {result.returncode} {said.strip()[-500:]}")
        self.passed("buzz auth desktop pair", f"refused in {time.monotonic() - started:.1f} s")
        self.stop()

    def plugin(self, identifier, port):
        """An outside plugin written into the data folder, with no window."""
        source = self.out / f"probe-{port}"
        source.mkdir(exist_ok=True)
        (source / "manifest.json").write_text(json.dumps({"id": "t525.probe", "name": "Probe", "apiVersion": 1}))
        (source / "plugin.js").write_text(
            'export const inject = ["pages"];\n'
            f'export function apply() {{ new WebSocket("wss://127.0.0.1:{port}/"); }}\n'
        )
        home = self.data / identifier
        for command in (["install", source], ["enable", "t525.probe"]):
            sh(self.buzzodz, "--home", home, "plugin", *command)
        listed = sh(self.buzzodz, "--home", home, "plugin", "list").stdout
        if "t525.probe" not in listed:
            raise Failed(f"the probe is not installed in {identifier}: {listed}")

    def plugins_from_outside_do_not_run(self):
        self.add_block_key(anyone=True)
        # The control first: stock Buzz must run the probe, or its silence in ours means nothing.
        self.plugin(THEIRS, 19444)
        started = time.monotonic()
        self.start(self.stock, "stock-with-plugin")
        ran = self.wait(120, lambda: self.seen(19444))
        took = time.monotonic() - started
        self.stop()
        if not ran:
            raise Failed("control failed: stock Buzz did not run the probe either")
        self.passed("control", f"stock Buzz 1.0.22 ran the outside plugin after {took:.0f} s")
        self.plugin(OURS, 19443)
        # Buzz acts on a sign-out it has not seen yet by deleting its own record, so make it again.
        self.add_block_key(anyone=True)
        self.start(self.app, "ours-with-plugin")
        # This start copies from a record anyone may read, which is what a replaced record looks like.
        asked = self.until(max(60, int(took * 3)), lambda: self.seen(19443), "replaced-record")
        ran = self.seen(19443)
        self.stop()
        if not asked and self.has(OUR_KEY):
            self.passed("replaced record", "a record any program may read is copied with no question: stop on silence")
        if ran:
            raise Failed("an outside plugin ran in NomadHub")
        if not self.has(OUR_KEY):
            raise Failed("the app did not have its key, so plugins may never have loaded")
        self.passed("outside plugin", "installed and enabled in the data folder, did not run")

    def rights_are_enough(self):
        log = sh(
            "log", "show", "--last", "20m", "--style", "compact", "--predicate",
            'eventMessage CONTAINS[c] "library validation" OR eventMessage CONTAINS[c] "disable-library-validation"',
            check=False, timeout=300,
        ).stdout
        # The bundle is NomadHub; the program inside keeps upstream's name.
        ours = [line for line in log.splitlines() if "NomadHub" in line or "Buzz" in line]
        (self.out / "library-validation.log").write_text(log)
        if ours:
            raise Failed("the app asked for the right we removed:\n" + "\n".join(ours[:10]))
        self.passed("rights", "no library validation refusal names the app")

    def network(self, since, quiet):
        asked = self.names(since)
        names = sorted(asked - quiet)
        outside = sorted(
            f"{name} {address}" for name, address in self.remotes
            if not address.startswith(("127.0.0.1:", "[::1]:"))
        )
        (self.out / "names.txt").write_text("\n".join(names) + "\n")
        (self.out / "remote-addresses.txt").write_text("\n".join(outside) + "\n")
        print("names asked while our app ran:", *names, sep="\n  ")
        print("addresses outside this machine:", *outside, sep="\n  ")
        forbidden = sorted(name for name in asked if any(word in name for word in NEVER))
        if forbidden:
            raise Failed(f"asked for a switched-off address: {forbidden}")
        self.passed("network", f"{len(names)} names, {len(outside)} outside addresses, none switched off")

    def report(self):
        text = json.dumps(
            {"checked": self.results, "questions": self.questions, "for a person": self.person + FOR_A_PERSON},
            indent=2, ensure_ascii=False,
        )
        (self.out / "report.json").write_text(text + "\n")
        print("for a person:", *self.person, *FOR_A_PERSON, sep="\n  ")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a") as out:
                out.write(f"```json\n{text}\n```\n")

    def all(self):
        self.install()
        self.check_signature()
        self.hosts()
        self.new_keychain()
        if not self.ui("windows"):
            raise Failed("the list of windows is empty, so no question of macOS would be seen")
        self.start_watching()
        try:
            self.buzz_saves_the_key_itself()
            time.sleep(30)
            sh("sudo", "dscacheutil", "-flushcache")
            start = len(self.dns_log.read_text(errors="replace"))
            self.capture_works()
            time.sleep(30)
            quiet = self.names(start)
            since = len(self.dns_log.read_text(errors="replace"))
            self.remotes.clear()
            self.first_start_copies_the_key()
            self.pairing_is_refused()
            self.start_asks_nothing("second-start", "second start")
            # Names are compared before stock Buzz runs again: its addresses are not ours.
            self.network(since, quiet)
            self.watching = False
            self.sign_out_in_buzz()
            self.own_sign_out_deletes_the_key()
            self.plugins_from_outside_do_not_run()
            self.rights_are_enough()
        finally:
            self.watching = False
            if self.process and self.process.poll() is None:
                self.process.kill()
            self.report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    ours = run.add_mutually_exclusive_group(required=True)
    ours.add_argument("--app", help="the unsigned build")
    ours.add_argument("--dmg", help="the signed release")
    for name in ("stock", "buzzodz", "out"):
        run.add_argument(f"--{name}", required=True)
    ears = commands.add_parser("listen")
    ears.add_argument("log")
    ears.add_argument("ports", type=int, nargs="+")
    args = parser.parse_args()
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" and args.command == "run":
        print("mac_run.py runs only on a throwaway GitHub machine", file=sys.stderr)
        return 2
    if args.command == "listen":
        listen(args.log, args.ports)
    try:
        Run(args).all()
    except (Failed, subprocess.TimeoutExpired) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
