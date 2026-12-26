#!/usr/bin/env python3
"""Compare the world as it is now with our pins: `python3 -I tools/watch.py look`, or `... propose mac|phone`.

`look` changes nothing on GitHub: exit 0 wakes somebody, 1 is quiet. `propose` opens one pull request. Neither
merges, signs or runs anything of upstream's, and upstream's words are only data.

Nothing is remembered but the time of the last complete look (an empty file beside the checkout): what is
unresolved is found again next time. Our pins and skip.txt are read from GitHub at the commit main names, never
from the checkout. The checkout never updates itself; `look` says when main has another watch.
"""
import base64
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = "nomadhouse-ai/team-chat-builds"
URL = f"https://github.com/{REPOSITORY}"
REF = "refs/heads/rehearsal/watch"
UPSTREAM = {"mac": "https://github.com/block/buzz-app", "phone": "https://github.com/block/buzz-mobile"}
PINS = {"mac": "mac/upstream.json", "phone": "upstream.json"}
TAG = {"mac": re.compile(r"v\d+\.\d+\.\d+"), "phone": re.compile(r"mobile-v\d+\.\d+\.\d+-rc\.\d+")}
# Where a security advisory can appear: the two apps and the server they talk to.
ADVISED = ("block/buzz-app", "block/buzz-mobile", "block/buzz")
STORE_ID = "xyz.block.buzz.mobile"
SHA = re.compile(r"[0-9a-f]{40}")
URGENT = re.compile(r"\b(CVE(?:-\d{4}-\d+)?|GHSA(?:-\w{4}){3}|security|vulnerabilit(?:y|ies))\b", re.I)
LIMIT = 59000  # characters of a pull request's text


class Silent(Exception):
    """No answer, or one in a shape we do not know."""


class Missing(Silent):
    """GitHub says there is no such thing."""


ODD = (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError)


def need(condition, what="unexpected shape"):
    if not condition:
        raise Silent(what)


def run(*argv, timeout=20):
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
    env["PATH"] = env.get("PATH", os.defpath) + ":/opt/homebrew/bin:/usr/local/bin"
    # Files, not pipes: a helper that outlives a stopped program cannot keep us waiting.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            code = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=env, cwd="/",
                                  timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            raise Silent(f"{argv[0]}: no answer in {timeout} s") from None
        out.seek(0)
        err.seek(0)
        return code, out.read().decode(errors="replace"), err.read().decode(errors="replace")


def git(*args, timeout=20):
    route = os.environ.get("WATCH_GIT_RESOLVE")  # an optional fixed address for github.com, host:port:address
    options = ["-c", f"http.curloptResolve={route}"] if route else []
    code, out, _ = run("git", *options, "-c", "core.hooksPath=/dev/null", *args, timeout=timeout)
    need(not code, f"git exit {code}")
    return out


def gh(endpoint, paged=False):
    code, out, err = run("gh", "api", *(["--paginate", "--slurp"] if paged else []), endpoint)
    if code:
        status = re.search(r"HTTP (\d{3})", err)
        kind = Missing if status and status[1] == "404" else Silent
        raise kind(f"HTTP {status[1]}" if status else f"gh exit {code}")
    data = json.loads(out)
    if not paged:
        return data
    need(isinstance(data, list) and data and all(isinstance(page, list) for page in data), "no page in the answer")
    return [entry for page in data for entry in page]


def ref_commit(ref):
    """The commit of exactly this ref of ours."""
    reply = gh(f"repos/{REPOSITORY}/git/ref/{ref[len('refs/'):]}")
    need(reply["ref"] == ref and reply["object"]["type"] == "commit" and SHA.fullmatch(reply["object"]["sha"]))
    return reply["object"]["sha"]


def file_at(commit, path):
    reply = gh(f"repos/{REPOSITORY}/contents/{path}?ref={commit}")
    need(reply["encoding"] == "base64")
    return base64.b64decode(reply["content"])


def pinned(commit, platform):
    """The pin a commit of ours holds; None inside when it has no such file or it is not JSON."""
    try:
        return {"pin": json.loads(file_at(commit, PINS[platform]))}
    except (Missing, ValueError):
        return {"pin": None}


