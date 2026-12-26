#!/usr/bin/env python3
"""Count, by script and not by a model, what a person should read in a new upstream version.

It reads two commits with git and runs nothing from either. What it does not recognise asks for a person.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAYERS = {"mac": "mac", "phone": "mobile"}
# Kind of change, by the file's path.
PATHS = {
    "keys and sign-in": r"(?i)credential|keychain|keystore|identity|sign[_-]?out|sign[_-]?in|pairing|auth|login|nsec|secret",
    "updates": r"(?i)updater|update_channel|/updates/|appcast|latest\.json",
    "rights": r"(?i)entitlements[^/]*$|(Info\.plist|AndroidManifest\.xml|\.xcconfig|PrivacyInfo\.xcprivacy)$|"
    r"tauri[^/]*\.conf[^/]*$|/capabilities/",
    "dependencies": r"(^|/)(Cargo\.(toml|lock)|package\.json|pnpm-lock\.yaml|pubspec\.(yaml|lock)|Podfile(\.lock)?|"
    r"Package\.(swift|resolved)|(build|settings)\.gradle(\.kts)?|gradle-wrapper\.properties|verification-metadata\.xml|"
    r"rust-toolchain\.toml)$",
    "build scripts": r"(^|/)(build\.rs|[Jj]ustfile|Makefile|Fastfile|Rakefile|Gemfile|Podfile|Package\.swift|"
    r"Dockerfile|CMakeLists\.txt|gradlew(\.bat)?|\.npmrc|\.pnpmfile\.cjs|pnpm-workspace\.yaml|"
    r"rust-toolchain(\.toml)?|[^/]*\.config\.(js|cjs|mjs|ts|cts|mts)|[^/]*\.podspec)$|"
    r"^(scripts|bin|\.github|hooks|\.cargo|gradle)/|/(scripts|hooks|\.cargo|gradle)/|"
    r"\.(sh|bash|zsh|ps1|gradle|gradle\.kts|gradle\.properties)$",
    "Xcode project": r"\.(pbxproj|xcscheme|xctestplan|xcworkspacedata)$",
    "git attributes": r"(^|/)\.gitattributes$",
}
# Source, text and pictures. A changed file that is none of these and none of the kinds above is unknown.
ORDINARY = (
    r"\.(ts|tsx|js|jsx|mjs|cjs|css|scss|html|rs|swift|kt|java|dart|c|cc|cpp|h|hpp|m|mm|md|mdx|txt|json|jsonl|"
    r"yaml|yml|toml|xml|svg|arb|strings|stringsdict|xcstrings|snap|po|lock|resolved|png|jpg|jpeg|gif|webp|ico|"
    r"icns|ttf|otf|woff|woff2|mp3|wav|mp4|pdf)$|"
    r"(^|/)(LICENSE|NOTICE|README|CHANGELOG|CODEOWNERS|VERSION|\.gitignore|\.editorconfig|\.prettierrc|"
    r"\.prettierignore|\.dockerignore)$"
)
RELAYED = re.compile(r"relayed[-_]?from", re.I)
HOST = re.compile(r"\b(?:https?|wss?)://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)", re.I)
# Ways to open a connection that need no address with a scheme.
NETWORK = re.compile(
    r"NWEndpoint|NWConnection|NWListener|CFStreamCreatePairWith|getStreamsToHost|InetSocketAddress|InternetAddress|"
    r"(?<![A-Za-z0-9_])(?:Secure|Raw|RawSecure|Server|SSL|Datagram|RawDatagram)?Socket(?:\.(?:connect|bind))?\s*\(|"
    r"(?:Tcp|Udp|Unix)(?:Stream|Listener|Socket)::|to_socket_addrs|lookup_host|"
    r"\bnet\.(?:Socket|connect|createConnection)|\bdgram\.|"
    # A host given on its own: URLComponents, a URL builder, an IPv6 address written out.
    r"URLComponents|\.host\s*(?:\(|=(?!=))|"
    r"""["'\[](?:[0-9A-Fa-f]{1,4}:){2,7}:?(?::?[0-9A-Fa-f]{1,4}){0,6}["'\]]|["']::[0-9A-Fa-f]{0,4}["']"""
)
# Where a crate names its build script.
CARGO_BUILD = re.compile(r"^[+-]\s*build\s*=")


