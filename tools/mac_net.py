#!/usr/bin/env python3
"""Record every host NomadHub for Mac talks to, and fail on one outside mac/hosts.txt (T548).

Only on a throwaway GitHub machine, with a key made there. team.nomadhouse.ai is this machine: a relay of
upstream's own, built beside it, answers under a certificate made for this run. Everything else is the
real network. tcpdump records every packet of the machine with the process it belongs to; what is kept
are names and ports, never contents.

What this cannot see: the name inside QUIC (it is taken from the DNS answer), a lookup over encrypted DNS
(the connection is still seen), a host only a real account, a real message or a person's click would reach,
and a helper that starts and ends between two looks at the process list, outside the app's own tools.
"""
import argparse
import fnmatch
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_run  # noqa: E402
from mac_run import HOSTS, Failed, sh  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APPROVED = ROOT / "mac/hosts.txt"
APP = Path("/Applications/NomadHub.app")
RELAY_PORT = 3000
HEADER = re.compile(r"^(\d+\.\d+) \(([^)]*)\)")
HEX = re.compile(r"^\s+0x[0-9a-f]{4}:\s+((?:[0-9a-f]{2,4}(?: |$))+)")
FIVE_MINUTES = 300
S3_PORT = 5000
PROBE_PORT = 8765  # stands for any service a reader's Mac runs: no message may make the app connect to it
# One of the ready avatars upstream offers for agents.
AVATAR = "https://dwwgwmfqqjotj.cloudfront.net/avatars/20261030T174937230Z/poster/buzzies/buzzies-1.png"


# --- what tcpdump printed ---------------------------------------------------------------------------

def owner(field):
    """"proc name:pid" as (name, pid)."""
    name, _, pid = field.partition(" ")[2].rpartition(":")
    return (name, int(pid)) if pid.isdigit() else None


def packets(lines):
    """(time, proc, eproc, bytes from the IP header) for each packet of `tcpdump -k NP -x -tt`."""
    head, data = None, []

    def done():
        if head and data:
            yield (*head, bytes.fromhex("".join(data)))

    for line in lines:
        if found := HEADER.match(line):
            yield from done()
            owners = {part.split(" ")[0]: owner(part) for part in found[2].split(", ") if part.startswith(("proc ", "eproc "))}
            head, data = (float(found[1]), owners.get("proc"), owners.get("eproc")), []
        elif found := HEX.match(line):
            data.append(found[1].replace(" ", ""))
    yield from done()


def parse_ip(raw):
    """(source, destination, protocol, source port, destination port, flags, sequence, payload) or None.

    The bytes may still carry the link's own header: the IP header is where its length says it is."""
    for start in (0, 4, 14):
        packet = raw[start:]
        if len(packet) < 28:
            continue
        version = packet[0] >> 4
        if version == 4 and packet[0] & 15 >= 5 and (packet[0] & 15) * 4 < int.from_bytes(packet[2:4], "big") <= len(packet):
            source, target = packet[12:16], packet[16:20]
            proto, segment = packet[9], packet[(packet[0] & 15) * 4 : int.from_bytes(packet[2:4], "big")]
        elif version == 6 and 40 <= len(packet) and 0 < int.from_bytes(packet[4:6], "big") <= len(packet) - 40:
            source, target = packet[8:24], packet[24:40]
            proto, segment = packet[6], packet[40 : 40 + int.from_bytes(packet[4:6], "big")]
        else:
            continue
        if proto not in (6, 17) or len(segment) < 8:
            return None
        ports = int.from_bytes(segment[:2], "big"), int.from_bytes(segment[2:4], "big")
        if proto == 17:
            flags, sequence, payload = 0, 0, segment[8:]
        else:
            flags, sequence = segment[13], int.from_bytes(segment[4:8], "big")
            payload = segment[(segment[12] >> 4) * 4 :]
        return (ipaddress.ip_address(source), ipaddress.ip_address(target), proto, *ports, flags, sequence, payload)
    return None