def pin_of(text, platform):
    pin = json.loads(text)
    need(pin["repository"] == UPSTREAM[platform] and TAG[platform].fullmatch(pin["tag"]))
    need(SHA.fullmatch(pin["commit"]))
    return pin


def tags_of(repository):
    found = {}
    for line in git("ls-remote", "--tags", "--", repository).splitlines():
        commit, ref = line.split("\t")
        need(SHA.fullmatch(commit) and ref.startswith("refs/tags/"))
        # "^{}", the commit an annotated tag names, follows the tag's own line and replaces it.
        found[ref[len("refs/tags/"):].removesuffix("^{}")] = commit
    need(found, "no tags")
    return found


def dates(repository, tags):
    """For each tag: when it was made and when its commit was."""
    with tempfile.TemporaryDirectory() as bare:
        git("init", "-q", "--bare", bare)
        git("-C", bare, "fetch", "-q", "--depth", "1", "--filter=tree:0", "--no-tags", "--", repository,
            *[f"refs/tags/{tag}:refs/tags/{tag}" for tag in tags], timeout=40)
        shape = "%(refname:strip=2)%09%(creatordate:unix)%09%(committerdate:unix)%(*committerdate:unix)"
        listed = git("-C", bare, "for-each-ref", f"--format={shape}", "refs/tags/")
    found = {tag: (int(made), int(of)) for tag, made, of in (line.split("\t") for line in listed.splitlines())}
    need(all(tag in found for tag in tags), "a tag without a date")
    return found


def store():
    address = f"https://itunes.apple.com/lookup?bundleId={STORE_ID}&country=us"
    code, out, _ = run("curl", "-fsS", "--max-time", "15", address)
    need(not code, f"curl exit {code}")
    result = json.loads(out)["results"][0]
    need(result["bundleId"] == STORE_ID and re.fullmatch(r"\d+\.\d+\.\d+", result["version"]))
    released = datetime.fromisoformat(result["currentVersionReleaseDate"].replace("Z", "+00:00"))
    need(released.tzinfo)
    return result["version"], released.timestamp()


def release(platform, tag):
    """The release of exactly this tag, or False when there is none."""
    try:
        reply = gh(f"repos/{UPSTREAM[platform].removeprefix('https://github.com/')}/releases/tags/{tag}")
    except Missing:
        return False
    need(reply["tag_name"] == tag and reply["draft"] in (True, False) and isinstance(reply["assets"], list))
    return reply


def advisories(name):
    listed = gh(f"repos/{name}/security-advisories?state=published&per_page=100", paged=True)
    found = [entry["ghsa_id"] for entry in listed]
    need(all(re.fullmatch(r"GHSA(-[0-9a-z]{4}){3}", one) for one in found))
    return found


def pulls():
    """(number, state, branch, commit) of every pull request to main from our own repository."""
    found = []
    for entry in gh(f"repos/{REPOSITORY}/pulls?state=all&base=main&per_page=100", paged=True):
        head, repo = entry["head"], entry["head"]["repo"]
        need(entry["state"] in ("open", "closed") and SHA.fullmatch(head["sha"]))
        if repo and repo["full_name"] == REPOSITORY and entry["base"]["ref"] == "main":
            found.append((entry["number"], entry["state"], head["ref"], head["sha"]))
    return found


def numbers(tag):
    return tuple(map(int, re.findall(r"\d+", tag)))


def above(platform, tag, pins, skip):
    """Whether this tag is a version after our pin that skip.txt does not leave out."""
    if not TAG[platform].fullmatch(tag) or numbers(tag)[:3] <= numbers(pins[platform]["tag"])[:3]:
        return False
    return (platform, tag if platform == "mac" else ".".join(map(str, numbers(tag)[:3]))) not in skip


def newest_mac(pins, tags, skip):
    """The highest ready version or None, the tags above it without an image, and what is odd."""
    unready, odd = [], []
    for tag in sorted((tag for tag in tags if above("mac", tag, pins, skip)), key=numbers, reverse=True):
        reply, wanted = release("mac", tag), f"Buzz_{tag[1:]}_aarch64.dmg"
        images = reply["assets"] if reply and not reply["draft"] else []
        image = next((one for one in images if one["name"] == wanted and one["state"] == "uploaded"), None)
        if not image:
            unready.append(tag)
            continue
        url, digest = image["browser_download_url"], str(image["digest"])
        good = url == f"{UPSTREAM['mac']}/releases/download/{tag}/{wanted}"
        if not (good and re.fullmatch("sha256:[0-9a-f]{64}", digest)):
            odd.append(f"mac {tag}: the image has an unexpected address or no SHA-256")
            continue
        pin = dict(pins["mac"], tag=tag, commit=tags[tag], stock={"url": url, "sha256": digest[7:]})
        return {"pin": pin, "notes": reply.get("body") or ""}, unready, odd
    return None, unready, odd


