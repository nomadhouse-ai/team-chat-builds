#!/usr/bin/env python3
"""Say whether a pull request touches what one platform's build is made of.

Listed are only the files that certainly belong to one platform, or to neither:
anything shared or new builds both. Pushes to main always build, because signing
takes the archive of the last green run there.
"""
import os
import subprocess
import sys

NEITHER = ("README.md", "LICENSE", "NOTICE")
ONLY = {
    "phone": ("mobile/", "upstream.json", "test/apply.test", ".github/workflows/build-ios.yml"),
    "mac": (
        "mac/", "tools/mac.py", "tools/mac_run.py", "tools/mac_ui.js", "test/mac.test",
        "test/mac-skipped-page-tests.txt", ".github/workflows/build-mac.yml", ".github/workflows/trial-mac.yml",
    ),
}


def within(name, paths):
    return any(name == path or (path.endswith("/") and name.startswith(path)) for path in paths)


def affected(platform, names):
    other = ONLY["mac" if platform == "phone" else "phone"]
    return not names or any(not within(name, other + NEITHER) for name in names)


def main(platform):
    if platform not in ONLY:
        raise SystemExit(f"unknown platform: {platform}")
    build = True
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        # The checkout is the merge commit: its first parent is the base branch.
        diff = subprocess.run(
            ["git", "diff", "--no-renames", "--name-only", "HEAD^1", "HEAD"],
            check=True, capture_output=True, text=True,
        )
        build = affected(platform, diff.stdout.split())
    print("true" if build else "false")


if __name__ == "__main__":
    main(sys.argv[1])
