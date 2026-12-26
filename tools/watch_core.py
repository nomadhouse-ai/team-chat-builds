"""Look for a new upstream version and propose it. Runs no upstream code.

`look` reads only and says whether somebody has to be woken (exit 0) or not (exit 1). `propose` moves
our pin on a new branch and opens a pull request. Neither merges nor starts signing.

Both run from a checkout the watch keeps for itself and refreshes to main at the start; what it
remembers lies next to that checkout. A source that does not answer, or answers in another shape, is
never "nothing new". Upstream's words are only data: they can mark a version as urgent, and they change
nothing else.
"""
import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import risk

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT.parent
REPOSITORY = "nomadhouse-ai/team-chat-builds"
GITHUB = "https://github.com/"
STORE_ID = "xyz.block.buzz.mobile"
STORE = f"https://itunes.apple.com/lookup?bundleId={STORE_ID}&country=us"
# Where a security advisory can appear: the two apps and the server they talk to.
ADVISED = ("block/buzz-app", "block/buzz-mobile", "block/buzz")
MAC_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
PHONE_TAG = re.compile(r"mobile-v(\d+)\.(\d+)\.(\d+)-rc\.(\d+)")
SHA = re.compile(r"[0-9a-f]{40}")
GHSA = re.compile(r"GHSA(?:-[0-9a-z]{4}){3}")
URGENT = re.compile(r"\b(CVE(?:-\d{4}-\d+)?|GHSA(?:-\w{4}){3}|security|vulnerabilit(?:y|ies))\b", re.I)
PINS = {"mac": "mac/upstream.json", "phone": "upstream.json"}
# The files a commit of the watch may touch.
MOVES = {"mac": {"mac/upstream.json", "mac/layer.json"}, "phone": {"upstream.json"}}
MARK = "Proposed-by: upstream watch"
AGAIN = 6 * 3600  # the same news wakes at most once in this time
GAP = 3 * 3600  # longer without a complete look is worth saying
UNREADY = 24 * 3600  # how long a tag may be without its disk image
LIMIT = 59000  # characters of a pull request's text


class Silent(Exception):
    """A source did not answer, or answered in a shape we do not know."""


class Missing(Silent):
    """GitHub says there is no such thing."""


class Refused(Exception):
    """A rule of ours is not met."""


# --- running git, gh and curl ------------------------------------------------------------------------

running = set()
until = [0.0]  # when this run has to be over


def remaining():
    return until[0] - time.time()


def kill(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)  # our own child and what it started, nothing else
    except OSError:
        pass


def tool(name):
    found = shutil.which(name) or shutil.which(name, path="/opt/homebrew/bin:/usr/local/bin")
    if not found:
        raise Silent(f"{name} is not installed")
    return found


def run(argv, timeout):
    env = {
        name: value for name, value in os.environ.items()
        if not name.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))
        and name not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")
    }
    env.update(GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
    process = subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        cwd=ROOT, start_new_session=True,
    )
    running.add(process)
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill(process)
        process.communicate()
        raise Silent("no answer in time") from None
    finally:
        running.discard(process)
    return process.returncode, out.decode(errors="replace"), err.decode(errors="replace")


def route(value):
    """An optional fixed address for github.com, from the environment and never from this repository."""
    if not value:
        return []
    if not re.fullmatch(r"[A-Za-z0-9.-]+:\d+:[0-9A-Fa-f.:]+", value):
        raise Refused("WATCH_GIT_RESOLVE has to be host:port:address")
    return ["-c", f"http.curloptResolve={value}"]


def git(*args, at=None, timeout=20):
    argv = [tool("git"), "-C", str(at or ROOT), *route(os.environ.get("WATCH_GIT_RESOLVE")),
            "-c", "core.hooksPath=/dev/null", *args]
    code, out, _ = run(argv, timeout)
    if code:
        raise Silent(f"git exit {code}")  # git's own words can carry a server's text: left out
    return out


def parsed(text):
    try:
        return json.loads(text)
    except ValueError:
        raise Silent("the answer is not JSON") from None