def new_phone(pins, tags, skip, version, released):
    """A new App Store version means the last rc of it made before it came out."""
    theirs = numbers(version)
    if theirs <= numbers(pins["phone"]["tag"])[:3] or ("phone", version) in skip:
        return None, []
    found = [tag for tag in tags if TAG["phone"].fullmatch(tag) and numbers(tag)[:3] == theirs]
    made = dates(UPSTREAM["phone"], found) if found else {}
    before = [tag for tag in found if made[tag][0] <= released]
    if not before:
        return None, [f"phone: the App Store has {version} and there is no rc of it made before that"]
    tag = max(before, key=lambda one: (made[one][0], numbers(one)))
    return {"pin": dict(pins["phone"], tag=tag, commit=tags[tag]), "notes": None}, []


def find():
    """`wake`: what only a person's act ends. `proposals`: by platform, with `open` when it has a pull request."""
    wake, told, silent, proposals, urgent = [], [], [], {}, []
    found = {"wake": wake, "told": told, "silent": silent, "proposals": proposals, "urgent": urgent}

    def ask(what, action, *args):
        for _ in range(3):
            try:
                return action(*args)
            except Silent as error:
                why = str(error)
            except ODD:
                why = "unexpected shape"
        silent.append(f"{what}: {why}")

    commit = found["main"] = ask("our main", ref_commit, REF)
    mine = ("tools/watch.py", "tools/risk.py")
    ours = commit and ask("our files", lambda: {
        path: file_at(commit, path) for path in (*PINS.values(), "skip.txt", *mine)})
    pins = ours and ask("our pins", lambda: {p: pin_of(ours[PINS[p]], p) for p in PINS})
    if not pins:
        return found
    if any(ours[path] != (ROOT / path).read_bytes() for path in mine):
        wake.append("the watch on this Mac is older than main")
    skip = set()
    for number, line in enumerate(ours["skip.txt"].decode(errors="replace").splitlines(), 1):
        parts = line.split(None, 2)
        if parts and not line.startswith("#"):
            if len(parts) == 3 and parts[0] in ("mac", "phone", "advisory"):
                skip.add((parts[0], parts[1]))
            else:
                wake.append(f"skip.txt line {number}: needs platform, what and the reason")
    for name in ADVISED:
        for ghsa in ask(f"advisories of {name}", advisories, name) or []:
            if ("advisory", ghsa) not in skip:
                urgent.append(ghsa)
                wake.append(f"advisory {ghsa} ({name}) is not in skip.txt")

    tags = {p: ask(f"tags of {UPSTREAM[p]}", tags_of, UPSTREAM[p]) for p in PINS}
    sound = {p: bool(tags[p]) and tags[p].get(pins[p]["tag"]) == pins[p]["commit"] for p in PINS}
    wake += [f"the pinned tag {pins[p]['tag']} of {UPSTREAM[p]} has moved or is gone"
             for p in PINS if tags[p] and not sound[p]]
    requests, shop, new = ask("our pull requests", pulls), ask("App Store", store), {}
    if all(sound.values()):  # a moved tag stops both platforms
        mac = ask("releases of the Mac app", newest_mac, pins, tags["mac"], skip)
        if mac:
            new["mac"], unready, odd = mac
            wake += odd
            made = unready and ask("dates of Mac tags", dates, UPSTREAM["mac"], unready)
            for tag in unready:
                late = made and time.time() - made[tag][1] > 24 * 3600
                (wake if late else told).append(f"mac {tag} has no disk image in a published release")
        phone = shop and ask("dates of the phone's tags", new_phone, pins, tags["phone"], skip, *shop)
        if phone:
            new["phone"], odd = phone
            wake += odd
    if requests is None:
        return found

    named = [(n, state, match[1], match[2], sha) for n, state, branch, sha in requests
             if (match := re.fullmatch(r"upstream/(mac|phone)-(.+?)(?:-[0-9a-f]{7})?", branch))]
    opened = {(p, tag) for _, state, p, tag, _ in named if state == "open"}
    closed = {(p, tag) for _, state, p, tag, _ in named if state == "closed"} - opened
    wake += [f"pull request #{n} for {p} {tag} was closed without a line in skip.txt"
             for n, state, p, tag, _ in named if (p, tag) in closed and above(p, tag, pins, skip)]
    for p, one in new.items():
        if not one:
            continue
        tag = one["pin"]["tag"]
        for n, state, _, sha in requests:
            if state == "open":
                # Open means the whole pin: repository, tag, commit and, for the Mac, the image.
                has = ask(f"pin of pull request #{n}", pinned, sha, p)
                if not has:
                    return found
                if has["pin"] == one["pin"]:
                    one["open"] = n
        if "open" in one:
            told.append(f"open: {p} {tag} is pull request #{one['open']}")
        elif (p, tag) in closed:
            continue
        else:
            wake.append(f"propose {p}: {tag} (we are on {pins[p]['tag']})")
            wake += [f"pull request #{n} is open for {p} {tag} with another pin"
                     for n, state, q, t, _ in named if state == "open" and (q, t) == (p, tag)]
        proposals[p] = dict(one, was=pins[p])
    return found


