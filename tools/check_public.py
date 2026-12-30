#!/usr/bin/env python3
"""Refuse keys, tokens, mail addresses, machine names and addresses in a public repository."""
import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "token": r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|sk-[A-Za-z0-9_-]{20,})",
    "machine name": r"\b[\w-]+\.(local|lan|internal|ts\.net)\b",
    "address": r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])",
    "home folder": r"/(Users|home)/[a-z]",
    "mail address": r"[\w.+-]+@(?![23]x\.png)[\w-]+\.[A-Za-z]{2,}",
}


# Upstream's identifier from before 1.0 reads like a machine name, and our patches quote it.
# This machine's own loopback address names no server. Nor does the one after it, which no machine has: the live card
# on the iPhone sends there what must reach nobody (NomadHubCard.swift). Only these two.
# One Android library has a four-part version, which Gradle's list names.
HARMLESS = (
    r"dev\.local\.buzz\.foundation|(?<![\w.])127\.0\.0\.[12](?![\w.])"
    r'|name="annotations" version="4\.1\.1\.4"'
)

# Firebase's Android API key ships inside every app that uses it and is not a secret.
# It is allowed only as that setting, in the one file that holds the settings.
PUBLIC_KEY = {"mobile/layer.json": r'"BUZZ_FIREBASE_API_KEY": "AIza[\w-]{35}"'}


def files(root):
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
    )
    if listed.returncode:
        return [path for path in root.rglob("*") if path.is_file()]
    # A file deleted but not yet staged is still listed.
    return [root / name for name in listed.stdout.decode().split("\0") if name and (root / name).is_file()]


def main(root):
    found = []
    for path in files(root):
        text = path.read_bytes().decode("latin-1")
        text = re.sub(HARMLESS, "", text)
        if allowed := PUBLIC_KEY.get(path.relative_to(root).as_posix()):
            text = re.sub(allowed, "", text)
        for kind, pattern in PATTERNS.items():
            if re.search(pattern, text):
                found.append(f"{path.relative_to(root)}: looks like a {kind}")
    print("\n".join(found), file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()))