def gh_api(endpoint, timeout, pages=False):
    argv = [tool("gh"), "api", *(["--paginate", "--slurp"] if pages else []), endpoint]
    code, out, err = run(argv, timeout)
    if code:
        status = re.search(r"HTTP (\d{3})", err)
        if status and status[1] == "404":
            raise Missing("HTTP 404")
        raise Silent(f"HTTP {status[1]}" if status else f"gh exit {code}")
    return parsed(out)


def need(condition, what="unexpected shape"):
    if not condition:
        raise Silent(what)


def asked(source, action, each=12):
    """Three tries of one source, inside the time this run has."""
    for tries in (3, 2, 1):
        try:
            return action(max(2.0, min(each, (remaining() - 3) / tries)))
        except Missing:
            raise
        except Silent as error:
            why = str(error)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            why = "unexpected shape"
        except OSError as error:
            why = type(error).__name__
        if tries > 1:
            time.sleep(0.5)
    raise Silent(f"{source}: {why}")


# --- the sources ---------------------------------------------------------------------------------------

def slug(repository):
    name = repository[len(GITHUB):]
    if not (repository.startswith(GITHUB) and re.fullmatch(r"[\w.-]+/[\w.-]+", name)):
        raise Refused(f"the pin's repository is not on GitHub: {repository!r}")
    return name


def when(text):
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    need(moment.tzinfo, "a time without a zone")
    return moment


def tags_of(repository, timeout):
    """Every tag by its exact name, with the commit it stands for."""
    found = {}
    for line in git("ls-remote", "--tags", "--", repository, timeout=timeout).splitlines():
        commit, ref = line.split("\t")
        need(SHA.fullmatch(commit) and ref.startswith("refs/tags/"))
        name = ref[len("refs/tags/"):]
        # "^{}" is the commit an annotated tag names.
        if name.endswith("^{}"):
            found[name[:-3]] = commit
        else:
            found.setdefault(name, commit)
    need(found, "no tags")
    return found


def store(timeout):
    code, out, _ = run([tool("curl"), "-fsS", "--max-time", str(int(timeout)), STORE], timeout + 1)
    need(not code, f"curl exit {code}")
    result = parsed(out)["results"][0]
    need(result["bundleId"] == STORE_ID, "the answer is about another app")
    need(re.fullmatch(r"\d+\.\d+\.\d+", result["version"]), "the version is not X.Y.Z")
    return {"version": result["version"], "released": when(result["currentVersionReleaseDate"])}


def release(name, tag, timeout):
    reply = gh_api(f"repos/{name}/releases/tags/{tag}", timeout)
    need(reply["tag_name"] == tag and reply["draft"] in (True, False) and isinstance(reply["assets"], list))
    need(isinstance(reply.get("body") or "", str) and all(isinstance(asset, dict) for asset in reply["assets"]))
    return reply


def released(name, tag):
    """The release of exactly this tag, or None when there is none."""
    try:
        return asked(f"release {tag} of {name}", lambda timeout: release(name, tag, timeout))
    except Missing:
        return None


def advisories(name, timeout):
    pages = gh_api(f"repos/{name}/security-advisories?state=published&per_page=100", timeout, pages=True)
    need(isinstance(pages, list) and all(isinstance(page, list) for page in pages))
    found = [entry["ghsa_id"] for page in pages for entry in page]
    need(all(GHSA.fullmatch(one) for one in found))
    return found


def pulls(timeout):
    pages = gh_api(f"repos/{REPOSITORY}/pulls?state=all&base=main&per_page=100", timeout, pages=True)
    need(isinstance(pages, list) and all(isinstance(page, list) for page in pages))
    found = []
    for entry in (entry for page in pages for entry in page):
        repo = entry["head"]["repo"]
        one = {
            "number": entry["number"], "state": entry["state"], "merged": bool(entry["merged_at"]),
            "base": entry["base"]["ref"], "ref": entry["head"]["ref"], "sha": entry["head"]["sha"],
            "ours": bool(repo) and repo["full_name"].lower() == REPOSITORY.lower(),
        }
        need(isinstance(one["number"], int) and one["state"] in ("open", "closed"))
        need(SHA.fullmatch(one["sha"]) and isinstance(one["ref"], str))
        found.append(one)
    return found


