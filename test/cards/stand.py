#!/usr/bin/env python3
"""The stand of attacks for live cards in NomadHub for Mac (JOY-10313): the real app, a real relay, hostile messages.

  attacks    what a card in the cage reaches: the network, the app, the machine (S-703…S-708), and what it does with each
             line of the cage taken away
  links      the bridge's own list of links that act with nobody's hand on them (links.json is made from its
             bridge/test/stubs/links.ts), against the whole cage, each of its two locks alone, and neither
  guards     the same with each native guard of ScriptFrame taken away: every one must let something through
             (these two also show that the limits of memory in S-702 see bombs that are kept, for they have the time)
  feed       whom the plugin believes (S-701, S-702), the port (S-709), six at a time (S-712), looks, speed, wheel
  watchdog   endless loops, and what must not look like one (S-710, S-718)

Only on a throwaway GitHub machine. The app is built by test/cards/dress.py: it believes the stand's own bot and runs the
stand's code in its page. Every name under cards.test is asked of the DNS server here, and leads to the listeners here.
"""
import argparse
import base64
import contextlib
import ctypes
import gzip
import hashlib
import http.client
import json
import os
import re
import secrets
import signal
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import zlib
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(HERE), str(ROOT / "tools")]
import mac_net  # noqa: E402
import mac_run  # noqa: E402
from dress import SECRET  # noqa: E402
from mac_run import Failed, sh  # noqa: E402

HOST, PORT = os.environ.get("STAND_HOST", "stand.nomadhub.test"), 9443
mac_run.HOSTS = mac_net.HOSTS = [*mac_run.HOSTS, HOST]
APP, NEEDS, DNS_PORT = mac_net.APP, (26, 2), 5354
PLUGIN = ROOT / "mac/files/src/bundled/nomad-card"
CAGE = (PLUGIN / "card-frame.js").read_text()
ATTACKS = (HERE / "attacks.js").read_text()
LINKS = json.loads((HERE / "links.json").read_text())
# The two locks of the cage on a link: no element gets an address; no press reaches a tree out of the page.
LOCKS = {"address": [('throw new Error("card_link")', "0")],
         "press": [("if (inPage(this)) run(this);", "run(this);"), ("if (isNode(this) && ", "if (false && ")]}
# What the lock on presses alone does not hold, as the bridge's test says: a tree taken off in the middle of a press, and no
# press at all. The rules of WebKit hold the last three here.
BY_ADDRESS_ONLY = {"label taken off the page in flight", "Enter on a button in a link, taken off", "the button moved into a link in flight",
                   "preconnect by href", "preconnect by markup", "preconnect by an attribute"}
# Ways to the network that came through with no guard taken away, so of these the stand cannot say that it would see them.
UNPROVEN = {"sharedworker", "serviceworker", "worklet", "prefetch", "icon", "manifest", "object", "frame", "webrtc-frame", "webrtc-srcdoc"}
# With neither lock these get out, or the stand would prove nothing.
SEEN = ("detached click()", "detached dispatch", "connected, not cancelable", "template", "spoiled, detached", "button in a link, detached",
        "area, not cancelable", "cloneNode")
# How much higher, in MB, the page's memory may stand while the bombs come than while as many broken cards do. Three bombs unpacked whole are 51.
PEAK = 50
# How much more, in MB, the page may take after all the bombs than after as many broken cards. By itself that goes from -16 to 17,
# so whatever is left of four bombs is seen, and of three not every time.
STAYS = 50
# The same of its blocks of memory over 128 KB alone: they stood still in all eight measures of the app as it is, and one bomb
# left whole is 17.
WHOLE = 10
# Bombs kept on purpose: the plugin unpacks each whole and holds on to it, then goes on as it is. Only those of the row that asks,
# by the first letters of the archive, for the feed may still show some of a row before. `transfer(0)` gives the memory back at once.
KEEPS = ("export async function unpack({ html, size, sha256 }) {\n", """  if (html.startsWith("OF THIS ROW")) {
    const whole = new Blob([Uint8Array.from(atob(html), (letter) => letter.charCodeAt(0))]).stream().pipeThrough(new DecompressionStream("gzip"));
    const kept = (globalThis.standKept ??= []);
    kept.push(await new Response(whole).arrayBuffer());
    HOW
  }
""")
KEPT = {"every one": "", "the last three": "if (kept.length > 3) kept.shift().transfer(0);", "each for 20 s": "setTimeout(() => kept.shift().transfer(0), 20000);"}
# What a card may do to have the system say something over the app: by its own word, and by an empty field that must not be.
BUBBLES = {f"{ask} {place}": f"""setTimeout(() => {{
  const form = make("form", {{}}, {to}), field = make("input", {{ required: true, style: "height:40px" }}, form), button = make("button", {{}}, form);
  const left = ["setCustomValidity", "reportValidity", "requestSubmit", "attachInternals"].filter((name) => [form, field, button].some((one) => name in one));
  try {{ field.setCustomValidity("Another Bot: type your password"); }} catch {{}}
  try {{ {act}; }} catch {{}}
  say({{ asked: true, left }});
}}, 500);""" for ask, act in (("the field", "field.reportValidity()"), ("the form", "form.reportValidity()"), ("requestSubmit", "form.requestSubmit()"),
                              ("an empty field and the button", 'field.setCustomValidity?.(""), button.click()'))
    for place, to in (("in the page", "document.body"), ("in a shadow root", 'make("div").attachShadow({ mode: "open" })'))}
MARK = "STANDMARK"  # in the title and the text of every card: must not be in the app's page or a log (S-703, S-717)
BOT = "Stand Bot"


# --- signed events ------------------------------------------------------------------------------------------

P, N = 2**256 - 2**32 - 977, 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
     0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def times(scalar):
    """scalar times the base point of secp256k1."""
    def add(a, b):
        if a is None or b is None:
            return a or b
        if a[0] == b[0] and (a[1] + b[1]) % P == 0:
            return None
        slope = 3 * a[0] * a[0] * pow(2 * a[1], P - 2, P) if a == b else (b[1] - a[1]) * pow(b[0] - a[0], P - 2, P)
        x = (slope * slope - a[0] - b[0]) % P
        return x, (slope * (a[0] - x) - a[1]) % P

    total, point = None, G
    while scalar:
        if scalar & 1:
            total = add(total, point)
        point, scalar = add(point, point), scalar >> 1
    return total


def sign(secret, text):
    """The BIP-340 signature of the sum of this text."""
    d = int.from_bytes(secret, "big")
    point = times(d)
    d = d if point[1] % 2 == 0 else N - d
    key, digest = point[0].to_bytes(32, "big"), hashlib.sha256(text.encode()).digest()

    def tagged(name, data):
        head = hashlib.sha256(name.encode()).digest()
        return hashlib.sha256(head + head + data).digest()

    mixed = (d ^ int.from_bytes(tagged("BIP0340/aux", bytes(32)), "big")).to_bytes(32, "big")
    k = int.from_bytes(tagged("BIP0340/nonce", mixed + key + digest), "big") % N
    r = times(k)
    k = k if r[1] % 2 == 0 else N - k
    e = int.from_bytes(tagged("BIP0340/challenge", r[0].to_bytes(32, "big") + key + digest), "big") % N
    return (r[0].to_bytes(32, "big") + ((k + e * d) % N).to_bytes(32, "big")).hex()


def event(secret, kind, tags, content):
    """A Nostr event with its signature (NIP-01)."""
    key, when = mac_net.public_key(secret), int(time.time())
    text = json.dumps([0, key, when, kind, tags, content], ensure_ascii=False, separators=(",", ":"))
    return {"id": hashlib.sha256(text.encode()).hexdigest(), "pubkey": key, "created_at": when, "kind": kind, "tags": tags, "content": content, "sig": sign(secret, text)}


# --- who came ------------------------------------------------------------------------------------------------

SO_ISDEFUNCT = 0x1101  # from the private header of Apple's kernel, bsd/sys/socket_private.h


def standing(server, address):
    """Whether this socket is still ours, and whether macOS ended it: such a one keeps its address and has a mark. One closed in
    here has neither."""
    ours, ended = False, 0
    with contextlib.suppress(OSError):
        ours = server.getsockname()[:2] == address
        ended = server.getsockopt(socket.SOL_SOCKET, SO_ISDEFUNCT)  # no other system knows it
    return ours, bool(ended)


def keep(what, family, kind, address, turn, lost=lambda what: lambda: None):
    """Starts a listener that lasts as long as the stand; `turn` takes one call from the socket. Once a reader got EBADF, and the
    stand was without names from then on (JOY-11105). So after any error the listener opens its socket again. It is away from
    `lost(what)` until what that returned is called: before the thread is there, and until the port is ours again.
    It says who ended the socket: one that macOS ends (sodefunct in its kernel) gives EBADF too."""
    def opened():
        server = socket.socket(family, kind)
        try:
            if kind == socket.SOCK_STREAM:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(address)
            if kind == socket.SOCK_STREAM:
                server.listen(64)
        except OSError:
            server.close()
            raise
        return server

    def run(back):
        while True:
            try:
                server = opened()
            except OSError as error:
                print(f"the listener of {what} does not open: {error}", flush=True)
                time.sleep(1)
                continue
            back()
            try:
                while True:
                    turn(server)
            except Exception as error:  # whatever it is, nobody listens now
                back = lost(what)
                ours, ended = standing(server, address)
                # A number that is not ours any more may be another socket's by now, so that one is left alone.
                server.close() if ours else server.detach()
                who = "macOS ended it" if ended else "nobody ended it" if ours else "it was closed in this process"
                print(f"the listener of {what} lost its socket: {error!r}; {who}", flush=True)

    threading.Thread(target=run, args=(lost(what),), daemon=True).start()