def look():
    kept = ROOT.parent / "looked"
    try:
        age = time.time() - kept.stat().st_mtime
    except FileNotFoundError:
        age = None
    found = find()
    wake = found["wake"]
    if age is None or not 0 <= age <= 3 * 3600:
        wake.append("alarm: no complete look in the last 3 hours (or this is the first)")
    for line in wake + found["told"] + [f"silent: {why}" for why in found["silent"]]:
        print(line)
    if not wake:
        print("quiet")
    sys.stdout.flush()
    if not found["silent"]:
        kept.touch()
    return 0 if wake else 1


def describe(found, platform, one, ours, folder):
    """Keep the difference and the report beside the checkout; return the pull request's text."""
    tag, old, new = one["pin"]["tag"], one["was"]["commit"], one["pin"]["commit"]
    spec = importlib.util.spec_from_file_location("risk", Path(__file__).resolve().with_name("risk.py"))
    risk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(risk)
    with tempfile.TemporaryDirectory() as bare:
        git("init", "-q", "--bare", bare)
        git("-C", bare, "fetch", "-q", "--depth", "1", "--no-tags", "--", UPSTREAM[platform], old, new, timeout=600)
        git("-C", bare, "diff", "--no-ext-diff", "--no-textconv", f"--output={folder / 'upstream.diff'}", old, new,
            "--", timeout=300)
        counted = risk.assess(Path(bare), old, new, *risk.ours(ours, platform))
    (folder / "report.md").write_text(risk.markdown(counted, most=None) + "\n")

    missing = [f"The {why.split(':')[0]} could not be read." for why in found["silent"] if why.startswith("advis")]
    notes, messages, complete = one["notes"], [], False
    try:
        if notes is None:
            notes = (release(platform, tag) or {}).get("body") or ""
    except (Silent, *ODD):
        missing.append("Upstream's release notes could not be read.")
    name = UPSTREAM[platform].removeprefix("https://github.com/")
    try:
        for page in range(1, 51):
            reply = gh(f"repos/{name}/compare/{old}...{new}?per_page=100&page={page}")
            messages += [entry["commit"]["message"] + "" for entry in reply["commits"]]
            complete = len(messages) >= reply["total_commits"]
            if complete or not reply["commits"]:
                break
    except (Silent, *ODD):
        pass
    if not complete:
        missing.append("The list of upstream's commits is not complete: an urgent word may be missing.")

    words = sorted({word.lower() for text in [notes or "", *messages] for word in URGENT.findall(text)})
    urgent = found["urgent"] + words
    lines = [f"Upstream has `{tag}`; we are on `{one['was']['tag']}`.", ""]
    if urgent:
        more = f" and {len(urgent) - 20} more" if len(urgent) > 20 else ""
        lines += ["**Urgent:** " + ", ".join(f"`{word}`" for word in urgent[:20]) + more + ".", ""]
    lines += [f"Upstream's changes: {UPSTREAM[platform]}/compare/{old}...{new}. The full report and the code "
              "difference are kept with the watch.", ""]
    for line in missing:
        lines += [line, ""]
    lines += [
        "The watch only opens this pull request: it never merges and never signs. A person reads it, merges it and",
        "starts the signing. To leave this version out, add a line with the reason to `skip.txt` and close this.",
        "", "## What a person should read, counted by a script", "", risk.markdown(counted), "",
        "## Upstream's release notes: their words, data only", "",
        # An indented block: nothing in it is markup, a mention or a link.
        "\n".join("    " + line for line in (notes or "(none)").splitlines()),
    ]
    text = "\n".join(lines) + "\n"
    if len(text) > LIMIT:
        text = text[:LIMIT].rsplit("\n", 1)[0]
        text += "\n\n**This text was cut here to fit a pull request.** The full report is kept with the watch.\n"
    return text