def dates(repository, tags, timeout):
    """When each of these tags was made: one shallow fetch of tag and commit objects, nothing checked out."""
    with tempfile.TemporaryDirectory() as folder:
        git("init", "-q", "--bare", at=folder)
        refs = [f"refs/tags/{tag}:refs/tags/{tag}" for tag in tags]
        git("fetch", "-q", "--depth", "1", "--filter=tree:0", "--no-tags", "--", repository, *refs,
            at=folder, timeout=timeout)
        listed = git("for-each-ref", "--format=%(refname)%09%(creatordate:iso-strict)", "refs/tags/", at=folder)
    made = {}
    for line in listed.splitlines():
        ref, moment = line.split("\t")
        made[ref[len("refs/tags/"):]] = when(moment)
    need(all(tag in made for tag in tags), "a tag without a date")
    return made


def commits(name, old, new):
    """The messages of every commit between the two, and whether that is all of them."""
    messages, total = [], None
    try:
        for page in range(1, 51):
            def one(timeout):
                reply = gh_api(f"repos/{name}/compare/{old}...{new}?per_page=100&page={page}", timeout)
                need(isinstance(reply["total_commits"], int))
                return reply["total_commits"], [entry["commit"]["message"] + "" for entry in reply["commits"]]

            total, found = asked(f"commits of {name}", one, each=60)
            messages += found
            if not found or len(messages) >= total:
                break
    except Silent:
        return messages, False
    return messages, len(messages) >= total


# --- our own repository ------------------------------------------------------------------------------

def source_branch():
    name = os.environ.get("WATCH_FROM") or "main"
    if not re.fullmatch(r"(?!-)[\w./-]+", name):
        raise Refused("WATCH_FROM is not a branch name")
    return f"refs/remotes/origin/{name}"


def own():
    """Only a checkout made for the watch may be reset by it."""
    code, out, _ = run([tool("git"), "-C", str(ROOT), "config", "--local", "--get", "watch.own"], 10)
    return not code and out.strip() == "true"


def refresh(timeout):
    for path in (ROOT / ".git").rglob("*.lock"):
        path.unlink()  # left by a run that was stopped: our lock says no other run is here
    git("fetch", "-q", "--prune", "--no-tags", "origin", "+refs/heads/*:refs/remotes/origin/*", timeout=timeout)
    git("checkout", "-q", "-f", "--detach", source_branch())
    git("clean", "-qfdx")


def refreshed(argv):
    """Bring the checkout to main and start again if that changed the code. False without an answer."""
    before = git("rev-parse", "HEAD")
    try:
        asked("our repository", refresh)
    except Silent:
        return False
    if git("rev-parse", "HEAD") != before and not os.environ.get("WATCH_REFRESHED"):
        sys.stdout.flush()
        os.environ.update(WATCH_REFRESHED="1", WATCH_UNTIL=str(until[0]))
        os.execv(sys.executable, [sys.executable, str(ROOT / "tools" / "watch.py"), *argv])
    return True


def branches():
    listed = git("for-each-ref", "--format=%(objectname) %(refname)", "refs/remotes/origin/upstream/")
    return {
        ref[len("refs/remotes/origin/"):]: commit
        for commit, ref in (line.split(" ", 1) for line in listed.splitlines())
    }


