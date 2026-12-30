#!/usr/bin/env python3
"""Put our Mac layer on the pinned upstream source and check the result.

Standard library only. The layer is mac/: layer.json lists what we change, the
patches hold our differences in upstream's code, files/ holds whole files.
"""
import argparse
import base64
import binascii
import hashlib
import json
import plistlib
import re
import shutil
import sys
from pathlib import Path

from layer import Refused, fetch, git

ROOT = Path(__file__).resolve().parent.parent
TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
# The only rights NomadHub is signed with. disable-library-validation above all
# must not come back: with it a planted library would run beside the key.
RIGHTS = {"com.apple.security.device.audio-input", "com.apple.security.device.camera"}
ARM64 = (0xFEEDFACF).to_bytes(4, "little") + (0x0100000C).to_bytes(4, "little")
UPSTREAM_FEEDS = b"github.com/block/buzz-app/releases/download"
# Whose cards run (JOY-10313). A bundler keeps the name of a field, so the list is found by it in the built pages too.
BOTS = re.compile(r"nomadCardBots[\"'`]?\s*:\s*(?:\[([^\]]*)\])?")
# What test/cards/dress.py adds: the public key of its bot, which anybody can sign for, its plugin, address and switches.
STAND = ("0ab5a3e427ffb8cf5c94a7c5fb60d954691752ea04fc69fd90405301ecf46740", "nomadhouse.stand",
         "stand.nomadhub.test", "stand-no-bots")
STAND_SWITCH = "CARDS_WITHOUT"


def load(layer):
    spec = json.loads((layer / "layer.json").read_text())
    ours = [*spec["replace"], *spec["pictures"], *spec["new"]]
    listed = {"layer.json", "upstream.json", "updater.pub", "risk.txt", "hosts.txt", *spec["patches"]}
    listed |= {f"files/{name}" for name in ours}
    present = {
        path.relative_to(layer).as_posix()
        for path in layer.rglob("*")
        if path.is_symlink() or not path.is_dir()
    }
    problems = [f"{layer.name}/{name}: not listed in layer.json" for name in sorted(present - listed)]
    problems += [f"{layer.name}/{name}: listed but missing" for name in sorted(listed - present)]
    problems += [f"{layer.name}/{name}: must not be a link" for name in sorted(present) if (layer / name).is_symlink()]
    if problems:
        raise Refused("\n".join(problems))
    return spec


def public_key(layer):
    """The minisign public key our builds trust updates from, as one line."""
    refused = Refused("updater.pub: not a whole minisign public key on one line")
    try:
        lines = (layer / "updater.pub").read_text().splitlines()
        if len(lines) != 1:
            raise refused
        comment, encoded = base64.b64decode(lines[0], validate=True).decode().splitlines()
        key = base64.b64decode(encoded, validate=True)
    except (OSError, UnicodeDecodeError, binascii.Error, ValueError):
        raise refused from None
    name = re.fullmatch(r"untrusted comment: minisign public key: ([0-9A-F]{1,16})", comment)
    # "Ed", eight bytes of key id (the comment shows them as a number), then the key.
    if not name or len(key) != 42 or key[:2] != b"Ed" or int(name[1], 16) != int.from_bytes(key[2:10], "little"):
        raise refused
    return lines[0], name[1]


def read_pin(path):
    pin = json.loads(path.read_text())
    if not re.fullmatch(r"[0-9a-f]{40}", pin["commit"]):
        raise Refused(f"{path.name}: commit must be a full SHA")
    if not TAG.fullmatch(pin["tag"]):
        raise Refused(f"{path.name}: tag {pin['tag']!r} is not vX.Y.Z")
    if pin["repository"].startswith("-"):
        raise Refused(f"{path.name}: bad repository")
    return pin


def version(layer):
    """X.Y.(Z×100+n): grows with each of our releases and each of upstream's."""
    major, minor, patch = map(int, TAG.fullmatch(read_pin(layer / "upstream.json")["tag"]).groups())
    ours = load(layer)["release"]
    if not 1 <= ours <= 99:
        raise Refused("layer.json: release must be 1 to 99")
    return f"{major}.{minor}.{patch * 100 + ours}"


def patched_files(patch):
    return re.findall(r"^\+\+\+ b/(.+)$", patch.read_text(), re.M)


