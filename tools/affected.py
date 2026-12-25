#!/usr/bin/env python3
"""Say whether a pull request touches what one platform's build is made of.

Listed are only the files that certainly belong to one platform, or to neither:
anything shared or new builds both. Pushes to main always build, because signing
takes the archive of the last green run there.

A branch the watch opened has no pull request run: its builds are started by hand,
and compare the one commit the watch made with main.
"""
import os
import subprocess
import sys

NEITHER = (
    "README.md", "LICENSE", "NOTICE",
    # The watch and its tests are no part of either app; the layer job runs the tests every time.
    "tools/watch.py", "tools/risk.py", "test/watch.test", ".github/workflows/watch.yml", "skip.txt",
)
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


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.split()


def changes_one_step():
    """Whether HEAD^1..HEAD is the whole change."""
    event = os.environ.get("GITHUB_EVENT_NAME")
    if event == "pull_request":
        # The checkout is the merge commit: its first parent is the base branch.
        return True
    if event == "workflow_dispatch" and os.environ.get("GITHUB_REF", "").startswith("refs/heads/upstream/"):
        # Only while the branch is one commit on top of main; anything else builds everything.
        return git("rev-parse", "HEAD^1")[:1] == git("ls-remote", "origin", "refs/heads/main")[:1]
    return False


def main(platform):
    if platform not in ONLY:
        raise SystemExit(f"unknown platform: {platform}")
    build = True
    if changes_one_step():
        build = affected(platform, git("diff", "--no-renames", "--name-only", "HEAD^1", "HEAD"))
    print("true" if build else "false")


if __name__ == "__main__":
    main(sys.argv[1])