def pin_of(platform):
    try:
        pin = json.loads((ROOT / PINS[platform]).read_text())
        pattern = MAC_TAG if platform == "mac" else PHONE_TAG
        if not (pattern.fullmatch(pin["tag"]) and SHA.fullmatch(pin["commit"])):
            raise ValueError
        slug(pin["repository"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise Refused(f"{PINS[platform]} does not hold a repository, a tag and a full commit") from None
    return pin


def pin_at(commit, platform):
    """The tag and commit a branch of ours pins, or None."""
    try:
        pin = json.loads(git("show", f"{commit}:{PINS[platform]}"))
        return pin["tag"], pin["commit"]
    except (Silent, ValueError, KeyError, TypeError):
        return None


def only_ours(commit, platform):
    """Whether a branch holds nothing beyond one commit of the watch."""
    beyond = git("rev-list", "--max-count=2", f"{source_branch()}..{commit}").split()
    if not beyond:
        return True
    if beyond != [commit] or len(git("rev-list", "--parents", "-n", "1", commit).split()) != 2:
        return False
    if MARK not in git("log", "-1", "--format=%B", commit).splitlines():
        return False
    names = set(git("diff-tree", "--no-commit-id", "--name-only", "-r", "-z", commit).split("\0")) - {""}
    return bool(names) and names <= MOVES[platform]


def skipped():
    """skip.txt: platform (mac, phone or advisory), what, and why."""
    found = set()
    try:
        lines = (ROOT / "skip.txt").read_text().splitlines()
    except OSError:
        raise Refused("skip.txt is missing") from None
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(None, 2)
        if len(parts) < 3 or parts[0] not in ("mac", "phone", "advisory"):
            raise Refused(f"skip.txt line {number}: needs platform, what and the reason")
        found.add((parts[0], parts[1]))
    return found


# --- what is new ----------------------------------------------------------------------------------------

def number(tag, pattern):
    return tuple(int(part) for part in pattern.fullmatch(tag).groups())


def above(platform, tag, pin, skip):
    """Whether this tag is a version after our pin that skip.txt does not leave out."""
    if platform == "mac":
        return bool(
            MAC_TAG.fullmatch(tag) and number(tag, MAC_TAG) > number(pin["tag"], MAC_TAG) and ("mac", tag) not in skip
        )
    if not PHONE_TAG.fullmatch(tag):
        return False
    version = number(tag, PHONE_TAG)[:3]
    return version > number(pin["tag"], PHONE_TAG)[:3] and ("phone", ".".join(map(str, version))) not in skip


def new_mac(pin, tags, skip, found, unready, now):
    """The highest stable tag above ours whose release has the disk image."""
    name = slug(pin["repository"])
    newer = sorted(
        (tag for tag in tags if above("mac", tag, pin, skip)), key=lambda tag: number(tag, MAC_TAG), reverse=True
    )
    for tag in list(unready):
        if tag not in newer:
            del unready[tag]
    for tag in newer[:10]:
        reply = released(name, tag)
        version = tag[1:]
        wanted = f"Buzz_{version}_aarch64.dmg"
        asset = None
        if reply and not reply["draft"]:
            asset = next(
                (a for a in reply["assets"] if a.get("name") == wanted and a.get("state") == "uploaded"), None
            )
        if asset is None:
            found["waiting"].append(f"waiting: mac {tag} has no {wanted} in a published release yet")
            if now - unready.setdefault(tag, now) > UNREADY:
                found["news"].append(
                    (f"unready {tag}", f"alarm: mac {tag} has had no disk image for more than 24 hours")
                )
            continue
        url, digest = asset.get("browser_download_url"), str(asset.get("digest"))
        if url != f"{pin['repository']}/releases/download/{tag}/{wanted}" or not re.fullmatch(
            r"sha256:[0-9a-f]{64}", digest
        ):
            found["news"].append(
                (f"asset {tag}", f"alarm: mac {tag}: the release image has an unexpected address or no SHA-256")
            )
            continue
        return {
            "platform": "mac", "tag": tag, "commit": tags[tag], "version": version,
            "notes": reply.get("body") or "", "stock": {"url": url, "sha256": digest[len("sha256:"):]},
        }
    return None


def new_phone(pin, tags, shop, skip):
    """A new App Store version means the last rc of it made before it came out."""
    version = shop["version"]
    theirs = tuple(int(part) for part in version.split("."))
    if theirs <= number(pin["tag"], PHONE_TAG)[:3] or ("phone", version) in skip:
        return None
    candidates = [tag for tag in tags if PHONE_TAG.fullmatch(tag) and number(tag, PHONE_TAG)[:3] == theirs]
    if not candidates:
        raise Refused(f"phone: the App Store has {version} and there is no rc of it")
    made = asked("dates of the phone's tags", lambda t: dates(pin["repository"], candidates, t), each=20)
    before = [tag for tag in candidates if made[tag] <= shop["released"]]
    if not before:
        raise Refused(f"phone: the App Store has {version} and there is no rc of it made before that")
    tag = max(before, key=lambda one: (made[one], number(one, PHONE_TAG)))
    return {"platform": "phone", "tag": tag, "commit": tags[tag], "version": version, "notes": None}


def gather(sources):
    """Ask the sources at once, so that one slow one does not take the others' time."""
    answers = {}

    def ask(source, action):
        try:
            answers[source] = (asked(source, action), None)
        except Missing:
            answers[source] = (None, f"{source}: HTTP 404")
        except Silent as error:
            answers[source] = (None, str(error))

    threads = [threading.Thread(target=ask, args=item, daemon=True) for item in sources.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return answers


def find(here, unready, now):
    """What there is to say: proposals, news, what waits, what is open and which sources are silent."""
    found = {"proposals": [], "news": [], "waiting": [], "open": {}, "silent": {}, "advisories": []}
    if not here:
        found["silent"]["our repository"] = "our repository: no answer"

    def refused(key, error):
        found["news"].append((key, f"alarm: {error}"))

    try:
        skip = skipped()
    except Refused as error:
        refused("skip.txt", error)
        found["partial"] = True  # nothing was looked at
        return found
    pins = {}
    for platform in PINS:
        try:
            pins[platform] = pin_of(platform)
        except Refused as error:
            refused(f"pin file {platform}", error)

    sources = {f"advisories of {name}": (lambda t, name=name: advisories(name, t)) for name in ADVISED}
    for platform, pin in pins.items():
        repository = pin["repository"]
        sources[f"tags of {slug(repository)}"] = lambda t, repository=repository: tags_of(repository, t)
    sources["App Store"] = store
    sources[f"pull requests of {REPOSITORY}"] = pulls
    answers = gather(sources)
    for source, (_, why) in answers.items():
        if why:
            found["silent"][source] = why

    for name in ADVISED:
        for ghsa in answers[f"advisories of {name}"][0] or []:
            if ("advisory", ghsa) not in skip:
                found["advisories"].append(ghsa)
                found["news"].append((f"advisory {ghsa}", f"advisory: {ghsa} ({name}) is not in skip.txt"))

    # Both pins are checked before anything is proposed: a moved tag stops both platforms.
    tags, sound = {}, len(pins) == len(PINS)
    for platform, pin in pins.items():
        tags[platform] = answers[f"tags of {slug(pin['repository'])}"][0]
        if tags[platform] is None:
            sound = False
        elif tags[platform].get(pin["tag"]) != pin["commit"]:
            sound = False
            refused(f"moved {platform}", (
                f"the pinned tag {pin['tag']} of {slug(pin['repository'])} has moved or is gone: now "
                f"{tags[platform].get(pin['tag'], 'nothing')}, pinned {pin['commit']}"
            ))

    candidates = []
    if sound:
        for platform in PINS:
            try:
                if platform == "mac":
                    one = new_mac(pins["mac"], tags["mac"], skip, found, unready, now)
                elif answers["App Store"][0]:
                    one = new_phone(pins["phone"], tags["phone"], answers["App Store"][0], skip)
                else:
                    one = None
            except Silent as error:
                found["silent"][str(error).split(":")[0]] = str(error)
                continue
            except Refused as error:
                refused(f"{platform} {error}", error)
                continue
            if one:
                pin = pins[platform]
                one.update(
                    branch=f"upstream/{platform}-{one['tag']}", repository=pin["repository"],
                    previous={"tag": pin["tag"], "commit": pin["commit"]},
                )
                candidates.append(one)

    listed = answers[f"pull requests of {REPOSITORY}"][0]
    if listed is None or not here:
        return found
    ours = [p for p in listed if p["ours"] and p["base"] == "main" and p["ref"].startswith("upstream/")]
    there = branches()
    decided = {p["ref"] for p in ours if p["state"] == "open"}
    for p in sorted(ours, key=lambda p: -p["number"]):
        match = re.fullmatch(r"upstream/(mac|phone)-(.+)", p["ref"])
        if p["state"] == "closed" and p["ref"] not in decided and match and match[1] in pins:
            platform, tag = match[1], match[2]
            if above(platform, tag, pins[platform], skip):
                decided.add(p["ref"])
                what = "merged, yet our pin is older" if p["merged"] else "closed"
                what += " and skip.txt has no line for it"
                refused(f"closed {platform} {tag}", f"pull request #{p['number']} for {platform} {tag} was {what}")

    for one in candidates:
        platform, branch = one["platform"], one["branch"]
        mine = [p for p in ours if p["ref"] == branch]
        opened = [p for p in mine if p["state"] == "open"]
        good = [p for p in opened if pin_at(p["sha"], platform) == (one["tag"], one["commit"])]
        if good:
            found["open"][platform] = (one["tag"], good[0]["number"])
        elif opened:
            refused(
                f"pin of #{opened[0]['number']}",
                f"the open pull request #{opened[0]['number']} of {branch} does not carry the expected pin",
            )
        elif mine:
            continue  # a person closed it: said above
        elif branch in there and not only_ours(there[branch], platform):
            refused(f"branch {branch}", f"the branch {branch} has no pull request and holds more than the "
                    "watch's own commit")
        else:
            one["leftover"] = there.get(branch)
            found["proposals"].append(one)
    return found


# --- what is remembered and said ----------------------------------------------------------------------

def load_state():
    try:
        state = json.loads((HOME / "state.json").read_text())
        if isinstance(state, dict):
            return state
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    return {"unreadable": True}


def save_state(state):
    new = HOME / "state.json.new"
    new.write_text(json.dumps(state, indent=1) + "\n")
    os.replace(new, HOME / "state.json")


def tell_once(key, line):
    """For what happens outside a normal look. Returns the exit code."""
    try:
        state, now = load_state(), time.time()
        if now - state.get("told", {}).get(key, 0) < AGAIN:
            print(f"quiet, told within 6 hours: {line}", flush=True)
            return 1
        state.setdefault("told", {})[key] = now
        state["wake"] = {"at": now, "lines": [line]}
        save_state(state)
    except Exception:  # remembering failed: waking twice is better than not at all
        pass
    print(line, flush=True)
    return 0


def say(found, state, now):
    """Print what was found, remember it, and return the exit code: 0 wakes somebody."""
    if state.pop("unreadable", None):
        found["news"].append(("state", "alarm: what the watch remembered could not be read and starts again"))
    for source, why in found["silent"].items():
        if source in state.get("silent", []):
            found["news"].append((f"silent {source}", f"alarm: no answer in two looks in a row from {why}"))
    for one in found["proposals"]:
        line = f"propose {one['platform']}: {one['tag']} (we are on {one['previous']['tag']})"
        if one["leftover"]:
            line += "; a branch was left without a pull request, propose finishes it"
        if found["advisories"]:
            line += "; urgent: an advisory is not in skip.txt"
        found["news"].append((f"propose {one['platform']} {one['tag']} {one['commit']}", line))

    told = {key: at for key, at in state.get("told", {}).items() if now - at < 7 * 24 * 3600}
    due = [(key, line) for key, line in found["news"] if now - told.get(key, 0) >= AGAIN]
    wake = [line for _, line in due]
    told.update((key, now) for key, _ in due)
    lines = [line for _, line in found["news"]]

    looked = state.get("looked")
    if looked and now - looked > GAP and state.get("gap_said") != looked:
        gap = f"alarm: there was no complete look for {int((now - looked) // 3600)} h before this one"
        wake.append(gap)
        lines.append(gap)
        state["gap_said"] = looked

    lines += found["waiting"]
    lines += [f"open: {platform} {tag} has pull request #{n}" for platform, (tag, n) in found["open"].items()]
    lines += [
        f"silent: {why}; an alarm if the next look gets none either"
        for source, why in found["silent"].items() if source not in state.get("silent", [])
    ]
    if not lines:
        lines = ["nothing new"]
    for line in lines:
        print(line)
    if not wake:
        if found["news"]:
            print("quiet: all of this was told within the last 6 hours")
        if last := state.get("wake"):
            moment = datetime.fromtimestamp(last["at"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            print(f"last wake-up ({moment}):", *last["lines"], sep="\n  ")

    if not (found["silent"] or found.get("partial")):
        state["looked"] = now
    state["silent"] = sorted(found["silent"])
    state["told"] = told
    if wake:
        state["wake"] = {"at": now, "lines": wake}
    save_state(state)
    return 0 if wake else 1


# --- the commands ----------------------------------------------------------------------------------------

def locked():
    handle = open(HOME / "lock", "a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def limit(seconds, expired):
    until[0] = float(os.environ.get("WATCH_UNTIL") or time.time() + float(os.environ.get("WATCH_SECONDS") or seconds))

    def over():
        for process in list(running):
            kill(process)
        code = expired()
        sys.stdout.flush()
        os._exit(code)

    timer = threading.Timer(max(0.1, remaining()), over)
    timer.daemon = True
    timer.start()


def look(argv):
    try:
        limit(50, lambda: tell_once("time", "alarm: the watch ran out of time before it finished its look"))
        if not own():
            print("alarm: this checkout is not the watch's own; nothing was changed (see README.md)")
            return 0
        lock = locked()
        if lock is None:
            if time.time() - load_state().get("looked", time.time()) > GAP:
                return tell_once("stuck", "alarm: another run of the watch has not finished for hours")
            print("quiet: another run of the watch is working")
            return 1
        here = refreshed(argv)
        state, now = load_state(), time.time()
        return say(find(here, state.setdefault("unready", {}), now), state, now)
    except Exception as error:  # an error must wake, not be skipped by the schedule
        return tell_once(f"error {type(error).__name__}", f"alarm: the watch failed ({type(error).__name__})")


def move_pin(proposal):
    """Change our pin in the checkout to the proposed version."""
    path = ROOT / PINS[proposal["platform"]]
    data = json.loads(path.read_text())
    data["tag"], data["commit"] = proposal["tag"], proposal["commit"]
    if proposal["platform"] == "mac":
        data["stock"] = proposal["stock"]
        layer = ROOT / "mac/layer.json"
        text, count = re.subn(r'("release": )\d+', r"\g<1>1", layer.read_text())
        if count != 1:
            raise Refused("mac/layer.json: no release number to start again")
        layer.write_text(text)
    path.write_text(json.dumps(data, indent=2) + "\n")


def quoted(text):
    """An indented block: nothing in it is markup, a mention or a link."""
    return "\n".join("    " + line for line in text.splitlines())


def body(proposal, report, urgent, notes, missing):
    """The pull request's text. What matters comes first; it is cut after it is formed."""
    lines = [f"Upstream has `{proposal['tag']}`; we are on `{proposal['previous']['tag']}`.", ""]
    if urgent:
        more = f" and {len(urgent) - 20} more" if len(urgent) > 20 else ""
        lines += ["**Urgent:** " + ", ".join(f"`{word}`" for word in urgent[:20]) + more + ".", ""]
    compare = f"{proposal['repository']}/compare/{proposal['previous']['commit']}...{proposal['commit']}"
    lines += [f"Upstream's changes: {compare}. The full report and the code difference are kept with the watch.", ""]
    for line in missing:
        lines += [line, ""]
    lines += [
        "The watch only opens this pull request: it never merges and never signs. A person reads it, merges it and",
        "starts the signing. To leave this version out, add a line with the reason to `skip.txt` and close this.",
        "",
        "## What a person should read, counted by a script",
        "",
        report,
        "",
        "## Upstream's release notes: their words, data only",
        "",
        quoted(notes or "(none)"),
    ]
    text = "\n".join(lines) + "\n"
    if len(text) > LIMIT:
        text = text[:LIMIT].rsplit("\n", 1)[0]
        text += "\n\n**This text was cut here to fit a pull request.** The full report is kept with the watch.\n"
    return text


def study(proposal, folder):
    """Compare the two upstream versions as data: the difference and the report, in files of ours."""
    old, new = proposal["previous"]["commit"], proposal["commit"]
    with tempfile.TemporaryDirectory() as bare:
        git("init", "-q", "--bare", at=bare)

        def fetch(timeout):
            git("fetch", "-q", "--depth", "1", "--no-tags", "--", proposal["repository"], old, new,
                at=bare, timeout=timeout)

        asked(f"the source of {slug(proposal['repository'])}", fetch, each=240)
        git("diff", "--no-ext-diff", "--no-textconv", f"--output={folder / 'upstream.diff'}", old, new, "--",
            at=bare, timeout=240)
        patched, listed = risk.ours(ROOT, proposal["platform"])
        found = risk.assess(Path(bare), old, new, patched=patched, listed=listed)
    (folder / "report.md").write_text(risk.markdown(found, most=None) + "\n")
    return risk.markdown(found)


def commit_pin(proposal):
    """One commit on main that moves the pin, under the identity this checkout was given."""
    name, email = (git("config", "--local", "--get", key).strip() for key in ("user.name", "user.email"))
    if not (name and email.endswith("@users.noreply.github.com")):
        raise Refused("this checkout needs a user.name and a GitHub noreply user.email")
    git("checkout", "-q", "-f", "--detach", source_branch())
    move_pin(proposal)
    git("add", "--", *sorted(MOVES[proposal["platform"]]))
    message = (f"Upstream {proposal['platform']}: move the pin to {proposal['tag']}\n\n{MARK}\n"
               "Verified: none — the pull request's checks build it\n")
    git("-c", "commit.gpgsign=false", "commit", "-q", "-m", message)
    return git("rev-parse", "HEAD").strip()


def open_pull_request(proposal, found):
    """Every step can be run again: a branch left behind is finished or replaced."""
    platform, tag, branch = proposal["platform"], proposal["tag"], proposal["branch"]
    folder = HOME / "reports" / f"{platform}-{tag}"
    folder.mkdir(parents=True, exist_ok=True)
    report = study(proposal, folder)

    missing = []
    name = slug(proposal["repository"])
    notes = proposal["notes"]
    if notes is None:
        try:
            reply = released(name, tag)
            notes = (reply or {}).get("body") or ""
        except Silent:
            missing.append("Upstream's release notes could not be read.")
    messages, complete = commits(name, proposal["previous"]["commit"], proposal["commit"])
    if not complete:
        missing.append("The list of upstream's commits is not complete: an urgent word may be missing.")
    missing += [
        f"The {source} could not be read: one may be missing here."
        for source in found["silent"] if source.startswith("advisories")
    ]
    words = [notes or "", *messages]
    urgent = found["advisories"] + sorted({match.lower() for text in words for match in URGENT.findall(text)})
    text = folder / "body.md"
    text.write_text(body(proposal, report, urgent, notes, missing))

    commit, left = commit_pin(proposal), proposal["leftover"]
    same = left and git("rev-parse", f"{left}^{{tree}}", f"{left}^") == git("rev-parse", f"{commit}^{{tree}}", f"{commit}^")
    if not same:
        # The lease says what we saw there: nothing, or our own old commit.
        git("push", "-q", f"--force-with-lease=refs/heads/{branch}:{left or ''}", "origin",
            f"{commit}:refs/heads/{branch}", timeout=60)
    git("checkout", "-q", "-f", "--detach", source_branch())

    def gh(*args):
        code, out, err = run([tool("gh"), *args], 60)
        if code:
            status = re.search(r"HTTP (\d{3})", err)
            raise Silent(f"gh {args[0]} {args[1]}: {f'HTTP {status[1]}' if status else f'exit {code}'}")
        return out.strip()

    gh("label", "create", "upstream", "--repo", REPOSITORY, "--force", "--color", "5319e7",
       "--description", "A new upstream version")
    return gh("pr", "create", "--repo", REPOSITORY, "--base", "main", "--head", branch,
              "--title", f"Upstream {platform} {tag}", "--label", "upstream", "--body-file", str(text))


def propose(platform, argv):
    def expired():
        print("propose ran out of time; run it again")
        return 1

    try:
        limit(900, expired)
        if not own():
            print("this checkout is not the watch's own; nothing was done (see README.md)")
            return 1
        lock = locked()
        if lock is None:
            print("another run of the watch is working; nothing was done")
            return 1
        if not refreshed(argv):
            print("our repository does not answer; nothing was done")
            return 1
        # What `look` found is found again here: nothing is handed over in a file.
        found = find(True, dict(load_state().get("unready", {})), time.time())
        proposal = next((one for one in found["proposals"] if one["platform"] == platform), None)
        if proposal is None:
            if platform in found["open"]:
                tag, n = found["open"][platform]
                print(f"already open for {platform} {tag}: {GITHUB}{REPOSITORY}/pull/{n}")
                return 0
            for line in [line for _, line in found["news"]] + found["waiting"] + list(found["silent"].values()):
                print(line)
            print(f"nothing to propose for {platform}")
            return 1
        print(open_pull_request(proposal, found))
        return 0
    except (Silent, Refused) as error:
        print(f"not finished: {error}; run it again")
        return 1


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("look", help="say whether there is something to do; changes nothing on GitHub")
    commands.add_parser("propose", help="open the pull request").add_argument("platform", choices=PINS)
    args = parser.parse_args(argv)
    return look(argv) if args.command == "look" else propose(args.platform, argv)