def patch_fits(tree, patch, reverse=False):
    arguments = ["apply", "--check", *(["--reverse"] if reverse else []), str(patch)]
    try:
        git(tree, *arguments)
    except Refused as error:
        return str(error)
    return None


def patch_apply(tree, patch):
    git(tree, "apply", str(patch))
    # git skips, without failing, files outside the repository folder it finds.
    if problem := patch_fits(tree, patch, reverse=True):
        raise Refused(f"{patch.name}: did not apply ({problem})")


def apply(tree, layer, tests_only=False):
    """Check every change first and write only when all of them fit.

    The first patch adds our tests; the build runs them before the rest of the
    layer to see them fail.
    """
    spec = load(layer)
    public_key(layer)
    tree, layer = tree.resolve(), layer.resolve()
    problems = []

    def target(name):
        path = tree / name
        # Upstream must not be able to redirect a write through a link.
        if path.resolve() != path:
            problems.append(f"{name}: is reached through a link")
            return None
        return path

    pending = []
    for index, patch in enumerate(layer / name for name in spec["patches"]):
        if tests_only and index:
            break
        if not all(target(name) for name in patched_files(patch)):
            continue
        if index == 0 and not patch_fits(tree, patch, reverse=True):
            continue
        if problem := patch_fits(tree, patch):
            problems.append(f"{patch.name} no longer fits upstream: {problem}")
        else:
            pending.append(patch)

    if not tests_only:
        for name, digest in spec["replace"].items():
            path = target(name)
            if path is None:
                continue
            if not path.is_file():
                problems.append(f"{name}: no such file upstream")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                problems.append(f"{name}: upstream changed this file, which we replace whole")
        for name in spec["pictures"]:
            path = target(name)
            if path is not None and not path.is_file():
                problems.append(f"{name}: no such file upstream")
        for name in spec["new"]:
            path = target(name)
            if path is not None and (path.exists() or not path.parent.parent.is_dir()):
                problems.append(f"{name}: upstream has this file now, or lost its folder")

    if problems:
        raise Refused("\n".join(problems))

    for patch in pending:
        patch_apply(tree, patch)
    if tests_only:
        print(f"tests applied: {spec['patches'][0]}")
        return
    copied = [*spec["replace"], *spec["pictures"], *spec["new"]]
    for name in copied:
        (tree / name).parent.mkdir(exist_ok=True)
        shutil.copyfile(layer / "files" / name, tree / name)
    print(f"layer applied: {len(copied)} files, {len(spec['patches'])} patches")


def build_env(layer):
    spec = load(layer)
    updates = spec["updates"]
    channels = updates["channels"]
    default = next(c["endpoint"] for c in channels if c["id"] == updates["default"])
    return {
        **spec["build_env"],
        "BUZZ_UPDATER_PUBLIC_KEY": public_key(layer)[0],
        "BUZZ_UPDATER_ENDPOINT": default,
        "BUZZ_UPDATER_CHANNELS": json.dumps(channels, ensure_ascii=False, separators=(",", ":")),
    }


def our_policy(spec):
    """The lines of the content policy that are ours, by name."""
    return {name: f"{name} {' '.join(sources)}" for name, sources in spec["csp"].items() if name != "upstream"}


def content_policy(tree, spec):
    """Upstream's content policy with our picture sources, for a message must not make the app fetch from a host its
    author chose, and with no page of the network in a frame: a live card could speak to it. A changed upstream line
    stops the build, so a new version cannot widen the policy unseen."""
    theirs = json.loads((tree / "src-tauri/tauri.conf.json").read_text())["app"]["security"]["csp"]
    if theirs != spec["csp"]["upstream"]:
        raise Refused("src-tauri/tauri.conf.json: upstream changed its content policy; read it, then update mac/layer.json")
    ours = our_policy(spec)
    return "; ".join(ours.get(part.split(" ")[0], part) for part in theirs.split("; "))


