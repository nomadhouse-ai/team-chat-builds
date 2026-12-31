"""Run a command with a limit of time: `python3 tools/limit.py SECONDS COMMAND...`.

A command that ends in time ends with its own code. One that does not is held to be stuck: the stacks of everything it
started are printed first, for they say what it waits for, then it is stopped and the code is 124. macOS only (`sample`).
"""
import os
import signal
import subprocess
import sys


def family(root):
    """The processes `root` started and theirs, as {pid: command}, without `root` itself."""
    listed = subprocess.run(["ps", "-axo", "pid=,ppid=,comm="], capture_output=True, text=True, check=True).stdout
    rows = [(int(pid), int(parent), command) for pid, parent, command in (line.split(None, 2) for line in listed.splitlines())]
    found, more = {}, {root}
    while more:
        more = {pid: command for pid, parent, command in rows if parent in more and pid not in found}
        found |= more
    return found


def main(limit, *command):
    # A session of its own, so that all of it can be stopped at once.
    process = subprocess.Popen(command, start_new_session=True)
    try:
        return process.wait(limit)
    except subprocess.TimeoutExpired:
        print(f"::error::stuck: not done in {limit:.0f} s, the stacks follow: {' '.join(command)[:200]}", flush=True)
        for pid, name in {process.pid: command[0], **family(process.pid)}.items():
            print(f"::group::the stacks of {pid} {name}", flush=True)
            try:
                subprocess.run(["sample", str(pid), "2", "-mayDie"], stderr=subprocess.STDOUT, timeout=120)
            except subprocess.TimeoutExpired:
                print("sample did not end either")
            print("::endgroup::", flush=True)
        return 124
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass  # it ended by itself; macOS says the second while the dead one is not collected yet


if __name__ == "__main__":
    sys.exit(main(float(sys.argv[1]), *sys.argv[2:]))