def skip_name(data, at):
    """Read a DNS name at `at`: (name, where the record goes on)."""
    labels, end = [], None
    for _ in range(64):
        length = data[at]
        if length >= 0xC0:
            end = end or at + 2
            at = int.from_bytes(data[at : at + 2], "big") & 0x3FFF
            continue
        at += 1
        if not length:
            break
        labels.append(data[at : at + length].decode("ascii", "replace"))
        at += length
    return ".".join(labels).lower(), end or at


def dns(data):
    """(the name asked, the addresses answered) of one DNS message."""
    try:
        questions, answers = int.from_bytes(data[4:6], "big"), int.from_bytes(data[6:8], "big")
        if questions != 1:
            return None
        name, at = skip_name(data, 12)
        at += 4
        addresses = []
        for _ in range(answers):
            _, at = skip_name(data, at)
            kind, size = int.from_bytes(data[at : at + 2], "big"), int.from_bytes(data[at + 8 : at + 10], "big")
            if (kind, size) in ((1, 4), (28, 16)):
                addresses.append(ipaddress.ip_address(data[at + 10 : at + 10 + size]))
            at += 10 + size
        return name, addresses
    except (IndexError, ValueError):
        return None


def http_host(data):
    if not data.startswith((b"GET ", b"POST ", b"PUT ", b"HEAD ", b"OPTIONS ", b"CONNECT ")):
        return None
    found = re.search(rb"\r\nHost: *([A-Za-z0-9.-]+)", data, re.I)
    return found[1].decode().lower() if found else None


class Flow:
    def __init__(self, when, port, address, owners):
        self.when, self.port, self.address, self.owners = when, port, address, set(owners)
        self.segments = {}

    def name(self):
        data = b"".join(part for _, part in sorted(self.segments.items()))
        return mac_run.server_name(data) or http_host(data)


def flows(seen):
    """Outgoing connections (TCP by its SYN, UDP by its first packet) and the names DNS answered."""
    found, names, asked = {}, {}, []
    for when, proc, eproc, raw in seen:
        parsed = parse_ip(raw)
        if not parsed:
            continue
        source, target, proto, sport, dport, flags, sequence, payload = parsed
        owners = [one for one in (proc, eproc) if one]
        if proto == 17 and 53 in (sport, dport):
            if message := dns(payload):
                if sport == 53:
                    for address in message[1]:
                        names.setdefault(address, set()).add(message[0])
                else:
                    asked.append((when, message[0], owners))
            continue
        key, reverse = (proto, sport, target, dport), (proto, dport, source, sport)
        if key in found:
            found[key].owners.update(owners)
            if payload and len(found[key].segments) < 12:
                found[key].segments.setdefault(sequence, payload)
        elif reverse in found:
            found[reverse].owners.update(owners)  # the answer: the same connection
        elif (proto == 6 and flags & 0x12 == 0x02) or (proto == 17 and dport != 53):
            found[key] = Flow(when, dport, target, owners)
    return list(found.values()), names, asked


# --- whose it is, and whether it is allowed -----------------------------------------------------------

def approved_list(text):
    """Lines of `host:port` or `*.host:port`, anything after # being why."""
    entries = []
    for line in text.splitlines():
        entry = line.split("#")[0].strip().lower()
        if not entry:
            continue
        host, _, port = entry.rpartition(":")
        if not host or not port.isdigit():
            raise Failed(f"{APPROVED.name}: needs host:port: {line!r}")
        entries.append((host, int(port)))
    return entries


def allowed(name, port, entries):
    return any(port == p and fnmatch.fnmatchcase(name, host) for host, p in entries)


def is_apps(owners, app_pids):
    """The app, what it started, and WebKit's processes, which only it uses here."""
    return any(pid in app_pids or name.startswith("com.apple.WebKi") for name, pid in owners)


