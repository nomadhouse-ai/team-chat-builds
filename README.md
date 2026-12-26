# team-chat-builds

Builds our team chat apps, NomadHub, from [block/buzz-mobile](https://github.com/block/buzz-mobile) (iPhone)
and [block/buzz-app](https://github.com/block/buzz-app) (Mac), both Apache-2.0, and a thin layer of our own.
Not affiliated with Block. No upstream code is stored here, beyond the lines our patches quote.

| What | Where |
|---|---|
| Pinned upstream tag and commit | `upstream.json` |
| Every string, picture and file we replace or add, the push gateway | `mobile/layer.json`, files in `mobile/files/` |
| Our differences in upstream's code | `mobile/nomadhub.patch`; their test in `mobile/tests.patch` |
| Build (unsigned) | `.github/workflows/build-ios.yml` |
| Tests | `test/apply.test` |

## Move to a new upstream tag

1. Find the commit behind the tag (take the `^{}` line if there is one):
   `git ls-remote https://github.com/block/buzz-mobile 'refs/tags/TAG*'`
2. Put the tag and the full SHA into `upstream.json` and open a pull request.
3. A red build names the file that no longer fits: a line we expect, a file we replace whole
   (`replace` holds its SHA-256) or a patch. Read what upstream changed, then update
   `mobile/layer.json` or the patch. To try it locally against a checkout of the new tag:
   `UPSTREAM_DIR=/path/to/checkout test/apply.test`

The build first adds our tests to upstream's code and requires them to fail, then applies the
rest of the layer and requires them to pass.

## Check where a build came from

Builds from `main` carry a GitHub provenance attestation. Download the `nomadhub-app` artifact, then:

```sh
shasum -a 256 -c SHA256SUMS
gh attestation verify NomadHub.app.zip --repo nomadhouse-ai/team-chat-builds \
  --signer-workflow nomadhouse-ai/team-chat-builds/.github/workflows/build-ios.yml \
  --source-ref refs/heads/main --source-digest COMMIT --deny-self-hosted-runners
```

`COMMIT` is the commit of this repository that was built. The app is unsigned and does not install as is.

## Icon and pictures

To change the icon, replace the three PNG files in `mobile/files/ios/Runner/Assets.xcassets/AppIcon.appiconset/`
(light, dark, tinted): 1024×1024, no alpha. The launch image and the welcome pictures are in `mobile/files/` too.

## Mac

| What | Where |
|---|---|
| Pinned upstream tag and commit | `mac/upstream.json` |
| Our differences in upstream's code | `mac/nomadhub.patch`; their tests in `mac/tests.patch` |
| Files we replace or add, build settings, update addresses | `mac/layer.json`, files in `mac/files/` |
| Public key that updates must be signed with | `mac/updater.pub` |
| Build (unsigned, Apple Silicon) | `.github/workflows/build-mac.yml` |
| Tests | `test/mac.test` |

A patch that no longer fits, or a change in a file we replace whole, makes the build red and names the file.
The build first adds our tests to upstream's code and requires them to fail, then applies the rest of the layer.
Upstream's tests of what NomadHub refuses (program approvals, two that need an outside plugin) are skipped
on the command line.

To move to a new upstream tag, change `mac/upstream.json`, set `release` in `mac/layer.json` back to 1, and
run `UPSTREAM_DIR=/path/to/checkout test/mac.test`. For another release on the same tag, raise `release`:
the version is `X.Y.(Z×100+release)`, so 1.0.22 gives 1.0.2201.

After the build, `mac-run` starts the app on another fresh machine with a key made there (`tools/mac_run.py`):
it copies the key from Buzz's record, refuses programs, survives a Sign out in Buzz, runs no plugin from the
data folder while stock Buzz does, and asks no address that is switched off. The app is signed ad hoc there
with our rights file, so this says nothing about how the Keychain treats a Developer ID signature.

## Trying the signed release before anyone's Mac

`trial-mac` runs the signed disk image beside stock Buzz on a throwaway machine with a temporary key. It can
be started once it is on `main` (GitHub's rule for hand-started workflows):

```sh
gh workflow run trial-mac.yml -f dmg_url=ADDRESS -f dmg_sha256=SHA256
```

The address is masked in the log. The report (`report.json`) lists what was checked, what macOS asked, and the
steps a person still has to do.

## Which pull requests build what

A pull request that touches only the phone's files leaves the Mac jobs' heavy steps out, and the other way
round; the checks still report green (`tools/affected.py`). Shared and new files build both. A push to `main`
and a run started by hand always build both, because signing takes the archive of the last green run on `main`.

## Watching upstream

The watch is a script a schedule runs every hour on one Mac (`tools/watch.py`). No job of this repository may
write to it. The script runs no upstream code, never merges and cannot sign.

It works in a checkout of its own, which it moves to `origin/main` at the start of every run. Make it once,
in an empty folder, with the noreply identity its commits carry:

```sh
git clone -c watch.own=true -c user.name=NAME -c user.email=NOREPLY https://github.com/nomadhouse-ai/team-chat-builds repo
```

It uses the `gh` and git sign-in of that Mac, and keeps what it remembers next to the checkout.
Whoever is woken runs `look` again, which also prints what woke, and then `propose`.

| Command | What it does |
|---|---|
| `python3 repo/tools/watch.py look` | Reads only. Exit 0 wakes somebody: a version to propose, or an alarm. Any other code is quiet |
| `python3 repo/tools/watch.py propose mac` (or `phone`) | Looks again, moves the pin on a branch, opens the pull request. Safe to run again |

`look`, within 60 seconds:

- Mac: the highest stable tag `vX.Y.Z` above ours whose release, asked for by that tag, has the disk image.
  A tag without it for more than 24 hours is an alarm.
- Phone: a new App Store version, taken at the last `rc` of it made before it came out.
- Every published security advisory of `block/buzz-app`, `block/buzz-mobile` and `block/buzz` that is not in
  `skip.txt` is news and makes a proposal urgent.
- Both pinned tags are checked first; a moved one stops both platforms.
- A version is handled when an open pull request to `main` from this repository, on the branch
  `upstream/<platform>-<tag>`, pins that tag and commit. A branch without one is finished or replaced by
  `propose` if it holds only the watch's own commit; anything else, or a pull request closed without a line in
  `skip.txt`, is an alarm.
- A source that does not answer, or answers in another shape, is tried three times and is an alarm when the
  next look gets nothing either. The same news wakes at most once in 6 hours, and a gap of more than 3 hours
  without a complete look is said at the next run. An error or the script's own time limit is an alarm too.

The pull request carries the label `upstream`, what a script counted (`tools/risk.py`: keys, sign-in, updates,
rights, dependencies, build scripts, Xcode project files, attributes, links, file modes, binary files,
`relayed-from`, new outside addresses, network calls without an address, files the script does not know, our
patched and listed files) and upstream's release notes as data. The full report and the code difference stay
next to the checkout. It starts the ordinary checks. A person reads it, merges it and starts the signing; to
leave a version or an advisory out, add a line with the reason to `skip.txt`.

Where the usual address of github.com is slow, `WATCH_GIT_RESOLVE=github.com:443:ADDRESS` in the schedule's
environment sends git there.
