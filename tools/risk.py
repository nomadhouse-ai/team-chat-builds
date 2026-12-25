#!/usr/bin/env python3
"""Count, by script and not by a model, what a person should read in a new upstream version.

It reads two commits with git and runs nothing from either.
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
    r"Package\.(swift|resolved)|(build|settings)\.gradle(\.kts)?|gradle-wrapper\.properties|rust-toolchain\.toml)$",
    "build scripts": r"(^|/)(build\.rs|justfile|Makefile|Fastfile)$|^(scripts|bin|\.github|hooks)/|/(scripts|hooks)/|"
    r"\.(sh|ps1)$",
}
RELAYED = re.compile(r"relayed[-_]?from", re.I)
HOST = re.compile(r"\b(?:https?|wss?)://([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")


def git(tree, *args, check=True):
    result = subprocess.run(
        ["git", "-C", str(tree), "-c", "core.quotePath=false", "-c", "core.hooksPath=/dev/null", *args],
        capture_output=True,
    )
    if check and result.returncode:
        raise SystemExit(f"git {args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout.decode(errors="replace")


def assess(tree, old, new, patched=(), listed=()):
    names = [n for n in git(tree, "diff", "--no-renames", "--no-ext-diff", "--name-only", "-z", old, new).split("\0") if n]
    found = {}
    for kind, pattern in PATHS.items():
        if hits := [name for name in names if re.search(pattern, name)]:
            found[kind] = hits
    relayed, hosts, current = [], set(), None
    for line in git(tree, "diff", "--no-renames", "--no-ext-diff", "--no-textconv", "-U0", old, new).splitlines():
        if line.startswith("+++ ") or line.startswith("--- "):
            current = line[6:] if line[4:6] in ("a/", "b/") else current
            continue
        if line[:1] in ("+", "-") and RELAYED.search(line) and current not in relayed:
            relayed.append(current)
        if line.startswith("+"):
            hosts.update(host.lower() for host in HOST.findall(line))
    if relayed:
        found["relayed-from"] = relayed
    unseen = sorted(
        host for host in hosts
        if not git(tree, "grep", "-I", "-i", "-l", "-F", "-e", host, old, check=False).strip()
    )
    if unseen:
        found["new outside addresses"] = unseen
    for kind, ours_ in (("files under our patches", patched), ("files on our risk list", listed)):
        if hits := [name for name in names if name in ours_ or any(name.startswith(p + "/") for p in ours_)]:
            found[kind] = hits
    # A file we patch that changed is found by the build too; dependencies move with almost every release.
    calm = {"dependencies", "files under our patches"}
    return {"found": found, "needs_a_person": bool(set(found) - calm), "files": len(names)}


def markdown(report):
    head = "A person reads the places below first." if report["needs_a_person"] else "Nothing here asks for a person."
    lines = [f"{head} Files changed: {report['files']}."]
    for kind, names in report["found"].items():
        lines += ["", f"**{kind}** ({len(names)})", ""]
        # Names come from upstream: one line each, inside an indented block.
        lines += ["    " + re.sub(r"[\x00-\x1f\x7f]", "?", name) for name in names[:60]]
        if len(names) > 60:
            lines.append(f"    ... and {len(names) - 60} more")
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
    patched, listed = ours(ROOT, args.platform)
    print(markdown(assess(args.tree, args.old, args.new, patched=patched, listed=listed)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