def summarise(connections, names, app_pids, phases, entries):
    """Hosts by phase for the app; the rest of the machine apart. Returns (report, outside the list)."""
    report = {"app": {}, "rest of the machine": {}, "local": set()}
    outside = {}
    for flow in connections:
        sni = flow.name()
        local = flow.address.is_loopback or flow.address.is_link_local or flow.address.is_multicast
        by_dns = sorted(names.get(flow.address, ()))
        name = sni or (by_dns[0] if by_dns else str(flow.address))
        ours = is_apps(flow.owners, app_pids)
        if local and (not sni or sni == "localhost"):
            if ours:
                report["local"].add(f"{flow.address}:{flow.port}")
            continue
        who = sorted({process for process, _ in flow.owners}) or ["unknown"]
        label = f"{name}:{flow.port}"
        phase = next((title for title, start in reversed(phases) if flow.when >= start), "before the app")
        table = report["app"] if ours else report["rest of the machine"]
        entry = table.setdefault(label, {"processes": set(), "first seen": phase, "also named": set()})
        entry["processes"].update(who)
        entry["also named"].update(one for one in by_dns if one != name)
        if ours and not allowed(name, flow.port, entries):
            outside[label] = entry
    return report, outside


def plain(value):
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    return value


# --- the relay, the certificate and the door to it ------------------------------------------------------

def certificate(folder):
    """A certificate authority for this run only, and a certificate for our two hosts."""
    ca_key, ca, key, request, cert = (folder / n for n in ("ca.key", "ca.pem", "key.pem", "csr.pem", "cert.pem"))
    ext = folder / "ext.cnf"
    ext.write_text(
        "basicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\nkeyUsage=digitalSignature,keyEncipherment\n"
        "subjectAltName=" + ",".join(f"DNS:{host}" for host in HOSTS) + "\n"
    )
    sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout", ca_key, "-out", ca,
       "-subj", "/CN=Throwaway CA of one run", "-addext", "basicConstraints=critical,CA:TRUE",
       "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", request, "-subj", f"/CN={HOSTS[0]}")
    sh("openssl", "x509", "-req", "-in", request, "-CA", ca, "-CAkey", ca_key, "-CAcreateserial", "-days", "2",
       "-extfile", ext, "-out", cert)
    sh("sudo", "security", "add-trusted-cert", "-d", "-r", "trustRoot", "-k", "/Library/Keychains/System.keychain", ca)
    return cert, key


def door(cert, key):
    """TLS on this machine's port 443, passed on to the relay."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    context.set_alpn_protocols(["http/1.1"])

    def pump(source, sink):
        try:
            while data := source.recv(65536):
                sink.sendall(data)
        except OSError:
            pass
        for one in (source, sink):
            try:
                one.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def serve(client):
        try:
            secure = context.wrap_socket(client, server_side=True)
            relay = socket.create_connection(("127.0.0.1", RELAY_PORT), timeout=10)
            relay.settimeout(None)
        except OSError:
            client.close()
            return
        # One thread each way; a TLS socket is read by one and written by the other.
        threading.Thread(target=pump, args=(secure, relay), daemon=True).start()
        pump(relay, secure)

    def listen(family, address):
        server = socket.socket(family, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((address, 443))
        server.listen(64)
        while True:
            client, _ = server.accept()
            threading.Thread(target=serve, args=(client,), daemon=True).start()

    threading.Thread(target=listen, args=(socket.AF_INET6, "::1"), daemon=True).start()
    listen(socket.AF_INET, "127.0.0.1")


def public_key(secret):
    """The x coordinate of secret times secp256k1's base point, as hex."""
    p = 2**256 - 2**32 - 977
    base = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
            0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)

    def add(a, b):
        if a is None:
            return b
        if a[0] == b[0] and (a[1] + b[1]) % p == 0:
            return None
        slope = 3 * a[0] * a[0] * pow(2 * a[1], p - 2, p) if a == b else (b[1] - a[1]) * pow(b[0] - a[0], p - 2, p)
        x = (slope * slope - a[0] - b[0]) % p
        return x, (slope * (a[0] - x) - a[1]) % p

    total, point, scalar = None, base, int.from_bytes(secret, "big")
    while scalar:
        if scalar & 1:
            total = add(total, point)
        point, scalar = add(point, point), scalar >> 1
    return f"{total[0]:064x}"