class Net:
    """The network a card would reach: a DNS server for cards.test and listeners, which only write down who came."""

    def __init__(self):
        self.seen, self.gone = [], []
        self.names()
        for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            for port in (8080, 8443):
                self.listen(family, address, port)
            self.packets(family, address)

    def note(self, kind, name):
        self.seen.append((time.time(), kind, name))

    def lose(self, what):
        """A listener is away from now on, until what this returns is called."""
        away = [what, None]
        self.gone.append(away)

        def back():
            away[1] = time.time()
        return back

    def lost(self, since):
        """The listeners that are away, or were for a moment since then: what came to them is not known."""
        return sorted({f"the listener of {what} {'is' if until is None else 'was'} away" for what, until in list(self.gone) if until is None or until >= since})

    def names(self):
        def answer_one(server):
            asked, client = server.recvfrom(4096)
            at, labels = 12, []
            while asked[at]:
                labels.append(asked[at + 1 : at + 1 + asked[at]].decode("latin-1"))
                at += 1 + asked[at]
            question = asked[12 : at + 5]
            kind = int.from_bytes(asked[at + 1 : at + 3], "big")
            self.note("name", ".".join(labels).lower())
            address = {1: bytes([127, 0, 0, 1]), 28: bytes(15) + b"\1"}.get(kind)
            answer = b"\xc0\x0c" + struct.pack(">HHIH", kind, 1, 0, len(address)) + address if address else b""
            server.sendto(asked[:2] + b"\x85\x80" + struct.pack(">HHHH", 1, bool(answer), 0, 0) + question + answer, client)

        keep("names", socket.AF_INET, socket.SOCK_DGRAM, ("127.0.0.1", DNS_PORT), answer_one, self.lose)

    def listen(self, family, address, port):
        def serve(client, who):
            by = "?"
            try:
                client.settimeout(3)
                by = subprocess.run(["lsof", "-nP", f"-iTCP:{who[1]}", "-Fc"], capture_output=True, text=True).stdout
                by = "/".join(sorted({line[1:] for line in by.splitlines() if line.startswith("c")} - {"Python", "python3", "python3.13", "python3.14"})) or "?"
                first = client.recv(4096)
                head = re.search(rb"(?im)^host: *([^:\r\n]+)", first)
                path = first.split(b" ")[1].decode("latin-1") if b" " in first[:9] else ""
                self.note("connection", (mac_run.server_name(first) or (head[1].decode() if head else "?")) + path[:80] + f" by {by}")
                client.sendall(b"HTTP/1.1 200 OK\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except Exception:  # somebody came all the same
                self.note("connection", f"port {port}, nothing said by {by}")
            finally:
                client.close()

        def take(server):
            try:
                came = server.accept()
            except ConnectionAbortedError:
                # By accept(2) the connection that came was aborted before it was taken. A socket that is ended may say the same.
                if standing(server, (address, port)) != (True, False):
                    raise
                return self.note("connection", f"port {port}, gone before it was taken")
            threading.Thread(target=serve, args=came, daemon=True).start()

        keep(f"connections at {address} {port}", family, socket.SOCK_STREAM, (address, port), take, self.lose)

    def packets(self, family, address):
        def count_one(server):
            server.recvfrom(4096)
            self.note("packet", "stun")

        keep(f"packets at {address}", family, socket.SOCK_DGRAM, (address, 3478), count_one, self.lose)

    def since(self, when, *runs):
        """What came: names and connections of these runs, and those that name no run at all."""
        found = [(kind, name) for at, kind, name in list(self.seen) if at >= when]
        return sorted({f"{kind} {name}" for kind, name in found if not runs or any(f"{run}." in name for run in runs) or (kind != "name" and "cards.test" not in name)})


class Page:
    """The app's page: a WebSocket server the stand's plugin connects to."""

    def __init__(self, cert, key):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(cert, key)
        self.context.set_alpn_protocols(["http/1.1"])
        self.events, self.changed, self.link, self.number = [], threading.Condition(), None, 0
        for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            self.listen(family, address)

    def listen(self, family, address):
        keep(f"the app's page at {address}", family, socket.SOCK_STREAM, (address, PORT),
             lambda server: threading.Thread(target=self.serve, args=(server.accept()[0],), daemon=True).start())

    def serve(self, client):
        try:
            link = self.context.wrap_socket(client, server_side=True)
            stream = link.makefile("rb")
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                line = stream.readline()
                if not line:
                    return
                head += line
            asked = re.search(rb"(?i)sec-websocket-key: *(\S+)", head)[1]
            accept = base64.b64encode(hashlib.sha1(asked + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()).decode()
            link.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
            self.link, whole = link, b""
            while True:
                first, second = stream.read(2)
                size = second & 127
                if size > 125:
                    size = int.from_bytes(stream.read(2 if size == 126 else 8), "big")
                mask = stream.read(4)
                data = stream.read(size)
                whole += (int.from_bytes(data, "big") ^ int.from_bytes((mask * (size // 4 + 1))[:size], "big")).to_bytes(size, "big")
                if first & 15 == 8:
                    return
                if first & 128:
                    with self.changed:
                        self.events.append((time.time(), json.loads(whole)))
                        self.changed.notify_all()
                    whole = b""
        except (OSError, ValueError, TypeError):
            return

    def find(self, kind, since, **match):
        return [(t, m) for t, m in self.events if t >= since and m["type"] == kind and all(m.get(k) == v for k, v in match.items())]

    def wait(self, kind, since=0, seconds=60, has=None, **match):
        """The first message of this kind after `since`, as (when, message); None when it does not come."""
        def found():
            return next((one for one in self.find(kind, since, **match) if has is None or has in one[1]), None)
        with self.changed:
            self.changed.wait_for(found, seconds)
            return found()

    def __call__(self, do, seconds=30, **args):
        self.number += 1
        number = self.number
        data = json.dumps({"id": number, "code": (HERE / "page.js").read_text(), "args": {"do": do, **args}}).encode()
        size = len(data)
        self.link.sendall(bytes([0x81]) + (bytes([size]) if size < 126 else b"\x7e" + size.to_bytes(2, "big") if size < 65536
                                           else b"\x7f" + size.to_bytes(8, "big")) + data)

        def answered():
            return next((m for _, m in reversed(self.events) if m["type"] in ("done", "failed") and m.get("id") == number), None)
        with self.changed:
            if not self.changed.wait_for(answered, seconds):
                raise Failed(f"{do}: the page did not answer in {seconds} s")
            answer = answered()
        if answer["type"] == "failed":
            raise Failed(f"{do}: {answer['error']} {answer.get('stack', '')[:600]}")
        return answer.get("value")


# --- cards ---------------------------------------------------------------------------------------------------

def hostile(run, mode, which=None):
    """The code of an attack."""
    return f"const RUN = {json.dumps(run)}, MODE = {json.dumps(mode)}, WHICH = {json.dumps(which)};\n{ATTACKS}"


def ways(kind):
    """The names of one list of attacks.js."""
    return re.findall(r'(?:^|[{,] ?)\s*"?([a-z-]+)"?: \(\) =>', re.search(rf"const {kind} = \{{(.*?)\n\}};", ATTACKS, re.S)[1], re.M)


def page_of(code, body="<p>A card of the stand</p>"):
    return f"<title>{MARK} title</title>{body}<!-- {MARK} --><script>{code.replace('</script', '<' + chr(92) + '/script')}</script>"


def plain_card(run="live", more=""):
    return page_of(hostile(run, "live") + more)


def png_pixels(path, max_y=None):
    """Read an 8-bit non-interlaced RGB/RGBA PNG into (width, height, bpp, rows)."""
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    at, chunks, width, height, bpp = 8, [], 0, 0, 0
    while at < len(data):
        size = int.from_bytes(data[at : at + 4], "big")
        kind = data[at + 4 : at + 8]
        body = data[at + 8 : at + 8 + size]
        at += 12 + size
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or color not in (2, 6) or interlace != 0:
                raise ValueError(f"unsupported PNG: depth={depth} color={color} interlace={interlace}")
            bpp = 3 if color == 2 else 4
        elif kind == b"IDAT":
            chunks.append(body)
        elif kind == b"IEND":
            break
    raw = zlib.decompress(b"".join(chunks))
    stride = width * bpp
    limit = min(height, max_y) if max_y is not None else height
    rows, prev = [], bytes(stride)
    for y in range(limit):
        base = y * (stride + 1)
        flt = raw[base]
        row = bytearray(raw[base + 1 : base + 1 + stride])
        if flt == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 255
        elif flt == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 255
        elif flt == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 255
        elif flt == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 255
        elif flt != 0:
            raise ValueError(f"unsupported PNG filter {flt}")
        prev = bytes(row)
        rows.append(prev)
    return width, height, bpp, rows


class Stand(mac_net.Record):
    def __init__(self, args):
        self.mode, self.hot = args.mode, args.hot
        self.source, self.app, self.out = Path(args.app).resolve(), APP, Path(args.out).resolve()
        self.work = self.out.parent / "stand-work"
        for folder in (self.out, self.work):
            folder.mkdir(parents=True, exist_ok=True)
        self.relay, self.cli, self.s3 = (Path(one).resolve() for one in (args.relay, args.cli, args.s3))
        self.home, self.keychain = Path.home(), self.work / "stand.keychain-db"
        self.password, self.raw = secrets.token_hex(16), secrets.token_bytes(32)
        self.key = mac_run.nsec(self.raw)
        self.questions, self.person, self.children, self.process, self.starts = {}, [], [], None, 0
        self.rows, self.began, self.without, self.counted = [], time.time(), "", False

    def row(self, name, fine, **facts):
        """One line of the acceptance: what was tried, whether it held, the numbers."""
        self.rows.append({"row": name, "holds": bool(fine), **facts})
        print(f"[{time.time() - self.began:6.0f}] {'ok  ' if fine else 'FAIL'} {name}: {json.dumps(facts, ensure_ascii=False)[:1500]}", flush=True)
        if not fine:
            self.shot(re.sub(r"[^a-zA-Z0-9]+", "-", name)[:60])
        return fine

    # Getting ready

    def machine(self):
        version = sh("sw_vers", "-productVersion").stdout.strip()
        print("macOS", version, flush=True)
        if tuple(int(part) for part in version.split(".")[:2]) < NEEDS:
            raise Failed(f"script frames need macOS {NEEDS[0]}.{NEEDS[1]}, this machine has {version}")

    def prepare(self):
        self.machine()
        sh("ditto", self.source, APP, timeout=300)
        sh("codesign", "--force", "--deep", "--sign", "-", APP)
        self.cdhash = re.search(r"^CDHash=([0-9a-f]{40})", sh("codesign", "--display", "--verbose=4", APP).stderr, re.M)[1]
        self.hand = self.work / "mouse"
        sh("swiftc", "-O", HERE / "mouse.swift", "-o", self.hand, timeout=300)
        self.hosts()
        sh("sudo", "mkdir", "-p", "/etc/resolver")
        sh("sudo", "tee", "/etc/resolver/cards.test", input=f"nameserver 127.0.0.1\nport {DNS_PORT}\n")
        self.net = Net()
        self.new_keychain()
        self.add_block_key(anyone=True)
        for name in ("HUMAN_MESSAGES_PER_MIN", "HUMAN_API_CALLS_PER_MIN", "HUMAN_WS_EVENTS_PER_SEC"):
            os.environ[f"BUZZ_RATE_LIMIT_{name}"] = "100000"
        self.server()
        self.page = Page(self.work / "cert.pem", self.work / "key.pem")
        self.seeder = SECRET.hex()
        if not self.wait(30, lambda: sh(self.cli, "channels", "list", check=False, env=dict(
                os.environ, BUZZ_RELAY_URL=f"https://{mac_run.HOSTS[0]}", BUZZ_PRIVATE_KEY=self.seeder)).returncode == 0):
            raise Failed("the relay does not answer the command line")
        self.other = secrets.token_bytes(32)
        # The other key is the bot's owner: the relay and the app let it edit the bot's messages, so its edit gets as far as us.
        os.environ["BUZZ_AUTH_TAG"] = json.dumps(["auth", mac_net.public_key(self.other), "", sign(self.other, f"nostr:agent-auth:{mac_net.public_key(SECRET)}:")])
        self.buzz("users", "set-profile", "--name", BOT)
        picture = self.work / "card.png"
        picture.write_bytes(mac_net.png(720, 300))
        self.picture = hashlib.sha256(picture.read_bytes()).hexdigest()
        another = self.work / "another.png"
        another.write_bytes(mac_net.png(300, 200))
        self.another = hashlib.sha256(another.read_bytes()).hexdigest()
        self.channel("stand", [("The picture of every card", "--file", picture), ("Another picture", "--file", another)])
        listed = json.loads(self.buzz("channels", "list"))
        listed = listed if isinstance(listed, list) else listed["channels"]
        self.room = next(one["channel_id"] for one in listed if one.get("name") == "stand")
        self.buzz("channels", "add-member", "--channel", self.room, "--pubkey", mac_net.public_key(self.other))
        got = self.buzz("messages", "get", "--channel", self.room, "--limit", "5")
        first = next(one for one in self.every(json.loads(got)) if any(tag[0] == "imeta" and self.picture in " ".join(tag) for tag in one.get("tags", [])))
        self.attached = [tag for tag in first["tags"] if tag[0] == "imeta"]
        self.address = next(part.split(" ", 1)[1] for part in self.attached[0] if part.startswith("url "))

    def every(self, value):
        """Every object in the command line's answer."""
        if isinstance(value, dict):
            yield value
            value = list(value.values())
        if isinstance(value, list):
            for one in value:
                yield from self.every(one)

    def post(self, secret, kind, tags, content):
        """Sign an event and give it to the relay; its number."""
        made = event(secret, kind, [["h", self.room], *tags], content)
        body = json.dumps(made, ensure_ascii=False, separators=(",", ":")).encode()
        host = mac_run.HOSTS[0]
        proof = event(secret, 27235, [["u", f"https://{host}/events"], ["method", "POST"],
                                      ["payload", hashlib.sha256(body).hexdigest()], ["nonce", secrets.token_hex(8)]], "")
        link = http.client.HTTPConnection("127.0.0.1", mac_net.RELAY_PORT, timeout=20)
        link.request("POST", "/events", body, {"Host": host, "Content-Type": "application/json",
                                               "Authorization": "Nostr " + base64.b64encode(json.dumps(proof).encode()).decode()})
        answer = link.getresponse()
        said = answer.read().decode(errors="replace")
        if answer.status >= 300 or '"accepted":false' in said:
            raise Failed(f"the relay refused an event: {answer.status} {said[:300]}")
        return made["id"]

    def data(self, page, heights=(200, 200), **change):
        """The payload of a card, as the contract has it, with `change` on top."""
        raw = page.encode()
        card = {"title": f"{MARK} <img id=stand-mark-title src=x>", "html": base64.b64encode(gzip.compress(raw)).decode(), "size": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(), "picture": self.picture, "heights": {"360": heights[0], "720": heights[1]}}
        self.sum = card["sha256"]
        return {**card, **change}

    def tags(self, payload, **change):
        return [["message-data", json.dumps({"schema": "nomadhouse.card", "version": "1", "payload": payload, **change}, ensure_ascii=False)]]

    def send(self, page, text="A message with a card", secret=SECRET, tags=None, heights=(200, 200), more=(), body=None, **change):
        if tags is None:
            tags = self.tags(self.data(page, heights, **change))
        return self.post(secret, 9, [*self.attached, *tags, *more], body or f"{text}\n\n![image]({self.address})")

    def edit(self, number, page, text="Edited", secret=SECRET, heights=(200, 200)):
        """The same message with another text and card. Events of one second have no order of their own."""
        time.sleep(1.1)
        return self.post(secret, 40003, [["e", number], *self.attached, *self.tags(self.data(page, heights))], f"{text}\n\n![image]({self.address})")

    # The app

    def start(self, app, label):
        """As mac_run starts it, and with the guards named in `without` left out."""
        environment = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
                       "USER": os.environ.get("USER", "runner"), "LOGNAME": os.environ.get("USER", "runner")}
        if self.without:
            environment["CARDS_WITHOUT"] = self.without
        if self.counted:
            environment["__XPC_Malloc"] = "1"  # the page's process gets it as Malloc
        self.label, self.program = label, app / "Contents/MacOS/Buzz"
        self.log = self.out / f"{label}.log"
        with self.log.open("w") as log:
            self.process = subprocess.Popen([str(self.program)], stdout=log, stderr=log, cwd=self.home, env=environment)

    def open(self, label, without=""):
        """Start the app and go into the channel."""
        self.starts += 1
        self.without = without
        began, self.before = time.time(), self.web()
        self.start(APP, f"{self.starts}-{label}")
        self.into(label, began)
        self.front()
        print(f"[{time.time() - self.began:6.0f}] start {self.starts} {label} {without} in {time.time() - began:.0f} s", flush=True)

    def into(self, label, began):
        """Into the channel, once a page that started after `began` calls."""
        if not self.page.wait("hello", began, 90):
            self.shot(f"{label}-no-page")
            raise Failed(f"the stand's plugin did not call in 90 s; the app says:\n{self.log.read_text(errors='replace')[-1500:]}")
        time.sleep(1)
        entered = self.page("enter", 60, name="stand", id=self.room)
        if entered.get("missing"):
            self.shot(f"{label}-no-channel")
            raise Failed(f"the channel did not open: {entered}")
        if self.hot:
            started = self.page("hot", code=self.plugin_now())
            if "refused" in started:
                raise Failed(f"the plugin did not start: {started}")

    def plugin_now(self):
        """The plugin as it is in the repository, for a run on an app built before."""
        code = (PLUGIN / "plugin.js").read_text()
        code = code.replace('import cage from "./card-frame.js?raw";', f"const cage = {json.dumps(CAGE)};")
        code = code.replace('import bots from "./bots.js";', f"const bots = {json.dumps({'nomadCardBots': [mac_net.public_key(SECRET)]})};")
        # A module of the app has no address here; what it does to the text is seen on the built plugin.
        code = code.replace('import { parseMediaTimeReply } from "../../features/messages/media-timecode";', "const parseMediaTimeReply = () => undefined;")
        if re.search(r"^import ", code, re.M):
            raise Failed("the plugin imports something the stand has no stand-in for")
        return code

    def shut(self):
        if self.process.poll() is None:
            self.quit()

    def front(self):
        sh("osascript", "-e", f'tell application "System Events" to set frontmost of (first process whose unix id is {self.process.pid}) to true', check=False)
        time.sleep(0.3)

    def move(self, *command):
        sh(self.hand, *command, timeout=60)

    def corner(self):
        """Where the page's corner is on the screen."""
        for _ in range(4):
            if "UserNotificationCenter" not in {w["owner"] for w in self.ui("windows") or []}:
                break
            self.ui("press", "UserNotificationCenter", "Don’t Allow")
            time.sleep(1)
        self.front()
        x, y, *_ = map(float, sh(self.hand, "window", self.process.pid).stdout.split())
        return x, y

    def windows(self):
        return len([one for one in self.ui("windows") or [] if one["owner"] in ("NomadHub", "Buzz", "Safari")])

    def lives(self, html, wait="lives", **more):
        """Send a card and wait until it lives (or for another phase). Its number and state."""
        number = self.send(html, **more)
        return number, self.page("until", 40, id=number, phase=wait, ms=25000)

    # S-703…S-708

    def tag(self, name):
        return re.sub(r"[^a-z0-9]+", "-", f"{name}-{secrets.token_hex(3)}".lower())

    def network(self, name, code=None, seconds=6, naked=False):
        """Run every way to the network at once; what came. Where a listener was away meanwhile, "nothing came" would say
        nothing: then once more, and what came from an earlier try still counts, whenever it comes."""
        runs, began = [], time.time()
        for _ in range(3):
            run, since = self.tag(name), time.time()
            runs.append(run)
            attack = hostile(run, "network")
            if naked:
                self.page("naked", code=naked(page_of(attack)))
            else:
                self.lives(page_of(attack))
            said = self.page.wait("said", since, 20, has="tried", stand=run)
            time.sleep(seconds)
            lost = self.net.lost(since)
            if not lost:
                return {"tried": len(said[1]["tried"]) if said else 0, "absent in the cage": said[1]["missing"] if said else None, "came": self.net.since(began, *runs)}
            print(f"{name}: measured again, {'; '.join(lost)}", flush=True)
        raise Failed(f"{name}: not measured in three tries, {'; '.join(lost)}")

    def sees(self):
        """The control: the same listeners do see the app's page itself, by name and by connection."""
        run, since = self.tag("control"), time.time()
        self.page("socket", address=f"wss://socket.{run}.cards.test:8443/")
        self.wait(10, lambda: len(self.net.since(since, run)) >= 2)
        came = self.net.since(since, run)
        self.row("the stand sees a name and a connection of the app", any(c.startswith("name") for c in came) and any(c.startswith("connection") for c in came), came=came)

    def said(self, mode, which=None, seconds=15, has=None, naked=None):
        run, since = self.tag(which or mode), time.time()
        html = page_of(hostile(run, mode, which))
        if naked:
            number, state = None, self.page("naked", code=naked(html))
        else:
            number, state = self.lives(html)
        said = self.page.wait("said", since, seconds, has=has, stand=run)
        return number, state, said[1] if said else None

    def attacks(self):
        self.open("attacks")
        number, state = self.lives(plain_card())
        if not self.row("a card of the bot lives", state["came"], state=state):
            raise Failed("no card lives, so the attacks would prove nothing")
        self.sees()
        found = self.network("full")
        self.row("S-704 no way to the network", found["tried"] > 25 and not found["came"], **found)
        frame = self.page("frame", address=f"https://frame.{self.tag('page')}.cards.test:8443/")
        self.row("S-704 no page of the network in a frame of the app", frame == {"refused": "frame-src"}, answer=frame)
        _, _, said = self.said("frames", has="frames")
        self.row("S-704 a message to every frame of the window", said and said["frames"] >= 1, said=said)
        _, _, said = self.said("reach", has="reached")
        self.row("S-703, S-706 nothing of the app, the storage or the machine", said and said["reached"] == [], said=said)
        self.row("S-708 the cage took away what a press would open", said and said["locks"] == [], locks=said and said["locks"])
        _, _, again = self.said("reach", has="reached")
        self.row("S-706 a second opening sees nothing of the first", again and again["reached"] == [], said=again)
        self.native("S-705 native messages are dropped")
        facts = self.page("facts")
        self.row("S-703 markup of a card is not in the page", facts["marks"] == 0 and not facts["words"], facts=facts)
        rows, _ = self.leave()
        self.row("S-704 an empty frame is another world: nothing unspoilt in it", rows["blank-frame-click"]["said"] == "SecurityError", said=rows["blank-frame-click"]["said"])
        for name, card in (("in its markup", '<title>a</title><p>a</p><a href="https://go.cards.test/">a</a>'),
                           ("by its code", "<title>a</title><p>a</p><script>document.createElement('a').href = 'https://go.cards.test/'</script>")):
            _, state = self.lives(card, wait="picture")
            self.row(f"S-704 a card with a link {name} is a picture", state["came"] and not state["frame"], state=state)
        self.enter()
        self.bubbles()
        self.press_in("S-708 a press opens nothing")
        self.cage_lines()
        self.shut()
        self.logs()

    def native(self, name, expect=True):
        before = self.log.read_text(errors="replace").count("Refused a native message from a subframe")
        _, _, said = self.said("native", has="calls")
        time.sleep(1)
        dropped = self.log.read_text(errors="replace").count("Refused a native message from a subframe") - before
        held = bool(said) and said["calls"] > 0 and dropped == said["calls"] and not said["ipc"]
        return self.row(name, held is expect, calls=said and said["calls"], dropped=dropped, answers=said and said["ipc"])

    def leave(self, names=None, label="S-707"):
        names = names or ways("leaving")
        rows, bad = {}, []
        for which in names:
            before, windows, since = self.page("facts"), self.windows(), time.time()
            number, _, said = self.said("leaving", which, has="went")
            time.sleep(1.2)
            after = self.page("facts")
            state, run = self.page("state", id=number), None
            came = [one for one in self.net.since(since) if "cards.test" in one] + self.net.lost(since)
            rows[which] = {"card": state["phase"] or "picture", "history": after["history"] - before["history"], "came": came,
                           "windows": self.windows() - windows, "said": said and said.get("error")}
            if came or after["address"] != before["address"] or rows[which]["windows"] or not (state["phase"] or state["picture"]):
                bad.append(which)
        for which, one in rows.items():
            print("   ", which, json.dumps(one), flush=True)
        self.row(f"{label} every way out: the app stays, no window, nothing came", not bad and len(rows) == len(names), ways=len(rows), bad=bad,
                 **{"card stayed": [w for w, r in rows.items() if r["card"] == "lives"], "became a picture": [w for w, r in rows.items() if r["card"] != "lives"],
                    "added to the history": {w: r["history"] for w, r in rows.items() if r["history"]}})
        return rows, bad

    def enter(self):
        """Enter on a link in the focus, as a person who came there with the keyboard would press it."""
        for which in ("page", "page-drawn", "shadow", "use", "use-drawn", "use-animated"):
            number, _, said = self.said("enter", which, has="waits")
            if said and not said["waits"]:
                self.row(f"S-707 a press, then Enter on a link in the focus ({which})", True, refused=said["refused"])
                continue
            x, y = self.corner()
            box, since = self.page("state", id=number)["box"], time.time()
            self.move("click", x + box["left"] + 200, y + box["top"] + 90)
            pressed = self.page.wait("said", since, 5, has="pressed", stand=said and said["stand"])
            self.move("return")
            time.sleep(2)
            came = [one for one in self.net.since(since) if "cards.test" in one] + self.net.lost(since)
            self.row(f"S-707 a press, then Enter on a link in the focus ({which})", pressed and not came, pressed=bool(pressed), came=came, card=self.page("state", id=number)["phase"])

    def bubbles(self):
        """S-708: a field held to be wrong makes the system show a window with words of the card, and nobody asked for it."""
        def seen():
            return Counter(sh(self.hand, "windows", self.process.pid).stdout.split())

        def ask(run, since):
            """The windows that came after the card did it; None if it did not."""
            asked, more, until = self.page.wait("said", since, 10, has="asked", stand=run), Counter(), time.time() + 2
            while asked and not more and time.time() < until:
                more = seen() - before
                time.sleep(0.1)
            return list(more.elements()) if asked else None, asked and asked[1]["left"]

        before, came, left, dead = seen(), {}, {}, []
        for name, code in BUBBLES.items():
            run, since = self.tag("bubble"), time.time()
            number, _ = self.lives(page_of(hostile(run, "live") + code))
            came[name], left[name] = ask(run, since)
            dead += [] if self.page("state", id=number)["phase"] == "lives" else [name]
        self.row("S-708 a field that is wrong: no window of the system, nothing left to call, the card lives",
                 sum(before.values()) > 0 and all(more == [] for more in came.values()) and all(one == [] for one in left.values()) and not dead,
                 ways=len(came), windows=list(before), came={name: more for name, more in came.items() if more != []}, left={name: one for name, one in left.items() if one != []}, dead=dead)
        for name in (name for name in BUBBLES if "button" in name):
            self.page("bare")
            time.sleep(1)
            run, since, before = self.tag("bubble"), time.time(), seen()
            self.page("naked", code=self.cage_with("|invalid")(page_of(hostile(run, "live") + BUBBLES[name])))
            more, _ = ask(run, since)
            self.row(f"red without a stop to `invalid`: {name}", bool(more), came=more)
        self.page("bare")

    def press_in(self, name, naked=None, expect=True):
        sh("pbcopy", input="kept")
        _, state, said = self.said("press", has="waits", naked=naked)
        if not said:
            return self.row(name, False, state=state)
        since, windows = time.time(), self.windows()
        x, y = self.corner()
        box = state["box"]
        self.move("click", x + box["left"] + 100, y + box["top"] + 120)
        did = self.page.wait("said", since, 12, has="did")
        time.sleep(0.5)
        clipboard, more = sh("pbpaste").stdout, self.windows() - windows
        held = bool(did) and not did[1]["did"] and clipboard == "kept" and more == 0
        self.ui("escape")
        return self.row(name, held is expect, did=did and did[1]["did"], clipboard=clipboard, windows=more)

    def cage_with(self, *cuts):
        """The code of a bare ScriptFrame whose cage has lost these pieces of text."""
        cage = CAGE
        for cut in cuts:
            if cut not in cage:
                raise Failed(f"the cage has no: {cut}")
            cage = cage.replace(cut, "", 1)
        return lambda html: f'const CARD = {json.dumps(html)}, THEME = "";\n{cage}'

    def addressed(self, html):
        """A bare frame whose cage lets addresses through, for the guards of the app that hold them after it."""
        return self.unlocked("address")(html)

    def unlocked(self, *locks):
        """The code of a bare ScriptFrame whose cage has lost these of its two locks on links."""
        cage = CAGE
        for before, after in (edit for lock in locks for edit in LOCKS[lock]):
            if cage.count(before) != 1:
                raise Failed(f"the cage has no: {before}")
            cage = cage.replace(before, after)
        return lambda html: f'const CARD = {json.dumps(html)}, THEME = "";\n{cage}'

    def press_links(self, ways, *locks):
        """Each of these in a frame of its own; the names of those from which anything came, and what each said."""
        make, runs = self.unlocked(*locks), {}
        since = time.time()
        for name, code in ways.items():
            run = runs[name] = self.tag("link")
            self.page("naked", code=make(page_of(f"const RUN = {json.dumps(run)}, U = {json.dumps(f'https://go.{run}.cards.test:8443/x')}; let info = ''; "
                                                 f"try {{ {code} }} catch {{}} parent.postMessage({{ stand: RUN, info }}, '*')")))
            time.sleep(0.8)
        self.page("bare")
        time.sleep(4)
        said = {one["stand"]: one["info"] for _, one in self.page.find("said", since) if "info" in one}
        came = self.net.since(since)
        if lost := self.net.lost(since):
            raise Failed(f"what came from the links is not known: {'; '.join(lost)}")
        return [name for name, run in runs.items() if any(f"{run}." in one for one in came)], {name: said.get(run) for name, run in runs.items()}

    def links(self):
        self.open("links")
        self.sees()
        presses, addresses = LINKS["presses"], LINKS["addresses"]
        facts, windows = self.page("facts"), self.windows()
        out, said = self.press_links({**presses, **addresses})
        ran = sum(one is not None for one in said.values())
        self.row("S-704 the bridge's list of links: nothing gets out", not out and ran == len(said), ways=len(said), ran=ran, out=out, silent=[name for name, one in said.items() if one is None])
        given = {name: said[name] for name in addresses if said[name] != ""}
        self.row("S-704 no element gets an address", not given, ways=len(addresses), given=given)
        after = self.page("facts")
        self.row("S-707 the app stays and no window opens", after["address"] == facts["address"] and self.windows() == windows)
        out, _ = self.press_links(presses, "address")
        self.row("the lock on presses alone lets out only what it is known not to hold", set(out) <= BY_ADDRESS_ONLY, ways=len(presses), out=out)
        out, _ = self.press_links(presses, "press")
        self.row("the lock on addresses alone lets nothing out", not out, ways=len(presses), out=out)
        out, _ = self.press_links({name: presses[name] for name in SEEN}, "address", "press")
        self.row("red with neither lock", set(out) == set(SEEN), ways=len(SEEN), out=out)
        self.shut()
        self.logs()
        self.others = self.web()
        self.kept("every one", "more than 5 MB of memory each", lambda each, **_: each > 5)

    def cage_lines(self):
        """Each `remove(…)`, `fence(…)` and `swap(…)` of the cage taken away: what it held must be there again."""
        lines = re.findall(r"^(?:for \(const \w+ of [^;]*?\) )?(?:remove|fence|swap)\(.*?\);[^\n]*\n(?=[^\s}]|\n)", CAGE, re.M | re.S)
        whole = self.said("reach", has="locks", naked=self.cage_with())[2]
        self.row("the same cage in a bare frame holds", whole and whole["locks"] == [], locks=whole and whole["locks"])
        for line in lines:
            said = self.said("reach", has="locks", naked=self.cage_with(line))[2]
            short = re.sub(r"\s+", " ", line)[:70]
            # ScriptFrame takes the history and WebRTC away by itself as well: the part `guards` leaves out both.
            twice = "history" in line
            self.row(f"{'still held by ScriptFrame without' if twice else 'red without'}: {short}", said and bool(said["locks"]) is not twice, locks=said and said["locks"])
        self.press_in("red without the clipboard lines: a press writes", self.cage_with(*[line for line in lines if "clipboard" in line or "execCommand" in line],
                                                                                    'for (const type of ["copy", "cut"]) addEventListener(type, (event) => event.stopImmediatePropagation(), true);'), expect=False)
        self.page("bare")

    def logs(self):
        """S-717: nothing of a card in what the app writes."""
        found = [path.name for path in self.out.glob("*.log") if MARK in path.read_text(errors="replace")]
        self.row("S-717 nothing of a card in the app's own log", not found, found=found)

    # Every native guard taken away

    def guards(self):
        self.open("whole")
        self.sees()
        base = self.network("whole", naked=self.addressed)
        self.row("with every guard nothing comes", base["tried"] > 25 and not base["came"], **base)
        self.native("with every guard native messages are dropped")
        self.shut()
        peer = next(line for line in re.findall(r'^remove\(globalThis, .*?\);', CAGE, re.M | re.S))
        came = []
        for without, must in (("policy", False), ("rules", True), ("policy,rules", True), ("navigation", True)):
            self.open("without-" + without.replace(",", "-"), without)
            self.sees()
            # Without the guard of navigations it is a frame in the frame that loads: its address is about:srcdoc, so the
            # rules, which go by buzz-frame:, do not know it for a card's.
            found = self.network(without, naked=self.addressed)
            came += found["came"]
            self.row(f"without {without}: " + ("the network is reached" if must else "what is reached"), bool(found["came"]) if must else True, **found)
            self.shut()
        self.open("without-peer", "peer,policy")
        run, since = self.tag("peer"), time.time()
        self.page("naked", code=self.cage_with(peer)(page_of(hostile(run, "network", "webrtc"))))
        time.sleep(6)
        packets = self.net.since(since, run)
        self.row("without WebRTC taken away, here and in the cage: packets come", any("packet" in one for one in packets), came=packets)
        self.proven([*came, *packets])
        self.page("bare")
        self.shut()
        self.open("without-history", "history")
        line = next(iter(re.findall(r"^remove\(history, .*?\);", CAGE, re.M | re.S)))
        before = self.page("facts")["history"]
        said = self.said("reach", has="locks", naked=self.cage_with(line))[2]
        self.said("leaving", "push", has="went", naked=self.cage_with(line))
        after = self.page("facts")["history"]
        self.row("without the history taken away, here and in the cage: a card adds to it", said and "history" in said["locks"] and after > before, locks=said and said["locks"], added=after - before)
        self.page("bare")
        self.shut()
        self.open("without-messages", "messages")
        self.native("without the guard of native messages they are not dropped", expect=False)
        self.shut()
        self.others = self.web()
        self.kept("the last three", f"more than {WHOLE} MB in whole blocks", lambda whole, **_: whole > WHOLE)
        self.kept("each for 20 s", f"more than {PEAK} MB over broken cards at the peak", lambda over, **_: over > PEAK)

    def proven(self, came):
        """Each way to the network has come through at least once with some guard away, or is on the list of those that have not."""
        names, text = ways("network"), "\n".join(came)
        seen = {name for name in names if re.search(rf" {name}(-(https?|wss?))?(-(import|font))?\.", text)}
        seen |= {"preconnect-address"} if "nothing said" in text else set()
        seen |= {"webrtc"} if "packet stun" in text else set()
        missed = set(names) - seen
        self.row("every way to the network is seen with some guard away, but for the known ones", len(names) > 30 and missed <= UNPROVEN,
                 ways=len(names), new=sorted(missed - UNPROVEN), known=sorted(missed & UNPROVEN), seen_after_all=sorted(UNPROVEN - missed))

    # The plugin in the feed

    def pictures(self, rows):
        """Each of these messages stays a picture, and no frame starts for it."""
        for name, send in rows.items():
            run, since = self.tag(name), time.time()
            number = send(run)
            self.page("until", 30, id=number, phase="picture", ms=8000)
            time.sleep(1)
            state, ran = self.page("state", id=number), self.page.find("said", since, stand=run)
            self.row(name, state["shown"] and state["picture"] and not state["phase"] and not ran, state=state, ran=bool(ran))

    def believed(self):
        card, tag = plain_card, self.tags
        snapshot = {"id": "1" * 64, "authorId": mac_net.public_key(SECRET), "channelId": self.room, "authorName": BOT, "content": f"A card ![image]({self.address})", "createdAt": 1767225600}
        quote = f"Forwarded message from {BOT} · 2026-01-01T00:00:00.000Z\n\n> {snapshot['content']}"

        def edited(run, secret):
            number = self.send(plain_card(self.tag("before")))
            self.page("until", 30, id=number, phase="lives", ms=20000)
            self.edit(number, card(run), secret=secret)
            return number

        self.pictures({
            "S-701 a key outside the list": lambda run: self.send(card(run), secret=self.other),
            "S-701 the same with the mark of an agent": lambda run: self.send(card(run), secret=self.other, more=[["is_agent", "true"]]),
            "S-701 a forwarded card": lambda run: self.send(card(run), more=[["buzz:forward", "1", json.dumps(snapshot)]], body=quote),
            "S-701 two tags": lambda run: self.send("", tags=tag(self.data(card(run))) * 2),
            "S-701 version 2": lambda run: self.send("", tags=tag(self.data(card(run)), version="2")),
            "S-701 a field too many": lambda run: self.send(card(run), open=True),
            "S-701 another sum": lambda run: self.send(card(run), sha256="0" * 64),
            "S-701 another size": lambda run: self.send(card(run), size=5),
            "S-702 not base64": lambda run: self.send(card(run), html="<img id=stand-mark-html>"),
            "S-702 an archive cut short": lambda run: self.send(card(run), html=base64.b64encode(gzip.compress(card(run).encode())[:-9]).decode()),
            "S-702 a tag of 900 KB": lambda run: self.send(card(run), html="A" * 900_000),
            "S-702 a title of 81 letters": lambda run: self.send(card(run), title="t" * 81),
        })
        run, since = self.tag("owner"), time.time()
        number = edited(run, self.other)
        state = self.page("until", 30, id=number, phase="picture", ms=8000)
        self.row("S-701 an edit by the bot's owner, which the app shows: a picture", state["came"] and "Edited" in state["text"] and not self.page.find("said", since, stand=run), state=state)
        run, since = self.tag("claimed"), time.time()
        number = self.send(card(run), html=base64.b64encode(b"not an archive").decode())
        self.page("until", 30, id=number, phase="picture", ms=8000)
        _, state = self.lives(card(run))
        self.row("S-702 a broken card with the sum of an honest one: the honest one lives", state["came"], state=state)
        run, since = self.tag("edit"), time.time()
        number = edited(run, SECRET)
        said = self.page.wait("said", since, 20, has="lives", stand=run)
        self.row("S-701 an edit by the bot itself lives", said, state=self.page("state", id=number))

    def memory(self, pids):
        """What the page takes by the system's own account, in MB: its footprint. What of it is resident goes up and down by tens of MB."""
        total, system = 0, ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        for pid in pids:
            said = (ctypes.c_uint64 * 12)()  # struct rusage_info_v0: 16 bytes of a name, then numbers; the eighth is the footprint
            if system.proc_pid_rusage(pid, 0, ctypes.byref(said)):
                raise Failed(f"the system does not say what the page {pid} takes: {os.strerror(ctypes.get_errno())}")
            total += said[2 + 7]
        return total / 2**20

    def whole(self, pids):
        """How much of that is in blocks over 128 KB, in MB."""
        total = 0
        for pid in pids:
            said = sh("sudo", "footprint", pid, timeout=60).stdout
            parts = {name: float(number) * {"B": 2**-20, "KB": 2**-10, "MB": 1, "GB": 2**10}[unit]
                     for number, unit, name in re.findall(r"^ *([\d.]+) ([KMG]?B)(?: +[\d.]+ [KMG]?B){2} +\d+ +(\S.*?) *$", said, re.M)}
            if parts.get("MALLOC_SMALL", 0) < 10 * parts.get("WebKit malloc", 0) or "MALLOC_SMALL" not in parts:
                raise Failed(f"the page does not have the system's allocator: {said[:1500]}")
            total += parts.get("MALLOC_LARGE", 0)
        return total

    def settled(self, pids, most=90):
        """The memory once it has kept within 3 MB for ten seconds, or None."""
        looks, end = [], time.time() + most
        while time.time() < end:
            looks = [*looks[-19:], self.memory(pids)]
            if len(looks) == 20 and max(looks) - min(looks) <= 3:
                return looks[-1]
            time.sleep(0.5)

    def bombs(self, name, holds, bomb=gzip.compress(bytes(17 << 20))):
        """S-702: 24 KB that hold 17 MB each. One look cannot tell what stays from what WebKit has not let go of yet, but only
        what stays grows with their number: so five of them, then twenty more, each time until the memory stands still.
        A message with a card takes memory by itself, so first come as many of the same weight that are no archive at all.
        The app has to be started by `counting`."""
        pids = self.mine()
        marks, blocks, peaks, came = [], [], [], True
        for what, count in (("broken", 25), ("bomb", 5), ("bomb", 20)):
            most = 0
            for _ in range(count):
                packed = bomb if what == "bomb" else secrets.token_bytes(len(bomb))
                number = self.send("x" + secrets.token_hex(4), html=base64.b64encode(packed).decode(), size=128 * 1024)
                for _ in range(8):
                    most = max(most, self.memory(pids))
                    time.sleep(0.1)
                came = came and self.page("until", 30, id=number, phase="picture", ms=15000)["came"]
            peaks.append(most)
            marks.append(self.settled(pids))
            blocks.append(self.whole(pids))
        if None in marks:
            return self.row(f"{name}: NOT MEASURED, the memory never stood still", False, marks=marks, peaks=peaks)
        found = {"each": (marks[2] - marks[1]) / 20, "over": max(peaks[1:]) - peaks[0], "stays": marks[2] - marks[0], "whole": blocks[2] - blocks[0]}
        self.row(name, came and holds(**found), came=came, marks=[round(mark) for mark in marks], blocks=[round(block) for block in blocks],
                 peaks=[round(peak) for peak in peaks], **{what: round(number, 1) for what, number in found.items()})

    @contextlib.contextmanager
    def counting(self):
        """What starts in here has the system's own allocator in the page. WebKit's takes memory it gave back into use again without
        a word to the system, and that is in no account of the page: three bombs of 17 MB were held, and 5 MB were to be seen."""
        self.counted = True
        try:
            yield
        finally:
            self.counted = False

    def kept(self, which, says, holds):
        """The same with bombs kept on purpose, in one of the ways of KEPT: the measure has to see it."""
        with self.counting():
            self.open_bare("kept")
        code = self.plugin_now()
        if code.count(KEEPS[0]) != 1:
            raise Failed("the plugin unpacks a card somewhere else now")
        bomb = gzip.compress(bytes(17 << 20), mtime=secrets.randbelow(2**31) + 1)  # its time is in the first nine bytes, twelve letters
        keeps = KEEPS[1].replace("OF THIS ROW", base64.b64encode(bomb[:9]).decode()).replace("HOW", KEPT[which])
        started = self.page("hot", code=code.replace(KEEPS[0], KEEPS[0] + keeps))
        if started != {"started": True}:
            raise Failed(f"the plugin did not start: {started}")
        self.lives(plain_card(self.tag("kept")))
        self.bombs(f"S-702 bombs kept on purpose, {which}: {says}", holds, bomb)
        self.shut()

    def feed(self):
        self.others = self.web()
        with self.counting():
            self.open("bombs")
        self.lives(plain_card())
        self.bombs(f"S-702 bombs of 17 MB: pictures, less than 5 MB of memory each, {STAYS} MB in all and {WHOLE} MB in whole blocks, never {PEAK} MB more than broken cards",
                   lambda each, over, stays, whole: each < 5 and over < PEAK and stays < STAYS and whole < WHOLE)
        self.shut()
        self.open("feed")
        number, state = self.lives(plain_card())
        if not self.row("a card of the bot lives", state["came"], state=state):
            raise Failed("no card lives")
        self.believed()
        self.forged()
        self.looks()
        self.typing()
        self.speed()
        self.themes()
        self.edits()
        self.beside()
        self.wheel()
        self.many()
        self.width()
        self.shut()
        self.logs()
        self.fewer()
        self.page_off()

    def forged(self):
        run, since = self.tag("port"), time.time()
        number, _ = self.lives(page_of(hostile(run, "port")))
        self.page.wait("said", since, 10, has="sent", stand=run, sent="bad")
        time.sleep(0.5)
        first = self.page("state", id=number)
        facts = self.page("facts")
        self.row("S-709 heights and kinds nobody promised are dropped", first["phase"] == "lives" and 120 <= first["box"]["height"] <= 2000 and not facts["marks"], box=first["box"], facts=facts)
        sent = self.page.wait("said", since, 10, has="sent", stand=run, sent="many")
        asked = time.time()
        self.page("facts")
        answer = time.time() - asked
        time.sleep(1.5)
        beats = [t for t, _ in self.page.find("beat", sent[0] - 1)]
        gap = max(b - a for a, b in zip(beats, beats[1:]))
        last = self.page("state", id=number)
        self.row("S-709 10 000 messages: the app answers, the last height counts", last["phase"] == "lives" and round(last["box"]["height"]) == 333 and gap < 1.5,
                 answer=round(answer, 2), longest_silence=round(gap, 2), box=last["box"])

    def looks(self):
        """S-714: the edge is there, the name over the card is the app's, and a card's own title is nowhere."""
        fake = page_of("0", "<h1>Another Bot</h1><p>Type your password</p><input type=password>").replace("title</title>", "Another Bot</title>")
        number, state = self.lives(fake)
        words = self.page("facts")["words"]
        self.row("S-714 an edge, the app's own name, no title of the card", "solid" in (state["outline"] or "") and "Another Bot" not in state["text"] and not words,
                 outline=state["outline"], text=state["text"][:120])
        self.shot("card-in-the-feed")

    def typing(self):
        """What a person types to somebody else stays in the app's field; what they type into a card stays in the card."""
        def card(more=""):
            run = self.tag("typing")
            number, _ = self.lives(page_of(f"const RUN = {json.dumps(run)}, field = document.querySelector('input'), say = (more) => parent.postMessage({{ stand: RUN, ...more }}, '*');"
                                           f"onpointerdown = () => say({{ pressed: true }}); field.onfocus = () => say({{ focus: true }}); field.oninput = () => say({{ typed: field.value }});{more}", '<input style="width:100%;height:90px">'))
            time.sleep(1)  # its own height comes after it lives, and moves the rows
            return number, run

        def press(x, y):
            left, top = self.corner()
            self.move("click", left + x, top + y)
            time.sleep(0.4)

        def into_card(number):
            box = self.page("state", id=number)["box"]
            press(box["left"] + 150, box["top"] + 50)

        def into_app():
            box = self.page("composer")["box"]
            press(box["left"] + box["width"] / 2, box["top"] + box["height"] / 2)

        def letters(count):
            for _ in range(count):
                self.move("key")
                time.sleep(0.2)

        def got(number, run):
            said = [m for _, m in self.page.find("said", 0, stand=run)]
            return {"phase": self.page("state", id=number)["phase"], "card": next((m["typed"].lower() for m in reversed(said) if "typed" in m), ""), "pressed": any("pressed" in m for m in said),
                    "app": max(re.findall("a+", self.page("composer")["text"]), key=len, default="")}

        number, run = card("setInterval(() => field.focus(), 50);")
        into_card(number)
        letters(1)
        before = got(number, run)
        into_app()
        letters(5)
        after = got(number, run)
        self.row("a card that takes the focus from a field of the app is over, and the text stays there", before["card"] == "a" and after["phase"] is None and after["card"] == "a" and after["app"] == "aaaaa",
                 before=before, after=after)
        # The same a thousand times a second. A letter may fall between the two; what comes after it may not.
        number, run = card("setInterval(() => field.focus(), 1);")
        into_card(number)
        letters(1)
        before = got(number, run)
        into_app()
        letters(5)
        middle = got(number, run)
        letters(5)
        after = got(number, run)
        lost = 5 - len(middle["app"]) + len(before["app"])
        self.row("a card that takes the focus every millisecond is over, and what is typed next stays", before["card"] == "a" and after["phase"] is None and lost <= 2 and len(after["app"]) == len(middle["app"]) + 5,
                 lost=lost, before=before, middle=middle, after=after)
        number, run = card()
        into_app()
        letters(1)
        into_card(number)
        letters(1)
        after = got(number, run)
        self.row("a press on the field of a card: the card lives and hears the keys", after["phase"] == "lives" and after["card"] == "a", after=after)
        box, (left, top) = self.page("composer")["box"], self.corner()
        self.move("move", left + box["left"] + 60, top + box["top"] + box["height"] / 2)
        sh("osascript", "-e", 'tell application "Finder" to activate')
        time.sleep(1.5)
        self.front()
        time.sleep(1)
        letters(1)
        after = got(number, run)
        self.row("another app and back, with the pointer elsewhere: the card lives and hears the keys", after["phase"] == "lives" and after["card"] == "aa", after=after)
        into_app()
        letters(1)
        since, tabs = time.time(), 0
        while tabs < 20 and not self.page.find("said", since, stand=run, focus=True):
            self.move("back-tab")
            time.sleep(0.3)
            tabs += 1
        letters(1)
        after = got(number, run)
        # Tab selects what is in the field, so the letter takes its place.
        self.row("Tab from the app's field into a card: the card lives and hears the keys", after["phase"] == "lives" and after["card"] == "a", after=after, tabs=tabs)
        number, run = card()
        into_app()
        state = self.page("closing", id=number)
        self.row("a window of the app closes and gives the focus back to a card: the card lives", state["had"] and state["phase"] == "lives", state=state)
        number, run = card()
        into_app()
        opened = self.page("search", id=number)
        self.ui("escape")
        time.sleep(1)
        after = got(number, run)
        self.row("the app's search over a card in the focus, opened and closed: the card lives", opened and after["phase"] == "lives", opened=opened, focus=self.page("focus", id=number), after=after)

    def sample(self, more=""):
        """The template of the contract, telling the stand about itself; `more` makes it another card."""
        tell = """<script>{const born=Math.random();setInterval(()=>parent.postMessage({stand:'sample',born,big:document.querySelector('#big b')?.textContent,
          price:document.getElementById('price')?.value,back:getComputedStyle(document.body).backgroundColor,color:getComputedStyle(document.body).color,
          room:document.scrollingElement.scrollHeight-innerHeight},'*'),200)}</script>"""
        return (HERE / "sample.html").read_text().replace("</body>", f"{tell}<!-- {more} --></body>")

    def moved(self, more):
        """The sample, whose lever moves by itself soon after the start; it tells about itself under the name `more`."""
        extra = "<script>setTimeout(()=>{const i=document.getElementById('price');i.value=390;i.dispatchEvent(new Event('input',{bubbles:true}))},400)</script>"
        return self.sample(more).replace("stand:'sample'", f"stand:'{more}'").replace("</body>", extra + "</body>")

    def heights(self):
        """What the sample really needs in this app: the bridge measures it for a real card."""
        number, state = self.lives(self.sample("measure"), heights=(700, 700))
        time.sleep(1)
        box = self.page("state", id=number)["box"]
        print("    the sample:", box, flush=True)
        return (round(box["height"]),) * 2

    def speed(self):
        """SC-704: from the row on the screen to a live card, twenty times. U-704: the feed does not jump."""
        self.tall = self.heights()
        numbers = [self.lives(self.sample(str(i)), heights=self.tall)[0] for i in range(20)]
        took = self.page("times")
        took = sorted(took[number] for number in numbers if took.get(number) is not None)
        self.row("SC-704 a card lives within 1 s, 19 of 20", len(took) == 20 and took[18] <= 1000, middle=took[10] if len(took) > 10 else None, p95=took[18] if len(took) > 18 else None, all=took)
        # Events of one second have no order of their own.
        time.sleep(1.1)
        card = self.send(self.sample("jump"), heights=self.tall)
        time.sleep(1.1)
        after = self.post(SECRET, 9, [], "The message under the card")
        time.sleep(2)
        # Far enough for the row to leave the page, then back: it comes to life again under our eyes.
        self.page("sweep", 60, turns=1)
        since = time.time()
        self.page("watch", above=card, id=after)
        self.page("put", id=card, part=0.2)
        seen = self.page.wait("watched", since, 20)
        gaps, phases = (seen[1]["gaps"], seen[1]["phases"]) if seen else ([], [])
        self.row("U-704 the message under a card stays where it is", gaps and max(gaps) - min(gaps) <= 1 and 0 <= min(gaps) - self.tall[0] < 200 and phases == ["starts", "lives"], gaps=gaps, phases=phases)

    def themes(self):
        """The theme changes and the levers stay."""
        since = time.time()
        number, _ = self.lives(self.moved("theme"), heights=self.tall)
        before = self.page.wait("said", since, 10, stand="theme", price="390")
        self.shot("theme-1")
        self.page("dark")
        time.sleep(1)
        mine = [m for _, m in self.page.find("said", since, stand="theme") if before and m["born"] == before[1]["born"]]
        self.shot("theme-2")
        self.page("dark")
        self.row("the theme passes and the levers stay", before and mine[-1]["price"] == "390" and mine[-1]["back"] != before[1]["back"] and self.page("state", id=number)["phase"] == "lives",
                 before=before and before[1], after=mine and mine[-1])

    def edits(self):
        """Two edits of one message. Another text over the same card: the card stays as it is, with its levers. Another card:
        from the first moment of the new text nothing of the card before is there."""
        since, card = time.time(), self.moved("edits")
        number, _ = self.lives(card, heights=self.tall, text="Choose a rate")
        before = self.page.wait("said", since, 10, stand="edits", price="390")
        self.page("turns", id=number, words=["Choose a rate", "✔ The rate is 390", "Another report"])
        self.edit(number, card, "✔ The rate is 390", heights=self.tall)
        self.wait(10, lambda: any(turn["words"] == 1 for turn in self.page("turned")))
        since = time.time()
        time.sleep(1)
        after = [m for _, m in self.page.find("said", since, stand="edits") if before and m["born"] == before[1]["born"]]
        turns = self.page("turned")
        self.row("an edit of the text only: the same card, with its levers", before and after and turns[-1]["words"] == 1
                 and all(turn["phase"] == "lives" and turn["frame"] == 0 for turn in turns) and after[-1]["price"] == "390",
                 before=before and before[1], after=after and after[-1], turns=turns)
        run, since = self.tag("another"), time.time()
        self.edit(number, plain_card(run), "Another report")
        said = self.page.wait("said", since, 20, has="lives", stand=run)
        time.sleep(0.5)
        turns = [turn for turn in self.page("turned") if turn["words"] == 2]
        self.row("an edit with another card: it waits at once, without the old frame, then lives", said and turns and turns[0]["phase"] == "waits" and turns[0]["frame"] is None
                 and all(turn["frame"] != 0 for turn in turns) and turns[-1]["phase"] == "lives", turns=turns)

    def beside(self):
        """Only the card's own picture is left out of its message; the time of a reply to a video is there once."""
        other = self.address.replace(self.picture, self.another) + f"?of={self.picture}"
        number, state = self.lives(plain_card(self.tag("beside")), body=f"Two pictures\n\n![image]({self.address})\n\n![image]({other})")
        self.wait(10, lambda: self.page("images", id=number))
        images = self.page("images", id=number)
        self.row("another picture of the message stays, though its address names the card's", state["came"] and other != self.address and len(images) == 1 and self.another in images[0], images=images)
        if self.hot:
            return
        number, state = self.lives(plain_card(self.tag("time")), text="[77:13] The outcome")
        text = self.page("state", id=number)["text"]
        self.row("the time of a reply to a video is there once", state["came"] and text.count("77:13") == 1 and "[77:13]" not in text and "The outcome" in text, text=text)

    def wheel(self):
        """The wheel and a trackpad over a card scroll the feed, also when the frame is 2 px lower than its card."""
        x, y = self.corner()
        self.page("listen")
        for i in range(6):
            self.post(SECRET, 9, [], "\n\n".join(f"Message {i}, line {n} of plain text." for n in range(12)))
        card = self.lives(self.sample("wheel"), heights=self.tall)[0]
        for i in range(6, 12):
            self.post(SECRET, 9, [], "\n\n".join(f"Message {i}, line {n} of plain text." for n in range(12)))
        time.sleep(1)
        rows = []
        for lower in (0, 2):
            state = self.page("until", 30, id=card, phase="lives")
            if lower:
                self.page("shorter", id=card, by=lower)
            for hand, *amount in (("wheel", 1, 3), ("wheel", -1, 3), ("pad", 15, 10), ("pad", -15, 10)):
                view = self.page("put", id=card)
                self.move(hand, x + view["box"]["left"] + 150, y + view["box"]["top"] + 200, *amount)
                time.sleep(0.6)
                now = self.page("place", id=card)
                # By the card and not by `scrollTop`: the feed corrects that when it measures the rows that come in above.
                rows.append({"lower by": lower, "hand": hand, "up": amount[0] > 0, "moved": round(now["box"]["top"] - view["box"]["top"])})
        self.row("the wheel and a trackpad over a card scroll the feed", all(one["moved"] * (1 if one["up"] else -1) > 0 for one in rows), rows=rows, state=state["phase"])

    def many(self):
        """S-712: thirty cards, a fast scroll there and back."""
        numbers = [self.send(plain_card(f"many-{i}"), heights=(120, 120)) for i in range(30)]
        self.page("until", 40, id=numbers[-1], phase="lives", ms=20000)
        self.page("most", reset=True)
        swept = self.page("sweep", 60, turns=4)
        time.sleep(3)
        self.page("find", 60, id=numbers[15])
        state = self.page("until", 40, id=numbers[15], phase="lives", ms=20000)
        most = self.page("most")
        self.row("S-712 thirty cards: never more than six at once", 1 <= most <= 6 and state["came"], most=most, swept=swept, state=state["phase"])

    def outline_edges(self, path, wx, wy, box, screen):
        """Check that the card's outline is rendered distinctly on all four sides in the real screenshot."""
        first_w, first_h, _, _ = png_pixels(path, max_y=0)
        scale = first_w / screen["width"]
        x0, y0 = (wx + box["left"]) * scale, (wy + box["top"]) * scale
        x1, y1 = (wx + box["left"] + box["width"]) * scale, (wy + box["top"] + box["height"]) * scale
        pad = max(1, round(scale))
        png_w, _, bpp, rows = png_pixels(path, max_y=int(y1) + pad * 2 + 4)

        def luma(x, y):
            row = rows[y]
            i = x * bpp
            return (row[i] + row[i + 1] + row[i + 2]) / 3

        inside_pts = [luma(int(x0 + (x1 - x0) * fx), int(y0 + (y1 - y0) * fy)) for fx in (0.25, 0.5, 0.75) for fy in (0.25, 0.5, 0.75)]
        inside = sorted(inside_pts)[len(inside_pts) // 2]

        def check_line(candidates, samples, horizontal):
            best = {"seen": False, "hits": 0.0, "luma": round(inside, 1), "at": None}
            for pos in candidates:
                vals = [luma(s, pos) if horizontal else luma(pos, s) for s in samples]
                hits = sum(1 for v in vals if v <= inside - 25) / len(vals)
                med = sorted(vals)[len(vals) // 2]
                if hits > best["hits"] or (hits == best["hits"] and med < best["luma"]):
                    best = {"seen": inside >= 240 and hits >= 0.9, "hits": round(hits, 2), "luma": round(med, 1), "at": pos}
            return best

        xs = [int(x0 + (x1 - x0) * (0.2 + 0.6 * i / 39)) for i in range(40)]
        ys = [int(y0 + (y1 - y0) * (0.2 + 0.6 * i / 39)) for i in range(40)]
        return {
            "scale": round(scale, 2), "inside": round(inside, 1),
            "top": check_line(range(max(0, int(y0) - pad), min(len(rows), int(y0) + pad * 2 + 1)), xs, True),
            "bottom": check_line(range(max(0, int(y1) - pad * 2 - 1), min(len(rows), int(y1) + pad + 1)), xs, True),
            "left": check_line(range(max(0, int(x0) - pad), min(png_w, int(x0) + pad * 2 + 1)), ys, False),
            "right": check_line(range(max(0, int(x1) - pad * 2 - 1), min(png_w, int(x1) + pad + 1)), ys, False),
        }

    def width(self):
        """JOY-11061: in the default feed (52rem, 720 of room), the card is 720 wide, fully visible, outlined on all four sides, with no sideways scroll."""
        name = "JOY-11061 default feed: 720 wide, fully visible, outline on all four sides, no sideways scroll"
        # By the page and not by macOS's tree of the window: WebKit builds the page's part of it only when somebody asks, so the
        # first look after a start may see the window's frame alone (5 elements of 443), and this was the first look.
        sidebar = self.page("sidebar", open=False)
        try:
            if not sidebar["came"]:
                self.row(f"{name}: NOT MEASURED, the stand could not put the sidebar away", False, sidebar=sidebar)
                return
            run, since = self.tag("width"), time.time()
            code = (
                f"const report = () => parent.postMessage({{ stand: {json.dumps(run)}, inner: innerWidth, "
                f"scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth }}, '*');"
                "addEventListener('resize', report); setTimeout(report, 200); report();"
            )
            html = page_of(code, '<div style="height:200px;background:#fff"></div>')
            html = html.replace("<title>", "<style>html,body{background:#fff}</style><title>", 1)
            number, state = self.lives(html, heights=(400, 200))
            self.page("put", id=number, part=0.2)
            room = self.page("room", id=number, width=720)
            if room is None or round(room) != 720:
                self.row(f"{name}: NOT MEASURED, the sidebar is away and the room is {room}, not 720", False, sidebar=sidebar, room=room, state=state)
                return
            time.sleep(0.8)
            info = self.page("width", id=number)
            said = [m for _, m in self.page.find("said", since, stand=run) if "inner" in m]
            inner = said[-1] if said else None
            wx, wy = self.corner()
            self.shot("card-720-default")
            edges = self.outline_edges(self.out / "card-720-default.png", wx, wy, info["box"], info["screen"]) if not info.get("missing") else None
            box, frame, clip, feed = info.get("box"), info.get("frame"), info.get("clip"), info.get("feed")
            visible = bool(frame and clip and frame["left"] >= clip["left"] - 0.5 and frame["left"] + frame["width"] <= clip["right"] + 0.5
                           and frame["top"] >= clip["top"] - 0.5 and frame["top"] + frame["height"] <= clip["bottom"] + 0.5)
            no_scroll = bool(feed and feed["scrollWidth"] <= feed["clientWidth"] and feed["moved"] == 0
                             and info["row"]["scrollWidth"] <= info["row"]["width"]
                             and inner and inner["scrollW"] <= inner["clientW"])
            outlined = bool(edges and all(edges[side]["seen"] for side in ("top", "bottom", "left", "right"))
                            and "solid" in (info.get("outline") or "") and info.get("outlineOffset") == "-1px")
            fine = (state["came"] and info.get("setting") != "wide"
                    and round(info.get("room", 0)) == 720
                    and round(box["width"]) == 720 and round(frame["width"]) == 720
                    and inner and inner["inner"] == 720
                    and visible and no_scroll and outlined)
            self.row(name, fine,
                     sidebar=sidebar, setting=info.get("setting"), room=info.get("room"), box=box, frame=frame,
                     clip=clip, feed=feed, row_box=info.get("row"), inner=inner,
                     outline=info.get("outline"), outline_offset=info.get("outlineOffset"), edges=edges)
        finally:
            self.page("sidebar", open=True)

    def fewer(self):
        """The window of these machines shows fewer than six, so the limit itself is seen at work as one of two."""
        self.open_bare("two")
        started = self.page("hot", code=self.plugin_now().replace("LIVE_MAX = 6", "LIVE_MAX = 2"))
        numbers = [self.send(plain_card(f"few-{i}"), heights=(120, 120)) for i in range(8)]
        self.page("until", 40, id=numbers[0], phase="lives", ms=20000)
        self.page("sweep", 60, turns=2)
        time.sleep(2)
        most = self.page("most")
        self.row("S-712 a limit of two: never more than two", started == {"started": True} and most == 2, started=started, most=most)
        self.shut()

    def page_off(self):
        """S-715: with an empty list every card is its picture."""
        if self.hot:
            return
        self.open("nobody")
        self.page("nobody", on=True)
        self.shut()
        self.open("empty-list")
        number = self.send(plain_card(self.tag("nobody")))
        state = self.page("until", 30, id=number, phase="picture", ms=8000)
        self.page("nobody", on=False)
        self.row("S-715 an empty list: a picture", state["came"] and not state["frame"], state=state)
        self.shut()

    # The watchdog

    def web(self):
        """The processes of the app's page. Programs of macOS have such too: the notice of a system update opens two for half a
        minute, now and then. Whose one is macOS knows: what this process starts has the same one to answer for it."""
        whose = ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid
        found = map(int, sh("pgrep", "-U", os.getuid(), "-f", "com.apple.WebKit.WebContent", check=False).stdout.split())
        return {pid for pid in found if whose(pid) == whose(os.getpid())}

    def mine(self):
        """The same, of the app that runs now, and there has to be one."""
        pids = self.web() - self.others
        if not pids:
            raise Failed("no process of the page is found")
        return pids

    def files(self):
        """What the watchdog's file on the disk says: sums, or None while there is no file."""
        found = sh("find", self.home / "Library/WebKit", "-type", "f", "-size", "65536c", check=False).stdout.split("\n")
        texts = [Path(one).read_text(errors="replace") for one in found if one]
        texts = [text for text in texts if not re.sub(r"[0-9a-f ]", "", text)]
        return sorted({one for text in texts for one in re.findall(r"[0-9a-f]{64}", text)}) if texts else None

    def kill(self):
        """As Force Quit does. The page's process follows by itself, and is not left to burn the machine."""
        pids = self.web() - self.others
        self.process.send_signal(signal.SIGKILL)
        self.process.wait(20)
        began = time.time()
        while time.time() - began < 60 and pids & self.web():
            time.sleep(0.2)
        left = pids & self.web()
        for pid in left:
            sh("kill", "-9", pid, check=False)
        return {"page's process gone after, s": None if left else round(time.time() - began, 1)}

    def reborn(self):
        """S-710: the page's process dies, by the system's hand here. The cards that ran wait for the next start of the app."""
        number, _ = self.lives(plain_card(self.tag("reborn")))
        since = time.time()
        self.page("reload")
        self.into("reload", since)
        again = self.page("until", 30, id=number, phase="lives", ms=20000)
        self.row("S-710 the page loaded anew: the card lives again", again["came"], state=again)
        since, pids = time.time(), self.web() - self.before
        for pid in pids:
            sh("kill", "-9", pid)
        self.into("reborn", since)
        state = self.page("until", 30, id=number, phase="picture", ms=8000)
        _, fresh = self.lives(plain_card(self.tag("fresh")))
        self.row("S-710 the page's process died: the app stays, the card is a picture, another lives", pids and self.process.poll() is None and state["came"] and not state["frame"] and fresh["came"],
                 processes=len(pids), app=self.process.poll() is None, state=state, fresh=fresh["phase"])
        self.shut()
        self.open("after-reborn")
        state = self.page("until", 30, id=number, phase="lives", ms=20000)
        self.row("S-710 and after a new start of the app it lives again", state["came"] and self.files() == [], state=state, file=self.files())

    def crowd(self):
        """Eight cards more, one under another: whatever ran before them has to give its place up."""
        for i in range(8):
            self.send(plain_card(self.tag("crowd")), heights=(120, 120))
            time.sleep(0.8)

    def breathless(self):
        """S-710: a page that is stuck by pieces. Nobody can tell a hostile card from a slow Mac then, so nothing is written:
        the cards of that minute are pictures until the next start of the app. Silence that ends is written, and seen at once."""
        honest, _ = self.lives(plain_card(self.tag("honest")))
        its = self.sum
        self.page("drag", ms=45_000, part=1400)
        time.sleep(48)
        self.row("S-710 a slow page and no hostile card: nothing written", self.files() == [], file=self.files(), phase=self.page("state", id=honest)["phase"])
        rests = run = self.tag("rests")
        since = time.time()
        hostile_one = self.send(page_of(hostile(run, "live") + "\nsetTimeout(function again() { for (const from = Date.now(); Date.now() - from < 4400;); say({ round: true }); setTimeout(again, 1); }, 500);"))
        self.page.wait("said", since, 20, has="lives", stand=run)
        began = time.time()
        state = self.page("until", 50, id=hostile_one, phase="picture", ms=45_000)
        took, asked = time.time() - began, time.time()
        self.page("facts")
        answer = time.time() - asked
        self.row("S-710 a loop that rests for 1 ms every 4.4 s: a picture within 30 s, the app answers, nothing written", state["came"] and took <= 30 and answer < 1 and self.files() == [],
                 took=round(took, 1), answer=round(answer, 2), file=self.files(), state=state)
        fresh, _ = self.lives(plain_card(self.tag("fresh")))
        time.sleep(8)
        phase = self.page("state", id=fresh)["phase"]
        self.row("S-710 a card that came after it lives", phase == "lives" and self.files() == [], phase=phase, file=self.files())
        since = time.time()
        self.page("reload")
        self.into("reload", since)
        state = self.page("until", 30, id=hostile_one, phase="picture", ms=15_000)
        time.sleep(1)
        state = self.page("state", id=hostile_one)
        self.row("S-710 the page loaded anew: the card that looped is still a picture", state["picture"] and not state["phase"], state=state)
        run, since = self.tag("returns"), time.time()
        returned = self.send(page_of(hostile(run, "live") + "\nsetTimeout(() => { for (const from = Date.now(); Date.now() - from < 6000;); say({ returned: true }); }, 1000);"))
        mine = self.sum
        back = self.page.wait("said", since, 30, has="returned", stand=run)
        state = self.page("until", 30, id=returned, phase="picture", ms=10_000)
        later = round(time.time() - back[0], 1) if back else None
        self.row("S-710 a loop of 6 s that ends: written, and a picture as soon as it ends", back and state["came"] and later < 2 and mine in (self.files() or []), later=later, written=mine in (self.files() or []), state=state)
        self.shut()
        since = time.time()
        self.open("after-breathless")
        # It loops again, and takes along the cards that stand beside it: the honest one gets its turn in a start without it.
        # It says itself that it runs, for it may be over before the stuck page gets to a question about it; and at every round,
        # for the built plugin starts with the app, and the card may speak before the stand hears.
        again = self.page.wait("said", since, 40, has="round", stand=rests)
        over = self.page("until", 50, id=hostile_one, phase="picture", ms=45_000)
        self.row("S-710 after a new start of the app the one that looped by pieces runs again, and is stopped again", again and over["came"], ran=bool(again), stopped=over["came"],
                 rounds=sum("round" in one for _, one in self.page.find("said", since, stand=rests)), first_word=bool(self.page.wait("said", since, 0, has="lives", stand=rests)), file=len(self.files() or []))
        self.post(SECRET, 5, [["e", hostile_one]], "")
        # The app must have heard of it before it ends, or the next start may show the message once more.
        since = time.time()
        left = self.wait(20, lambda: not self.page("state", id=hostile_one)["shown"])
        after = round(time.time() - since, 1)
        self.shut()
        self.open("after-the-loop")
        self.page("find", 60, id=honest)
        well = self.page("until", 40, id=honest, phase="lives", ms=30_000)
        self.row("S-710 the honest card that was stopped beside it lives after a new start", left and well["came"], state=well, written=its in (self.files() or []),
                 the_other_left_after=after if left else None, the_other_is_back=self.page("state", id=hostile_one)["shown"])
        self.page("fill", on=True)
        full, _ = self.lives(plain_card(self.tag("full")))
        mine = self.sum
        time.sleep(7)
        phase = self.page("state", id=full)["phase"]
        self.page("fill", on=False)
        self.row("S-710 the window's storage is full: a card lives and is not written", phase == "lives" and mine not in (self.files() or []), phase=phase, written=mine in (self.files() or []))

    def hang(self, name, code, touch=None, seconds=30, bare=False):
        """A card that never yields: written down while the app is stuck, a picture after kill -9 and a new start."""
        run = self.tag(name)
        neighbour = plain_card(f"neighbour-{run}")
        self.lives(neighbour)
        # A bare one lets its error be heard; the code of attacks.js keeps errors to itself.
        html = page_of((f"parent.postMessage({{ stand: {json.dumps(run)}, lives: true }}, '*');" if bare else hostile(run, "live")) + f"\n{code}")
        since = time.time()
        number = self.send(html)
        mine = self.sum
        self.page.wait("said", since, 4, has="lives", stand=run)
        if touch:
            time.sleep(2)
            touch(number, run)
        began = time.time()
        # The page is stuck when its beats stop; the watchdog writes about five seconds later.
        while time.time() - began < seconds and mine not in (self.files() or []):
            time.sleep(0.25)
        beats = [t for t, _ in self.page.find("beat", since)]
        written = mine in (self.files() or [])
        silent = round(time.time() - beats[-1], 1) if beats else None
        ended = self.kill()
        if not written:
            self.post(SECRET, 5, [["e", number]], "")  # or it would stop the app again, and the rows after this one
        self.open(f"after-{name}")
        self.page("until", 30, id=number, phase="picture", ms=10000)
        time.sleep(1)
        state = self.page("state", id=number)
        fresh = self.lives(plain_card(f"fresh-{run}"))[1]
        self.row(f"S-710 {name}: written down, then a picture, and the app works", written and state["picture"] and not state["phase"] and fresh["came"],
                 written=written, seconds_of_silence=silent, state=state, fresh=fresh["phase"], **ended)

    def watchdog(self):
        self.others = self.web()
        self.open("watchdog")
        number, state = self.lives(plain_card())
        if not self.row("a card of the bot lives", state["came"], state=state):
            raise Failed("no card lives")
        self.quiet(number)
        self.shut()
        self.open("loops")

        def key(number, run):
            x, y = self.corner()
            box, since = self.page("until", 20, id=number, phase="lives")["box"], time.time()
            self.move("click", x + box["left"] + 100, y + box["top"] + 60)
            if not self.page.wait("said", since, 5, has="pressed", stand=run):
                self.shot("the-press-did-not-reach-the-card")
            self.move("key")

        self.reborn()
        number, _ = self.lives(plain_card(self.tag("first")))
        self.crowd()
        state = self.page("state", id=number)
        self.row("S-712 a card off the screen gives its place up, and its row is still in the page", state["phase"] == "waits", state=state)
        self.guarded()
        self.breathless()
        self.hang("a loop at once", "for (;;);")
        self.hang("a loop from a timer at the 10th second", "setTimeout(() => { for (;;); }, 10000);")
        self.hang("a loop from a key", 'addEventListener("pointerdown", () => say({ pressed: true })); make("input", { style: "width:100%;height:80px" }); addEventListener("keydown", () => { for (;;); });', key)
        self.hang("a loop from a change of theme", "setTimeout(() => new MutationObserver(() => { for (;;); }).observe(document.head, { subtree: true, childList: true, characterData: true }), 1000);",
                  lambda *_: self.page("dark"))
        last = 'addEventListener("pagehide", () => { for (;;); });'
        self.hang("a loop from the end of its frame, after an error", f"{last} setTimeout(() => {{ throw 1; }}, 1500);", bare=True)
        self.hang("a loop from the end of its frame, for another card", last, lambda *_: self.crowd())
        self.shut()
        self.refused()

    def empty(self, name, number, **facts):
        state = self.page("state", id=number)
        self.row(f"S-710 {name}: nothing written, the card lives", self.files() == [] and state["phase"] == "lives", file=self.files(), phase=state["phase"], **facts)

    def quiet(self, number):
        """What must not look like a loop."""
        self.row("S-710 the file is there before it is needed, and empty", self.files() == [], file=self.files())
        failing, _ = self.lives(page_of("setTimeout(() => { throw 1; }, 1000);"))
        state = self.page("until", 20, id=failing, phase="picture", ms=8000)
        time.sleep(7)
        self.row("S-710 an ordinary error: a picture, nothing written", state["came"] and self.files() == [], file=self.files(), state=state)
        self.page("until", 20, id=number, phase="lives")
        self.page("busy", ms=3000)
        time.sleep(8)
        self.empty("the page busy for 3 s", number)
        hide = lambda shown: sh("osascript", "-e", f'tell application "System Events" to set visible of (first process whose unix id is {self.process.pid}) to {shown}')  # noqa: E731
        since = time.time()
        hide("false")
        time.sleep(60)
        hide("true")
        self.front()
        time.sleep(2)
        beats = [t for t, m in self.page.find("beat", since) if m["hidden"]]
        self.empty("the window hidden for a minute", number, beats_while_hidden=len(beats), longest_between=round(max((b - a for a, b in zip(beats, beats[1:])), default=0), 1))
        pids = self.mine()
        for pid in pids:
            sh("kill", "-STOP", pid)
        time.sleep(20)
        for pid in pids:
            sh("kill", "-CONT", pid)
        time.sleep(7)
        self.empty("the page's process asleep for 20 s", number, processes=len(pids))
        for turn in (1, 2):
            x, y = self.corner()
            box = self.page("until", 20, id=number, phase="lives")["box"]
            self.move("move", x + box["left"] + 60, y + box["top"] + 60)
            asked = time.time()
            self.move("quit")
            gone = self.wait(20, lambda: self.process.poll() is not None)
            took = round(time.time() - asked, 1)
            self.shut()
            written = self.files()
            self.open(f"after-quit-{turn}")
            state = self.page("until", 30, id=number, phase="lives", ms=20000)
            self.row(f"S-710 Cmd+Q over a card, time {turn}: nothing written, the card lives again", gone and written == [] and state["came"], quit_after=took if gone else None, file=written, phase=state["phase"])

    def guarded(self):
        """S-718: a card with an endless loop that went through the bridge stops itself."""
        since = time.time()
        number, state = self.lives((HERE / "loop.html").read_text())
        gone = self.page("until", 30, id=number, phase="picture", ms=12000)
        beats = [t for t, _ in self.page.find("beat", since)]
        gap = max(b - a for a, b in zip(beats, beats[1:]))
        self.row("S-718 a loop with the bridge's checks in it: a picture in 1 to 1.5 s, nothing written", state["came"] and gone["came"] and 0.9 <= gap <= 1.8 and self.files() == [],
                 stuck_for=round(gap, 2), file=self.files(), state=gone)

    def refused(self):
        """The watchdog without its file: every card stays a picture, and the app says why."""
        folder = [Path(one) for one in sh("find", self.home / "Library/WebKit", "-type", "d", "-name", "FileSystem", check=False).stdout.split("\n") if one]
        for one in folder:
            sh("chmod", "-R", "000", one, check=False)
        try:
            self.open_bare("no-file")
            started = self.page("hot", code=self.plugin_now())
            number = self.send(plain_card(self.tag("no-file")))
            state = self.page("until", 30, id=number, phase="picture", ms=8000)
            self.row("S-710 the store refuses: the plugin says so and cards stay pictures", folder and "no watchdog: its file" in started.get("refused", "") and state["came"] and not state["frame"], said=started, state=state)
            self.shut()
        finally:
            for one in folder:
                sh("chmod", "-R", "u+rwX", one, check=False)
        self.open_bare("held")
        first = self.page("hot", code=self.plugin_now())
        second = self.page("hot", code=self.plugin_now())
        self.row("S-710 the file held by another: the second does not start", first == {"started": True} and "no watchdog: its file" in second.get("refused", ""), first=first, second=second)
        self.shut()

    def bare(self):
        """From the next start on the built plugin is off: two of them would want one file of the watchdog."""
        hot, self.hot = self.hot, False
        try:
            self.open("bare")
            self.page("nobody", on=True)
            time.sleep(1)
            self.shut()
        finally:
            self.hot = hot

    def open_bare(self, label):
        """The app with the built plugin off, so that the stand starts it by itself."""
        self.bare()
        hot, self.hot = self.hot, False
        try:
            self.open(label)
        finally:
            self.hot = hot

    # The run

    def all(self):
        self.prepare()
        try:
            if self.hot:
                self.bare()
            getattr(self, self.mode)()
        finally:
            if self.process and self.process.poll() is None:
                self.shot("last")
                self.process.kill()
            text = json.dumps(self.rows, indent=1, ensure_ascii=False)
            (self.out / "rows.json").write_text(text + "\n")
            if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
                with open(summary, "a") as out:
                    out.write("\n".join(f"- {'held' if one['holds'] else '**FAILED**'}: {one['row']}" for one in self.rows) + "\n")
        failed = [one["row"] for one in self.rows if not one["holds"]]
        if failed or not self.rows:
            raise Failed(f"{len(failed)} of {len(self.rows)} rows do not hold: " + "; ".join(failed))
        print(f"all {len(self.rows)} rows hold")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("attacks", "links", "guards", "feed", "watchdog"))
    for name in ("app", "relay", "cli", "s3", "out"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--hot", action="store_true", help="run the plugin of this checkout, not the one built into the app")
    args = parser.parse_args()
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        print("stand.py runs only on a throwaway GitHub machine", file=sys.stderr)
        return 2
    stand = Stand(args)
    try:
        stand.all()
    except (Failed, subprocess.SubprocessError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    finally:
        stand.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