def git(tree, *args, fine=(0,)):
    result = subprocess.run(
        ["git", "-C", str(tree), "-c", "core.quotePath=false", "-c", "core.hooksPath=/dev/null",
         "-c", "core.attributesFile=/dev/null", *args],
        capture_output=True,
    )
    if result.returncode not in fine:
        raise SystemExit(f"git {args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout.decode(errors="replace")


def diff(tree, old, new, *args):
    return git(tree, "diff", "--no-renames", "--no-ext-diff", "--no-textconv", *args, old, new, "--")


def scripts_of(tree, blob):
    """The parts of a package.json that run programs; None when it cannot be read."""
    if not blob.strip("0"):
        return {}
    try:
        data = json.loads(git(tree, "cat-file", "blob", blob))
        return {key: data[key] for key in ("scripts", "pnpm", "bin") if key in data}
    except (ValueError, TypeError):
        return None


def assess(tree, old, new, patched=(), listed=()):
    # ":old-mode new-mode old-blob new-blob status", then the name.
    fields = diff(tree, old, new, "--raw", "--no-abbrev", "-z").split("\0")
    entries = [(info.lstrip(":").split(), name) for info, name in zip(fields[::2], fields[1::2])]
    names = [name for _, name in entries]
    found = {}

    def add(kind, name):
        if name not in found.setdefault(kind, []):
            found[kind].append(name)

    for kind, pattern in PATHS.items():
        for name in names:
            if re.search(pattern, name):
                add(kind, name)
    for (before, after, old_blob, new_blob, _), name in entries:
        if {before, after} & {"120000", "160000"} or name.split("/")[-1] == ".gitmodules":
            add("links and submodules", name)
        if after == "100755" or (before, after) == ("100755", "100644"):
            add("file modes", name)
        if name.split("/")[-1] == "package.json":
            was, now = scripts_of(tree, old_blob), scripts_of(tree, new_blob)
            if was is None or now is None or was != now:
                add("build scripts", name)
    for line in diff(tree, old, new, "--numstat", "-z").split("\0"):
        if line.startswith("-\t-\t"):
            add("binary files", line[4:])

    hosts, current, in_hunk = set(), None, False
    # Split on newlines only: other line breaks inside a line must not hide what follows them.
    for line in diff(tree, old, new, "-U0").split("\n"):
        if line.startswith("diff --git "):
            current, in_hunk = None, False
        elif line.startswith("@@"):
            in_hunk = True
        elif not in_hunk:
            if line.startswith(("--- a/", "+++ b/")):
                current = line[6:].rstrip("\t")
        elif line[:1] in ("+", "-"):
            if CARGO_BUILD.search(line) and current and current.split("/")[-1] == "Cargo.toml":
                add("build scripts", current)
            if RELAYED.search(line):
                add("relayed-from", current)
            if line[0] == "+":
                hosts.update(host.lower() for host in HOST.findall(line))
                if NETWORK.search(line):
                    add("network calls without an address", current)
    if hosts:
        # git grep answers 1 for "no match"; anything else is an error and stops the report.
        known = git(tree, "grep", "-h", "-o", "-I", "-i", "-E", r"(https?|wss?)://(\[[0-9a-f:.]+\]|[a-z0-9.-]+)", old, "--",
                    fine=(0, 1))
        if unseen := sorted(hosts - {host.lower() for host in HOST.findall(known)}):
            found["new outside addresses"] = unseen

    seen = {name for hits in found.values() for name in hits}
    for name in names:
        if name not in seen and not re.search(ORDINARY, name):
            add("files the script does not know", name)
    for kind, ours_ in (("files under our patches", patched), ("files on our risk list", listed)):
        for name in names:
            if name in ours_ or any(name.startswith(p + "/") for p in ours_):
                add(kind, name)
    # A file we patch that changed is found by the build too; dependencies move with almost every release.
    calm = {"dependencies", "files under our patches"}
    return {"found": found, "needs_a_person": bool(set(found) - calm), "files": len(names)}


def markdown(report, most=40):
    """Every kind with its count first, then the names; `most` names of a kind, or all with None."""
    head = "A person reads the places below first." if report["needs_a_person"] else "Nothing here asks for a person."
    lines = [f"{head} Files changed: {report['files']}."]
    if report["found"]:
        lines += [""] + [f"- {kind}: {len(names)}" for kind, names in report["found"].items()]
    for kind, names in report["found"].items():
        lines += ["", f"**{kind}**", ""]
        # Names come from upstream: one line each, inside an indented block.
        lines += ["    " + "".join(c if c.isprintable() else "?" for c in str(name)) for name in names[:most]]
        if most and len(names) > most:
            lines.append(f"    ... and {len(names) - most} more")
    return "\n".join(lines)


def ours(root, platform):
    """The upstream files our layer touches, and those on our own risk list."""
    layer = root / LAYERS[platform]
    spec = json.loads((layer / "layer.json").read_text())
    patched = set()
    for patch in spec["patches"]:
        patched.update(re.findall(r"^\+\+\+ b/(.+)$", (layer / patch).read_text(), re.M))
    for key in ("replace", "pictures", "settings", "words", "expect", "folders"):
        patched.update(spec.get(key, ()))
    if "product" in spec:
        patched.add(spec["product"]["named_in"])
    listed = {
        line for line in (layer / "risk.txt").read_text().splitlines() if line and not line.startswith("#")
    }
    return patched, listed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=LAYERS)
    parser.add_argument("tree", type=Path)
    parser.add_argument("old")
    parser.add_argument("new")
    args = parser.parse_args()
    for commit in (args.old, args.new):
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise SystemExit("a full commit is needed")
    patched, listed = ours(ROOT, args.platform)
    print(markdown(assess(args.tree, args.old, args.new, patched=patched, listed=listed)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
