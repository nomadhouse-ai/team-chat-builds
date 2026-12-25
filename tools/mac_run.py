#!/usr/bin/env python3
"""Run the built app and check what only a running app can show (T525).

Only on a throwaway GitHub machine: it replaces the default keychain, edits
/etc/hosts and runs upstream code. The key it uses is made here and thrown away.

The app carries no signature of ours yet, so it is signed ad hoc with our own
rights file and the hardened runtime. That shows the rights are enough to run;
it cannot show how the Keychain treats a Developer ID signature.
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
        self.app = Path(args.app).resolve()
        self.stock = Path(args.stock).resolve()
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

    def add_block_key(self):
        """Block's two records, readable without a window by both apps under test."""
        for service in BLOCK_KEYS:
            sh("security", "add-generic-password", "-U", "-A", "-s", service, "-a", "human", "-w", self.key, self.keychain)
            sh(
                "security", "set-generic-password-partition-list", "-S",
                f"apple-tool:,apple:,unsigned:,teamid:{BLOCK_TEAM},cdhash:{self.cdhash}",
                "-s", service, "-a", "human", "-k", self.password, self.keychain,
            )

    def delete_block_key(self):
        for service in BLOCK_KEYS:
            sh("security", "delete-generic-password", "-s", service, "-a", "human", self.keychain)

    def sign(self):
        """Ad hoc, hardened runtime, our rights; the helpers get no rights at all."""
        rights = ROOT / "mac/files/src-tauri/entitlements.plist"
        tools = sorted((self.app / "Contents/Resources/bin").iterdir())
        for tool in tools:
            if tool.name != ".gitkeep":
                sh("codesign", "--force", "--options", "runtime", "--sign", "-", tool)
        sh("codesign", "--force", "--options", "runtime", "--entitlements", rights, "--sign", "-", self.app)
        sh("codesign", "--verify", "--strict", "--deep", self.app)
        got = sh("codesign", "--display", "--entitlements", "-", "--xml", self.app).stdout
        if plistlib.loads(got.encode()) != plistlib.loads(rights.read_bytes()):
            raise Failed("the signed app does not carry exactly our rights")
        for tool in tools:
            if tool.name != ".gitkeep" and sh("codesign", "--display", "--entitlements", "-", "--xml", tool).stdout.strip():
                raise Failed(f"{tool.name} carries rights")
        details = sh("codesign", "--display", "--verbose=4", self.app).stderr
        if "runtime" not in re.search(r"flags=\S+", details)[0]:
            raise Failed("the app is not under the hardened runtime")
        self.cdhash = re.search(r"^CDHash=([0-9a-f]{40})", details, re.M)[1]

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

    def names(self):
        text = self.dns_log.read_text(errors="replace")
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
        log = (self.out / f"{label}.log").open("w")
        self.process = subprocess.Popen(
            [str(app / "Contents/MacOS/Buzz")], stdout=log, stderr=log, cwd=self.home, env=environment
        )

    def stop(self):
        sh("screencapture", "-x", self.out / f"{self.label}.png", check=False)
        if self.process.poll() is not None:
            tail = (self.out / f"{self.label}.log").read_text(errors="replace")[-1500:]
            raise Failed(f"{self.label}: the app had quit (code {self.process.returncode})\n{tail}")
        self.process.terminate()
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(20)
        time.sleep(3)

    def data_file(self, name):
        return self.data / name

    # The checks

    def key_is_copied(self):
        self.start(self.app, "without-block-key")
        time.sleep(30)
        if self.has(OUR_KEY):
            raise Failed("a key appeared with no key of Block's to copy")
        self.stop()
        self.add_block_key()
        started = int(time.time())
        self.start(self.app, "first-launch")
        if not self.wait(90, lambda: self.has(OUR_KEY)):
            sh("screencapture", "-x", self.out / "first-launch-stuck.png", check=False)
            raise Failed("Block's key was not copied to ours")
        self.passed("key copied", f"{BLOCK_KEYS[0]} -> {OUR_KEY}")
        for host in HOSTS:
            if not self.wait(90, lambda: self.seen(443, host, started)):
                sh("screencapture", "-x", self.out / "first-launch-stuck.png", check=False)
                raise Failed(f"the app did not open a connection to {host}")
            self.passed(f"asks {host}", "TLS connection seen on this machine; nothing answers it")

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

    def key_survives_sign_out_in_buzz(self):
        seen = self.data_file(f".{OUR_STORE}.sign-outs-seen")
        if not seen.is_file() or seen.read_text() != "0":
            raise Failed(f"no sign-out record under our name: {seen.name}")
        # What Sign out in Buzz leaves: both of its records gone, its own count of sign-outs up.
        self.delete_block_key()
        self.data_file(f".{BLOCK_STORE}.sign-outs-finished").write_bytes(b"1")
        self.start(self.app, "after-buzz-sign-out")
        time.sleep(30)
        if not self.has(OUR_KEY):
            raise Failed("Sign out in Buzz deleted our key")
        self.stop()
        self.passed("key survives Sign out in Buzz", "Block's records deleted, ours still there")
        # The control: the same count under our own name does delete it.
        finished = self.data_file(f".{OUR_STORE}.sign-outs-finished")
        finished.write_bytes(b"1")
        self.start(self.app, "control-own-sign-out")
        gone = self.wait(60, lambda: not self.has(OUR_KEY))
        self.stop()
        if not gone:
            raise Failed("control failed: our own sign-out record did not delete the key, so the check above proves nothing")
        self.passed("control", "our own sign-out record does delete the key")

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
        self.add_block_key()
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
        self.start(self.app, "ours-with-plugin")
        ran = self.wait(max(60, int(took * 3)), lambda: self.seen(19443))
        self.stop()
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

    def network(self, baseline):
        names = sorted(self.names() - baseline)
        outside = sorted(
            f"{name} {address}" for name, address in self.remotes
            if not address.startswith(("127.0.0.1:", "[::1]:"))
        )
        (self.out / "names.txt").write_text("\n".join(names) + "\n")
        (self.out / "remote-addresses.txt").write_text("\n".join(outside) + "\n")
        print("names asked while the apps ran:", *names, sep="\n  ")
        print("addresses outside this machine:", *outside, sep="\n  ")
        forbidden = [name for name in names if any(word in name for word in NEVER)]
        if forbidden:
            raise Failed(f"asked for a switched-off address: {forbidden}")
        self.passed("network", f"{len(names)} names, {len(outside)} outside addresses, none switched off")

    def all(self):
        self.sign()
        self.passed("signature", "ad hoc, hardened runtime, microphone and camera only; helpers have no rights")
        self.hosts()
        self.new_keychain()
        self.start_watching()
        time.sleep(30)
        sh("sudo", "dscacheutil", "-flushcache")
        self.capture_works()
        baseline = self.names()
        try:
            self.key_is_copied()
            self.pairing_is_refused()
            self.key_survives_sign_out_in_buzz()
            # Names are compared before stock Buzz runs: its addresses are not ours.
            self.network(baseline)
            self.watching = False
            self.plugins_from_outside_do_not_run()
            self.rights_are_enough()
        finally:
            self.watching = False
            if self.process and self.process.poll() is None:
                self.process.kill()
            (self.out / "report.json").write_text(json.dumps(self.results, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    for name in ("app", "stock", "buzzodz", "out"):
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
