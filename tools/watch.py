#!/usr/bin/env python3
"""Look for a new upstream version and say what to propose. Runs no upstream code.

A source that does not answer is an alarm, never "nothing new". Upstream's words are only
data: they can mark a version as urgent, and they change nothing else.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GITHUB = "https://github.com/"
MAC_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
PHONE_TAG = re.compile(r"mobile-v(\d+)\.(\d+)\.(\d+)-rc\.(\d+)")
STORE_ID = "xyz.block.buzz.mobile"
# Where a security advisory can appear: the two apps and the server they talk to.
ADVISED = ("block/buzz-app", "block/buzz-mobile", "block/buzz")
URGENT = re.compile(r"\b(CVE(?:-\d{4}-\d+)?|GHSA(?:-\w{4}){3}|security|vulnerabilit(?:y|ies))\b", re.I)


class Silent(Exception):
    """A source did not answer, or answered nothing."""


class Refused(Exception):
    pass


def slug(repository):
    return repository.removeprefix(GITHUB).removesuffix(".git")


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def answered(value, what):
    if value is None:
        raise Silent(what)
    return value


class Recorded:
    """Answers written down in a test."""

    def __init__(self, data):
        self.data = data

    def tags(self, repository):
        found = self.data["tags"].get(repository)
        if not found:
            raise Silent(f"tags of {repository}")
        return found

    def date(self, repository, tag):
        return answered(self.data["dates"].get(tag), f"date of {tag}")

    def store(self):
        return answered(self.data["store"], "App Store")

    def releases(self, name):
        return answered(self.data["releases"].get(name), f"releases of {name}")

    def advisories(self, name):
        return answered(self.data["advisories"].get(name), f"advisories of {name}")

    def commits(self, name, old, new):
        return self.data["commits"].get(name, [])

    def proposed(self, branch):
        return branch in self.data.get("branches", [])


class Live:
    def git(self, *args, what):
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *args], capture_output=True, text=True, timeout=600
        )
        if result.returncode:
            raise Silent(f"{what}: {result.stderr.strip()[-300:]}")
        return result.stdout

    def fetch_json(self, url, what, token=False):
        headers = {"User-Agent": "team-chat-builds-watch", "Accept": "application/json"}
        if token and os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as reply:
                return json.load(reply)
        except (OSError, ValueError) as error:
            raise Silent(f"{what}: {error}") from None

    def tags(self, repository):
        found = {}
        for line in self.git("ls-remote", "--tags", repository, what=f"tags of {repository}").splitlines():
            commit, ref = line.split("\t")
            name = ref.removeprefix("refs/tags/")
            # "^{}" is the commit an annotated tag names; it follows the tag's own line.
            found[name.removesuffix("^{}")] = commit
        if not found:
            raise Silent(f"tags of {repository}")
        return found

    def date(self, repository, tag):
        with tempfile.TemporaryDirectory() as folder:
            ref = f"refs/tags/{tag}"
            self.git("init", "-q", "--bare", folder, what=tag)
            self.git(
                "-C", folder, "fetch", "-q", "--depth", "1", "--filter=tree:0", "--no-tags",
                repository, f"{ref}:{ref}", what=f"date of {tag}",
            )
            found = self.git("-C", folder, "for-each-ref", "--format=%(creatordate:iso-strict)", ref, what=tag)
        if not found.strip():
            raise Silent(f"date of {tag}")
        return found.strip()

    def store(self):
        reply = self.fetch_json(f"https://itunes.apple.com/lookup?bundleId={STORE_ID}&country=us", "App Store")
        try:
            result = reply["results"][0]
            return {"version": result["version"], "released": result["currentVersionReleaseDate"]}
        except (KeyError, IndexError, TypeError):
            raise Silent("App Store: no such app in the answer") from None

    def releases(self, name):
        return self.fetch_json(f"https://api.github.com/repos/{name}/releases?per_page=30", f"releases of {name}", True)

    def advisories(self, name):
        url = f"https://api.github.com/repos/{name}/security-advisories?state=published&per_page=30"
        return self.fetch_json(url, f"advisories of {name}", True)

    def commits(self, name, old, new):
        reply = self.fetch_json(f"https://api.github.com/repos/{name}/compare/{old}...{new}", f"commits of {name}", True)
        return [entry["commit"]["message"] for entry in reply.get("commits", [])]

    def proposed(self, branch):
        listed = self.git("-C", str(ROOT), "ls-remote", "origin", f"refs/heads/{branch}", what="our branches")
        return bool(listed.strip())


def skipped(root):
    """skip.txt: platform (mac, phone or advisory), what, and why."""
    found = set()
    for line in (root / "skip.txt").read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(None, 2)
        if len(parts) < 3 or parts[0] not in ("mac", "phone", "advisory"):
            raise Refused(f"skip.txt: needs platform, what and the reason: {line!r}")
        found.add((parts[0], parts[1]))
    return found


def pin_of(root, platform):
    return json.loads((root / ("mac/upstream.json" if platform == "mac" else "upstream.json")).read_text())


def check_pin(tags, pin):
    if tags.get(pin["tag"]) != pin["commit"]:
        raise Refused(
            f"the pinned tag {pin['tag']} of {slug(pin['repository'])} now points to "
            f"{tags.get(pin['tag'], 'nothing')}, pinned {pin['commit']}"
        )


def number(tag, pattern):
    return tuple(int(part) for part in pattern.fullmatch(tag).groups())


def new_mac(sources, pin, skip, waiting):
    """The highest stable tag above ours, once its release has the disk image."""
    repository = pin["repository"]
    tags = sources.tags(repository)
    check_pin(tags, pin)
    ours = number(pin["tag"], MAC_TAG)
    above = [
        tag for tag in tags
        if MAC_TAG.fullmatch(tag) and number(tag, MAC_TAG) > ours and ("mac", tag) not in skip
    ]
    if not above:
        return None
    tag = max(above, key=lambda name: number(name, MAC_TAG))
    release = next((r for r in sources.releases(slug(repository)) if r["tag_name"] == tag), None)
    version = tag.removeprefix("v")
    wanted = f"Buzz_{version}_aarch64.dmg"
    asset = next((a for a in (release or {}).get("assets", []) if a["name"] == wanted), None)
    if release is None or asset is None:
        waiting.append(f"mac {tag}: its release does not have {wanted} yet")
        return None
    url, digest = asset.get("browser_download_url", ""), asset.get("digest") or ""
    if url != f"{repository}/releases/download/{tag}/{wanted}" or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise Refused(f"mac {tag}: the release image has an unexpected address or no SHA-256")
    return {
        "platform": "mac", "tag": tag, "commit": tags[tag], "version": version,
        "notes": release.get("body") or "", "stock": {"url": url, "sha256": digest.removeprefix("sha256:")},
    }


def new_phone(sources, pin, skip, waiting):
    """A new App Store version means the last rc of it made before it came out."""
    repository = pin["repository"]
    tags = sources.tags(repository)
    check_pin(tags, pin)
    store = sources.store()
    version = store["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise Refused(f"phone: the App Store version {version!r} is not X.Y.Z")
    ours = number(pin["tag"], PHONE_TAG)[:3]
    theirs = tuple(int(part) for part in version.split("."))
    if theirs <= ours or ("phone", version) in skip:
        return None
    released = when(store["released"])
    candidates = [tag for tag in tags if PHONE_TAG.fullmatch(tag) and number(tag, PHONE_TAG)[:3] == theirs]
    made = {tag: when(sources.date(repository, tag)) for tag in candidates}
    before = [tag for tag in candidates if made[tag] <= released]
    if not before:
        raise Refused(f"phone: the App Store has {version} and there is no rc of it made before that")
    tag = max(before, key=lambda name: (made[name], number(name, PHONE_TAG)))
    release = next((r for r in sources.releases(slug(repository)) if r["tag_name"] == tag), {})
    return {
        "platform": "phone", "tag": tag, "commit": tags[tag], "version": version,
        "notes": release.get("body") or "",
    }


def new_advisories(sources, root, skip):
    """Advisories published after the release we are on."""
    pin = pin_of(root, "mac")
    ours = next((r for r in sources.releases(slug(pin["repository"])) if r["tag_name"] == pin["tag"]), None)
    since = when(ours["published_at"] if ours else sources.date(pin["repository"], pin["tag"]))
    return [
        f"{advisory['ghsa_id']} ({name})"
        for name in ADVISED
        for advisory in sources.advisories(name)
        if when(advisory["published_at"]) > since and ("advisory", advisory["ghsa_id"]) not in skip
    ]


def look(sources, root):
    proposals, alarms, waiting = [], [], []
    try:
        skip = skipped(root)
    except (Refused, OSError) as error:
        return {"proposals": [], "alarms": [str(error)], "waiting": []}

    def guarded(what, action):
        try:
            return action()
        except Silent as error:
            alarms.append(f"unknown, no answer: {error}")
        except Refused as error:
            alarms.append(str(error))
        return None

    advisories = guarded("advisories", lambda: new_advisories(sources, root, skip)) or []
    for platform, find in (("mac", new_mac), ("phone", new_phone)):
        def propose():
            pin = pin_of(root, platform)
            found = find(sources, pin, skip, waiting)
            if found is None:
                return None
            found["branch"] = f"upstream/{platform}-{found['tag']}"
            if sources.proposed(found["branch"]):
                return None
            name = slug(pin["repository"])
            words = [found["notes"], *sources.commits(name, pin["commit"], found["commit"])]
            found["urgent"] = sorted({match.lower() for text in words for match in URGENT.findall(text)})
            found["urgent"] += advisories
            found["previous"] = {"tag": pin["tag"], "commit": pin["commit"]}
            found["repository"] = pin["repository"]
            found["compare"] = f"{pin['repository']}/compare/{pin['commit']}...{found['commit']}"
            return found

        if found := guarded(platform, propose):
            proposals.append(found)
    # Without a new version to carry them, advisories are news a person must get on their own.
    if advisories and not proposals:
        alarms.append(f"security advisory newer than our pin: {', '.join(advisories)}")
    return {"proposals": proposals, "alarms": alarms, "waiting": waiting}


def pin(root, proposal):
    """Move our pin to the proposed version."""
    path = root / ("mac/upstream.json" if proposal["platform"] == "mac" else "upstream.json")
    data = json.loads(path.read_text())
    data["tag"], data["commit"] = proposal["tag"], proposal["commit"]
    if proposal["platform"] == "mac":
        data["stock"] = proposal["stock"]
        layer = root / "mac/layer.json"
        text, count = re.subn(r'("release": )\d+', r"\g<1>1", layer.read_text())
        if count != 1:
            raise Refused("mac/layer.json: no release number to start again")
        layer.write_text(text)
    path.write_text(json.dumps(data, indent=2) + "\n")


def quoted(text, limit=20000):
    """An indented block: nothing in it is markup, a mention or a link."""
    return "\n".join("    " + line for line in text[:limit].splitlines())


def body(proposal, report):
    lines = [
        f"Upstream has `{proposal['tag']}`; we are on `{proposal['previous']['tag']}`.",
        "",
    ]
    if proposal["urgent"]:
        lines += ["**Urgent:** " + ", ".join(f"`{word}`" for word in proposal["urgent"]) + ".", ""]
    lines += [
        f"Upstream's changes: {proposal['compare']} (also attached to the watch run as `upstream.diff`).",
        "",
        "## What a person should read, counted by a script",
        "",
        report[:30000],
        "",
        "## Upstream's release notes: their words, data only",
        "",
        quoted(proposal["notes"] or "(none)"),
        "",
        "The watch only opens this pull request. A person reads it, merges it and starts the signing; to leave",
        "this version out, add a line with the reason to `skip.txt` and close the pull request.",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("look").add_argument("--out", type=Path, required=True)
    for name, arguments in {"pin": ["report", "platform"], "body": ["report", "platform", "risk"]}.items():
        command = commands.add_parser(name)
        for argument in arguments:
            command.add_argument(argument)
    args = parser.parse_args()

    if args.command == "look":
        report = look(Live(), ROOT)
        args.out.write_text(json.dumps(report, indent=2))
        for kind in ("alarms", "waiting"):
            for line in report[kind]:
                print(("::error::" if kind == "alarms" else "") + line.replace("\n", " "))
        platforms = [proposal["platform"] for proposal in report["proposals"]]
        print("to propose:", ", ".join(platforms) or "nothing")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                out.write(f"platforms={json.dumps(platforms)}\n")
        return 2 if report["alarms"] else 0

    report = json.loads(Path(args.report).read_text())
    proposal = next(p for p in report["proposals"] if p["platform"] == args.platform)
    if args.command == "pin":
        pin(ROOT, proposal)
        print(proposal["branch"])
    else:
        print(body(proposal, Path(args.risk).read_text()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
