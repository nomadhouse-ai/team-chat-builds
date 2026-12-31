#!/usr/bin/env python3
"""Say whether a pull request touches what one platform's build is made of.

Listed are only the files that certainly belong to one platform, or to neither:
anything shared or new builds both. Pushes to main always build, because signing
takes the archive of the last green run there, and so does a run started by hand.
"""
import os
import subprocess
import sys

NEITHER = (
    "README.md", "LICENSE", "NOTICE",
    # The watch and its tests are no part of either app; the layer job runs the tests every time.
    "tools/watch.py", "tools/risk.py", "test/watch.test", "skip.txt",
)
ONLY = {
    "phone": (
        "mobile/", "upstream.json", "test/apply.test", "test/card/", ".github/workflows/build-ios.yml",
        ".github/workflows/build-android.yml",
    ),
    "mac": (
        "mac/", "tools/mac.py", "tools/mac_run.py", "tools/mac_ui.js", "tools/mac_net.py", "test/mac.test",
        "tools/limit.py", "test/card.mjs", "test/cards/",
        "test/mac-skipped-page-tests.txt", ".github/workflows/build-mac.yml", ".github/workflows/trial-mac.yml",
        ".github/workflows/net-mac.yml",
    ),
}


def within(name, paths):
    return any(name == path or (path.endswith("/") and name.startswith(path)) for path in paths)


def affected(platform, names):
    other = ONLY["mac" if platform == "phone" else "phone"]
    return not names or any(not within(name, other + NEITHER) for name in names)


def changed():
    """The names a pull request changes: the checkout is the merge commit, its first parent is the base."""
    listed = subprocess.run(
        ["git", "diff", "--no-renames", "--name-only", "-z", "HEAD^1", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout
    return [name for name in listed.split("\0") if name]


def main(platform):
    if platform not in ONLY:
        raise SystemExit(f"unknown platform: {platform}")
    build = True
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        build = affected(platform, changed())
    print("true" if build else "false")


if __name__ == "__main__":
    main(sys.argv[1])