def config(tree, layer):
    """What `tauri build --config` adds to upstream's own settings."""
    spec = load(layer)
    app = spec["app"]
    env = build_env(layer)
    windows = json.loads((tree / "src-tauri/tauri.macos.conf.json").read_text())["app"]["windows"]
    return {
        "productName": app["name"],
        "version": version(layer),
        "identifier": app["identifier"],
        "app": {
            "windows": [dict(window, title=app["name"]) for window in windows],
            "security": {"csp": content_policy(tree, spec)},
        },
        "bundle": {"createUpdaterArtifacts": False},
        "plugins": {
            "updater": {
                "pubkey": env["BUZZ_UPDATER_PUBLIC_KEY"],
                "endpoints": [env["BUZZ_UPDATER_ENDPOINT"]],
                # On from the first release: turned on later, it would refuse every earlier one.
                "requireSignedVersion": True,
            }
        },
    }


def check_rights(path):
    with path.open("rb") as handle:
        rights = plistlib.load(handle)
    if rights != dict.fromkeys(RIGHTS, True):
        other = sorted(set(rights) - RIGHTS) or sorted(rights)
        raise Refused(f"{path.name}: only the microphone and camera rights are allowed, found {', '.join(other)}")


def check_locks(tree):
    """After the build: nothing was resolved that upstream's lock files do not name."""
    locks = ["*.lock", "*-lock.yaml", "*-lock.json"]
    changed = git(tree, "diff", "--name-only", "HEAD", "--", *locks).splitlines()
    new = git(tree, "ls-files", "--others", "--exclude-standard", "--", *locks).splitlines()
    problems = [f"{name}: changed during the build" for name in changed]
    problems += [f"{name}: a lock file upstream does not have" for name in new]
    if problems:
        raise Refused("\n".join(problems))
    print("lock files: unchanged")


def bots(text):
    """The keys of the one list of bots in this code, or None when there is not exactly one, written out."""
    found = [match[1] for match in BOTS.finditer(text)]
    if len(found) != 1 or found[0] is None:
        return None
    keys = [key.strip() for key in found[0].split(",") if key.strip()]
    if not all(re.fullmatch(r"([\"'`])[0-9a-f]{64}\1", key) for key in keys):
        return None
    return [key[1:-1] for key in keys]


def bots_problems(text):
    """What is wrong with bots.js itself: the list alone, each key once, none that anybody can sign for."""
    code = "\n".join(line for line in text.splitlines() if not line.startswith("//")).strip()
    keys = bots(code)
    if keys is None or not re.fullmatch(r"export default \{ nomadCardBots: \[[^\]]*\] \};", code):
        return ["bots.js: more or less than a list of keys, each 64 lowercase hex digits"]
    problems = ["bots.js: a key twice"] if len(set(keys)) != len(keys) else []
    return problems + (["bots.js: the key of the stand"] if STAND[0] in keys else [])