def png(width=240, height=120):
    """A picture of our own to upload: diagonal stripes."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(
        b"\0" + b"".join(b"\x2e\x7d\x32" if (x + y) // 20 % 2 else b"\xc8\xe6\xc9" for x in range(width))
        for y in range(height)
    )
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


# --- the run ----------------------------------------------------------------------------------------------

class Record(mac_run.Run):
    def __init__(self, args):
        self.app = APP
        self.source = Path(args.app).resolve()
        self.relay, self.cli, self.s3 = (Path(one).resolve() for one in (args.relay, args.cli, args.s3))
        self.out = Path(args.out).resolve()
        self.work = self.out.parent / "net-work"
        self.out.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)
        self.home = Path.home()
        self.keychain = self.work / "t548.keychain-db"
        self.password = secrets.token_hex(16)
        self.raw = secrets.token_bytes(32)
        self.key = mac_run.nsec(self.raw)
        self.questions, self.results, self.person, self.phases = {}, {}, [], []
        self.app_pids, self.process, self.children = set(), None, []

    def spawn(self, *command, log, **more):
        with (self.work / log).open("w") as out:
            child = subprocess.Popen([str(part) for part in command], stdout=out, stderr=out, **more)
        self.children.append(child)
        return child

    def listening(self, port):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                return True
        except OSError:
            return False

    def server(self):
        cert, key = certificate(self.work)
        self.spawn(self.s3, "-H", "127.0.0.1", "-p", S3_PORT, log="s3.log")
        if not self.wait(60, lambda: self.listening(S3_PORT)):
            raise Failed("the file store did not start:\n" + (self.work / "s3.log").read_text(errors="replace")[-2000:])
        bucket = urllib.request.Request(f"http://127.0.0.1:{S3_PORT}/buzz-media", method="PUT")
        urllib.request.urlopen(bucket, timeout=20).close()
        env = dict(
            os.environ, DATABASE_URL="postgres://buzz:buzz@127.0.0.1:5432/buzz", REDIS_URL="redis://127.0.0.1:6379",
            RELAY_URL=f"wss://{HOSTS[0]}", BUZZ_BIND_ADDR=f"127.0.0.1:{RELAY_PORT}",
            BUZZ_RELAY_PRIVATE_KEY=secrets.token_hex(32), BUZZ_AUTO_MIGRATE="true",
            BUZZ_GIT_CONFORMANCE_PROBE="false", BUZZ_PUSH_ENABLED="false", RUST_LOG="warn",
            # Without keys the server would ask a cloud for them.
            BUZZ_S3_ACCESS_KEY="unused", BUZZ_S3_SECRET_KEY="unused-unused", BUZZ_S3_BUCKET="buzz-media",
            BUZZ_S3_ENDPOINT=f"http://127.0.0.1:{S3_PORT}", BUZZ_MEDIA_BASE_URL=f"https://{HOSTS[0]}/media",
        )
        relay = self.spawn(self.relay, log="relay.log", env=env, cwd=self.work)
        self.spawn("sudo", sys.executable, "-I", Path(__file__).resolve(), "door", cert, key, log="door.log")

        if not self.wait(120, lambda: self.listening(RELAY_PORT)) or relay.poll() is not None:
            raise Failed("the relay did not start:\n" + (self.work / "relay.log").read_text(errors="replace")[-3000:])

    def buzz(self, *args):
        """Upstream's command line, as another member of the community."""
        env = dict(os.environ, BUZZ_RELAY_URL=f"https://{HOSTS[0]}", BUZZ_PRIVATE_KEY=self.seeder)
        said = sh(self.cli, *args, env=env, check=False)
        if said.returncode:
            raise Failed(f"buzz {' '.join(args[:2])}: {said.stderr.strip()[-800:]}")
        return said.stdout

    def seed(self):
        """Two channels: what the app has to show, and what a message could try to make it fetch."""
        self.seeder = secrets.token_hex(32)
        self.wait(30, lambda: sh(self.cli, "channels", "list", check=False, env=dict(
            os.environ, BUZZ_RELAY_URL=f"https://{HOSTS[0]}", BUZZ_PRIVATE_KEY=self.seeder)).returncode == 0)
        self.buzz("users", "set-profile", "--name", "Seeder", "--avatar", AVATAR)
        picture = self.work / "ours.png"
        picture.write_bytes(png())
        self.channel("t548-ours", [
            ("A pull request: https://github.com/block/buzz-app/pull/1",),
            ("Our own picture", "--file", picture),
        ])
        self.channel("t548-links", [
            ("A page: https://www.wikipedia.org/",),
            ("A picture: ![logo](https://www.python.org/static/img/python-logo.png)",),
            (f"![](http://127.0.0.1:{PROBE_PORT}/a.mp4) ![](http://127.0.0.1:{PROBE_PORT}/a.png)",),
            # The policy that lets http reach this computer lets https too.
            (f"Videos: ![](https://127.0.0.1:{PROBE_PORT}/b.mp4)",),
        ])

    def channel(self, name, messages):
        self.buzz("channels", "create", "--name", name, "--type", "stream", "--visibility", "open")
        listed = json.loads(self.buzz("channels", "list"))
        items = listed if isinstance(listed, list) else listed.get("channels", [])
        channel = next(one["channel_id"] for one in items if one.get("name") == name)
        self.buzz("channels", "add-member", "--channel", channel, "--pubkey", public_key(self.raw))
        for text, *more in messages:
            self.buzz("messages", "send", "--channel", channel, "--content", text, *more)

    def probe(self):
        """A local port that only counts who connects."""
        self.probed = []
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", PROBE_PORT))
        server.listen(16)

        def serve():
            while True:
                client, _ = server.accept()
                client.settimeout(3)
                try:
                    first = client.recv(16)
                except OSError:
                    first = b""
                self.probed.append("TLS" if first[:1] == b"\x16" else "HTTP" if first[:3] == b"GET" else "a connection")
                client.close()

        threading.Thread(target=serve, daemon=True).start()

    def watch_processes(self):
        """Remember every process the app started, and WebKit's, which appear beside it."""
        while self.watching:
            listed = subprocess.run(["ps", "-axo", "pid=,ppid=,comm="], capture_output=True, text=True).stdout
            rows = [line.split(None, 2) for line in listed.splitlines()]
            for _ in range(3):
                for row in rows:
                    if len(row) == 3 and (int(row[1]) in self.app_pids or row[2].startswith(str(APP))):
                        self.app_pids.add(int(row[0]))
            time.sleep(0.3)

    def record(self):
        self.capture = self.work / "raw.pcapng"
        self.dump = self.spawn("sudo", "tcpdump", "-U", "-i", "pktap,all", "-s", "0", "-w", self.capture, log="tcpdump.log")
        time.sleep(3)
        if self.dump.poll() is not None:
            raise Failed("tcpdump did not start: " + (self.work / "tcpdump.log").read_text())
        # A connection of our own, to prove that the record names processes.
        sh("curl", "-sS", "-o", "/dev/null", "--max-time", "20", "https://example.com", check=False)

    def phase(self, title):
        self.phases.append((title, time.time()))
        print(f"--- {title}", flush=True)

    def look(self, label):
        """A picture and the accessibility tree, to see what the step really showed."""
        self.shot(label)
        tree = self.ui("tree", "Buzz") or []
        words = [" | ".join(filter(None, (e["role"], e["name"], e["title"], e["description"], e["value"]))) for e in tree]
        said = "\n".join(words).replace(self.key, "<the key>")
        (self.out / f"{label}.txt").write_text(said + "\n")
        return said

    def click(self, *labels, wait=6):
        """Press the first of these that is there."""
        for label in labels:
            done = self.ui("press", "Buzz", label)
            if done and done["found"]:
                self.until(wait, lambda: False, "ui")
                return True
        return False

    def sign_in(self):
        stopped = None
        if not self.click("I’ve used Buzz before", "I've used Buzz before"):
            stopped = "the first screen"
        elif not self.click("Use my private key"):
            stopped = "Use my private key"
        else:
            typed = self.ui("type", "Buzz", self.key)
            if not (typed and typed["found"]):
                stopped = "the key field"
            self.until(8, lambda: False, "ui")
            self.click("Continue with this key")
            for _ in range(8):
                if not self.click("Continue", "Skip", "Skip for now", "Join community", "Join", "Get started", "Done"):
                    break
        self.look("signed-in")
        if stopped:
            self.person.append(f"Sign-in could not be driven: stopped at {stopped}.")

    def close_tours(self):
        """A card that introduces something new covers the view, and the app hides a web view under it."""
        for _ in range(10):
            if not self.click("Next", "Got it", "Stay messy", wait=3):
                return

    def open_channel(self, name, message):
        """Open a channel and make sure its messages are on screen: nothing is fetched for what is not."""
        if not self.click(name, "#" + name, wait=30):
            self.person.append(f"The channel {name} could not be opened by its name.")
        self.close_tours()
        self.until(45, lambda: False, name)
        said = self.look("channel-" + name)
        if message not in said:
            self.person.append(f"The messages of {name} were not on screen.")
        return said

    def settings(self):
        opened = self.ui("menu", "Buzz", "NomadHub", "Settings…")
        self.until(6, lambda: False, "ui")
        if not opened:
            self.person.append("Settings could not be opened from the menu.")
            return
        pages, missed = ["Profile", "Local settings", "Custom emoji", "Pair mobile", "Leave or remove", "Identity",
                         "Security", "Appearance", "Notifications", "Agent setup", "Decisions API", "Speech to text",
                         "Software updates", "Manage plugins"], []
        for page in pages:
            if self.click(page, wait=8):
                self.look("settings-" + page.lower().replace(" ", "-"))
            else:
                missed.append(page)
        # Last: the page of shortcuts is so long that the screen cannot be read while it is shown. The
        # plugins page before it leaves Settings, so they are opened again.
        self.ui("menu", "Buzz", "NomadHub", "Settings…")
        self.until(6, lambda: False, "ui")
        if self.click("Shortcuts", wait=8):
            self.shot("settings-shortcuts")
        else:
            missed.append("Shortcuts")
        if missed:
            self.person.append(f"Settings pages not found on screen: {', '.join(missed)}.")
        self.ui("escape")
        self.until(6, lambda: False, "ui")

    def dashboard(self):
        self.close_tours()
        if not self.click("Дашборд", "Дашборд NomadHouse", wait=40):
            self.person.append("The dashboard entry was not found.")
        self.look("dashboard")

    def quit_app(self):
        if not self.ui("menu", "Buzz", "NomadHub", "Quit NomadHub"):
            self.person.append("Quit could not be pressed in the menu; the app was ended by a signal.")
        self.wait(20, lambda: self.process.poll() is not None)
        self.quit()

    def read_capture(self):
        text = self.work / "packets.txt"
        with text.open("w") as out:
            subprocess.run(["sudo", "tcpdump", "-r", str(self.capture), "-k", "NP", "-n", "-x", "-tt"],
                           stdout=out, stderr=subprocess.DEVNULL, check=True, timeout=900)
        with text.open(errors="replace") as lines:
            found = flows(packets(lines))
        text.unlink()
        return found

    def verdict(self):
        connections, names, _ = self.read_capture()
        control = [f for f in connections if f.name() == "example.com" and any(n == "curl" for n, _ in f.owners)]
        if not control:
            owners = sorted({name for f in connections for name, _ in f.owners})[:30]
            raise Failed(f"the record does not show our own connection with its process; seen: {owners}")
        report, outside = summarise(connections, names, self.app_pids, self.phases,
                                    approved_list(APPROVED.read_text()))
        if not any(label.startswith("dwwgwmfqqjotj.") for label in report["app"]):
            self.person.append("The ready avatar was not fetched.")
        report["local port named in a message"] = self.probed
        report["not driven"] = self.person
        report = plain(report)
        (self.out / "hosts.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        lines = [f"{label}  [{', '.join(entry['processes'])}; first seen: {entry['first seen']}]"
                 + ("  OUTSIDE THE LIST" if label in outside else "")
                 for label, entry in sorted(report["app"].items())]
        rest = sorted(report["rest of the machine"])
        print("hosts of the app:", *lines, "", "of the rest of the machine:", *rest, "", "local ports of the app:",
              *report["local"], "", "not driven:", *self.person or ["nothing"], sep="\n  ")
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a") as out:
                out.write("```\n" + "\n".join(lines) + "\n```\n")
        if not report["app"]:
            raise Failed("no connection of the app was recorded, so the record proves nothing")
        print(f"connections to the local port a message named: {len(self.probed)} {sorted(set(self.probed))}")
        if self.probed:
            raise Failed("a message made the app connect to a local port")
        if outside:
            raise Failed("hosts outside mac/hosts.txt: " + ", ".join(sorted(outside)))
        if self.person:
            raise Failed("not every step was driven, so the list is not complete: " + " ".join(self.person))

    def all(self):
        sh("ditto", self.source, APP, timeout=300)
        sh("codesign", "--force", "--deep", "--sign", "-", APP)
        self.hosts()
        self.new_keychain()
        self.server()
        self.seed()
        self.probe()
        if not self.ui("windows"):
            raise Failed("the list of windows is empty, so nothing can be driven")
        self.watching = True
        threading.Thread(target=self.watch_processes, daemon=True).start()
        try:
            self.record()
            self.phase("start")
            started = time.time()
            self.start(APP, "nomadhub")
            self.app_pids.add(self.process.pid)
            self.until(45, lambda: False, "start")
            self.look("first-screen")
            self.phase("sign-in")
            self.sign_in()
            self.phase("five minutes after start, untouched")
            self.until(max(30, FIVE_MINUTES - (time.time() - started)), lambda: False, "idle")
            self.look("after-five-minutes")
            self.phase("a channel with our picture, a ready avatar and a GitHub link")
            if "Image unavailable" in self.open_channel("t548-ours", "Our own picture"):
                self.person.append("A picture of our own or a ready avatar did not show.")
            self.phase("a channel with an outside link and picture")
            said = self.open_channel("t548-links", "A page:")
            for address in ("https://www.python.org/static/img/python-logo.png", f"https://127.0.0.1:{PROBE_PORT}/b.mp4"):
                if address not in said:
                    self.person.append(f"The address {address} was not shown in place of what it names.")
            self.phase("settings")
            self.settings()
            self.phase("the dashboard")
            self.dashboard()
            self.phase("quitting")
            self.quit_app()
            self.until(20, lambda: False, "quit")
        finally:
            self.watching = False
            if self.process and self.process.poll() is None:
                self.process.kill()
        self.end(self.dump, "INT")
        self.verdict()

    def end(self, child, signal="TERM"):
        """Stop a process of ours by its number; one started with sudo needs sudo to be stopped."""
        if child.poll() is None:
            sh("sudo", "kill", f"-{signal}", child.pid, check=False)
            try:
                child.wait(30)
            except subprocess.TimeoutExpired:
                child.kill()

    def close(self):
        for child in self.children:
            self.end(child)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    for name in ("app", "relay", "cli", "s3", "out"):
        run.add_argument(f"--{name}", required=True)
    serve = commands.add_parser("door")
    serve.add_argument("cert")
    serve.add_argument("key")
    args = parser.parse_args()
    if args.command == "door":
        door(args.cert, args.key)
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        print("mac_net.py runs only on a throwaway GitHub machine", file=sys.stderr)
        return 2
    record = Record(args)
    try:
        record.all()
    except (Failed, subprocess.SubprocessError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    finally:
        record.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
