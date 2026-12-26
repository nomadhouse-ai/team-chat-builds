#!/usr/bin/env python3
"""The watch, as the schedule calls it: `look`, or `propose mac|phone`. See tools/watch_core.py.

This file stays small on purpose: whatever is wrong with the rest, `look` still wakes somebody, and a
fix that reaches main is still picked up.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent


def git(*args):
    route = os.environ.get("WATCH_GIT_RESOLVE")
    options = ["-c", "core.hooksPath=/dev/null"] + (["-c", f"http.curloptResolve={route}"] if route else [])
    return subprocess.run(
        ["git", "-C", str(ROOT), *options, *args], check=True, capture_output=True, text=True, timeout=20,
        stdin=subprocess.DEVNULL, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
    ).stdout.strip()


def repair():
    """Move our own checkout to main again. True when that changed the code."""
    try:
        if git("config", "--local", "--get", "watch.own") != "true":
            return False
        before = git("rev-parse", "HEAD")
        git("fetch", "-q", "--prune", "--no-tags", "origin", "+refs/heads/*:refs/remotes/origin/*")
        git("checkout", "-q", "-f", "--detach", f"refs/remotes/origin/{os.environ.get('WATCH_FROM') or 'main'}")
        return git("rev-parse", "HEAD") != before
    except (OSError, subprocess.SubprocessError):
        return False


def broken(error):
    """Say once in 6 hours that the watch cannot start."""
    marker = ROOT.parent / "broken"
    line = f"alarm: the watch cannot start: {type(error).__name__}"
    try:
        if time.time() - marker.stat().st_mtime < 6 * 3600:
            print(f"quiet, told within 6 hours: {line}")
            return 1
    except OSError:
        pass
    try:
        marker.write_text("")
    except OSError:
        pass
    print(line)
    return 0


def main():
    try:
        import watch_core
    except BaseException as error:  # a syntax error in what was just fetched must not be silence
        if repair():
            os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
        if sys.argv[1:2] == ["look"]:
            return broken(error)
        print(f"the watch cannot start: {type(error).__name__}")
        return 1
    return watch_core.main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