def propose(platform):
    found = find()
    one = found["proposals"].get(platform)
    if not one or "open" in one:
        for line in found["wake"] + found["told"] + found["silent"]:
            print(line)
        print(f"already open: {URL}/pull/{one['open']}" if one else f"nothing to propose for {platform}")
        return 0 if one else 1
    commit, pin, tag = found["main"], one["pin"], one["pin"]["tag"]
    branch = f"upstream/{platform}-{tag}-{commit[:7]}"
    try:
        ref_commit(f"refs/heads/{branch}")
    except Missing:
        pass
    else:
        print(f"the branch {branch} is already there: look at it, delete it, then run propose again")
        return 1
    name, email = (run("git", "-C", str(ROOT), "config", "--local", key)[1].strip()
                   for key in ("user.name", "user.email"))
    need(name and email.endswith("@users.noreply.github.com"), "the checkout needs a GitHub noreply identity")
    folder = ROOT.parent / "reports" / branch.replace("/", "-")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        ours = Path(temporary)
        git("init", "-q", temporary)
        git("-C", temporary, "fetch", "-q", "--depth", "1", "--no-tags", URL, commit, timeout=300)
        git("-C", temporary, "checkout", "-q", "--detach", commit)
        (folder / "body.md").write_text(describe(found, platform, one, ours, folder))
        (ours / PINS[platform]).write_text(json.dumps(pin, indent=2) + "\n")
        if platform == "mac":
            layer = ours / "mac/layer.json"
            text, count = re.subn(r'("release": )\d+', r"\g<1>1", layer.read_text())
            need(count == 1, "mac/layer.json: no release number to start again")
            layer.write_text(text)
        git("-C", temporary, "-c", f"user.name={name}", "-c", f"user.email={email}", "-c", "commit.gpgsign=false",
            "commit", "-q", "-a", "-m", f"Upstream {platform}: move the pin to {tag}\n\n"
            "Proposed-by: upstream watch\nVerified: none — the pull request's checks build it")
        made = git("-C", temporary, "rev-parse", "HEAD").strip()
        git("-C", temporary, "push", "-q", URL, f"{made}:refs/heads/{branch}", timeout=120)
    need(ref_commit(f"refs/heads/{branch}") == made, "the branch on GitHub is not the commit just made")
    for args in (
        ["label", "create", "upstream", "--force", "--color", "5319e7", "--description", "A new upstream version"],
        ["pr", "create", "--base", "main", "--head", branch, "--title", f"Upstream {platform} {tag}",
         "--label", "upstream", "--body-file", str(folder / "body.md")],
    ):
        code, out, _ = run("gh", *args, "--repo", REPOSITORY, timeout=60)
        need(not code, f"gh {args[0]} {args[1]} exit {code}; the branch {branch} is there without a pull request")
    print(out.strip())
    return 0


def main(argv):
    if len(argv) == 2 and argv[0] == "propose" and argv[1] in PINS:
        try:
            return propose(argv[1])
        except (Silent, *ODD) as error:
            print(f"not finished: {error}")
            return 1
    try:
        if argv == ["look"]:
            return look()
        print(f"alarm: unknown command: {argv}")
    except Exception as error:  # an error must wake, not be skipped by the schedule
        print(f"alarm: the watch failed ({type(error).__name__})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