def check_app(app, dist, layer):
    """After the build: the app carries our name, numbers, addresses and helpers."""
    spec = load(layer)
    want = spec["app"]
    env = build_env(layer)
    try:
        with (app / "Contents/Info.plist").open("rb") as handle:
            info = plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException):
        raise Refused(f"{app}: no app here, or its Info.plist cannot be read") from None

    problems = []
    for key, value in {
        "CFBundleIdentifier": want["identifier"],
        "CFBundleName": want["name"],
        "CFBundleShortVersionString": version(layer),
        "CFBundleVersion": version(layer),
    }.items():
        if info.get(key) != value:
            problems.append(f"{app.name}: {key} is {info.get(key)!r}, expected {value!r}")
    for key in ("NSMicrophoneUsageDescription", "NSCameraUsageDescription"):
        if not str(info.get(key, "")).startswith(want["name"] + " "):
            problems.append(f"{app.name}: {key} does not name {want['name']}")

    tools = app / "Contents/Resources/bin"
    found = sorted(path.name for path in tools.glob("*") if path.name != ".gitkeep")
    if found != sorted(want["tools"]):
        problems.append(f"{app.name}: helpers are {found}, expected {sorted(want['tools'])}")
    main = app / "Contents/MacOS" / str(info.get("CFBundleExecutable", want["name"]))
    for path in [main, *(tools / name for name in want["tools"])]:
        if not path.is_file() or path.read_bytes()[:8] != ARM64:
            problems.append(f"{path.name}: not an Apple Silicon program")

    code = main.read_bytes() if main.is_file() else b""
    relay = json.loads(env["BUZZ_BUILD_RELAY_POLICY"])["pinned"]
    for label, value in {
        "update address": env["BUZZ_UPDATER_ENDPOINT"],
        "update key": env["BUZZ_UPDATER_PUBLIC_KEY"],
        "server": relay,
        **{f"{name} policy": line for name, line in our_policy(spec).items()},
    }.items():
        if value.encode() not in code:
            problems.append(f"{main.name}: our {label} is not compiled in")
    if UPSTREAM_FEEDS in code:
        problems.append(f"{main.name}: upstream's update address is compiled in")
    ids = [entry["manifest"]["id"] for entry in json.loads((layer / "files/src/bundled/org.json").read_text())]
    pages = [path.read_bytes() for path in dist.rglob("*") if path.is_file()]
    problems += [f"{dist.name}: {name} is not in the built pages" for name in ids if not any(name.encode() in page for page in pages)]
    listed = (layer / "files/src/bundled/nomad-card/bots.js").read_text()
    problems += bots_problems(listed)
    built = bots("\n".join(path.read_text(errors="replace") for path in sorted(dist.rglob("*.js"))))
    if built is None:
        problems.append(f"{dist.name}: no single list of bots in the built pages")
    elif built != bots(listed):
        problems.append(f"{dist.name}: the bots are {built}, bots.js has {bots(listed)}")
    problems += [f"{dist.name}: {word} of the stand is in the built pages" for word in STAND if any(word.encode() in page for page in pages)]
    if STAND_SWITCH.encode() in code:
        problems.append(f"{main.name}: {STAND_SWITCH} of the stand is compiled in")
    if problems:
        raise Refused("\n".join(problems))
    print(f"app: {want['identifier']} {version(layer)}, helpers {', '.join(found)}")


def check_skips(report, listed):
    """Every skipped test still exists and was skipped: a stale name could hide a new failure."""
    names = [line for line in listed.read_text().splitlines() if line and not line.startswith("#")]
    found = {
        test["fullName"].strip(): test["status"]
        for file in json.loads(report.read_text())["testResults"]
        for test in file["assertionResults"]
    }
    problems = [f"{listed.name}: no test has this name any more: {name}" for name in names if name not in found]
    problems += [f"{listed.name}: listed, but it ran: {name}" for name in names if found.get(name) in ("passed", "failed")]
    if problems:
        raise Refused("\n".join(problems))
    print(f"skipped tests: all {len(names)} still exist")


def build_info(layer, commit):
    return {
        "app": load(layer)["app"]["identifier"],
        "version": version(layer),
        "upstream": read_pin(layer / "upstream.json")["commit"],
        "layer": commit,
        "update_key_id": public_key(layer)[1],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, arguments in {
        "fetch": ["dest"],
        "version": [],
        "env": [],
        "config": ["tree"],
        "apply-tests": ["tree"],
        "apply": ["tree"],
        "check-locks": ["tree"],
        "check-rights": ["plist"],
        "check-app": ["app", "dist"],
        "check-skips": ["report", "listed"],
        "build-info": ["commit"],
    }.items():
        command = commands.add_parser(name)
        for argument in arguments:
            command.add_argument(argument)
        command.add_argument("--layer", type=Path, default=ROOT / "mac")
    args = parser.parse_args()
    layer = args.layer
    try:
        if args.command == "fetch":
            fetch(Path(args.dest), read_pin(layer / "upstream.json"))
        elif args.command == "version":
            print(version(layer))
        elif args.command == "env":
            print("\n".join(f"{key}={value}" for key, value in build_env(layer).items()))
        elif args.command == "config":
            print(json.dumps(config(Path(args.tree), layer), ensure_ascii=False, indent=2))
        elif args.command in ("apply", "apply-tests"):
            apply(Path(args.tree), layer, tests_only=args.command == "apply-tests")
        elif args.command == "check-locks":
            check_locks(Path(args.tree))
        elif args.command == "check-rights":
            check_rights(Path(args.plist))
        elif args.command == "check-app":
            check_app(Path(args.app), Path(args.dist), layer)
        elif args.command == "check-skips":
            check_skips(Path(args.report), Path(args.listed))
        else:
            print(json.dumps(build_info(layer, args.commit), indent=2))
    except Refused as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
