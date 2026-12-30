# team-chat-builds

Builds our team chat apps, NomadHub, from [block/buzz-mobile](https://github.com/block/buzz-mobile) (iPhone, Android)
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

## The live card on the iPhone

A bot's message may carry an HTML page. `mobile/files/ios/Runner/NomadHubCard.swift` shows it on the whole screen and
holds it to be hostile. The cage inside it is copied from the bridge letter for letter; `test/apply.test` holds the sums.

`test/card/stand.py` attacks the card on a simulator, on a machine of its own with no upstream code: ways out, ways to hang, and a
copy of the card without each guard, which must not open or must be caught. It needs `/etc/resolver/card.test`, as
`build-ios.yml` writes it, so that a name that is only looked up is counted too. What only a real iPhone can answer is in
`test/card/PHONE.md`.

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

## Android

`mobile/layer.json` has an `android` section: what this build adds to the shared layer, and its own
patch `mobile/android.patch`. `.github/workflows/build-android.yml` builds an unsigned release APK
(`arm64-v8a` and `armeabi-v7a`). An APK installed from a link does not update itself, so urgent
fixes are not promised on Android; a later Google Play release needs an AAB as well.

Notifications need four Firebase values (`android.firebase` in `mobile/layer.json`). They are not
secret. While they are empty the APK is built without notifications and gets no provenance note, so
it cannot be signed. The signing key is never in this repository.

Dart dependencies are locked by upstream. Upstream holds nothing of Gradle's, so this layer does:

| What | Where |
|---|---|
| SHA-256 of everything Gradle downloads: plugins, libraries, their description files | `mobile/files/android/gradle/verification-metadata.xml`, strict |
| Sum of the Gradle distribution | the wrapper properties, set in `mobile/layer.json` |
| Sum of `gradle-wrapper.jar`, which Flutter puts in place | `android.wrapper_sha256` in `mobile/layer.json` |

The sums say that a build gets the same files as the day the list was written, not that those files are
good. Before the real build, CI changes one sum in a copy of the tree and requires Gradle to stop. The
build never writes the list, and the release build compares it with the commit's file before and after.

There are no Gradle lock files. With them in strict mode the build refused
`kotlin-stdlib-common`, which the lock writer had left out of `releaseRuntimeClasspath`; with that module
left out of the locks, Gradle asked for a description file the list did not have.

### Renew the Gradle list

Needed when a move to a new tag, or anything else, changes what Gradle downloads: the build stops with
`Dependency verification failed`. It runs upstream's code, so use a machine you can throw away (for example
a temporary workflow on a temporary branch, deleted afterwards), set up as `build-android.yml` sets up its
own:

```sh
python3 tools/layer.py fetch /tmp/upstream && python3 tools/layer.py apply /tmp/upstream --platform android
python3 tools/layer.py dart-defines > /tmp/defines.json
cd /tmp/upstream && rm android/gradle/verification-metadata.xml
flutter pub get --enforce-lockfile && flutter build apk --config-only --release --no-pub
sha256sum android/gradle/wrapper/gradle-wrapper.jar
# Flutter's command line decides what gets resolved, so Flutter itself must be the one that writes.
mv android/gradlew android/gradlew.real
printf '#!/bin/sh\nexec "$(dirname "$0")/gradlew.real" "$@" --write-verification-metadata sha256\n' \
  > android/gradlew && chmod +x android/gradlew
flutter build apk --release --no-pub --target-platform android-arm,android-arm64 \
  --dart-define-from-file=/tmp/defines.json
mv android/gradlew.real android/gradlew
```

Copy the list into `mobile/files/android/gradle/` and the wrapper's sum into `mobile/layer.json`, and read
the difference in the pull request: a name you do not know, or a new sum for an old version, needs a
reason. CI then builds on a fresh machine with the list in force.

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

A message must not make the Mac app fetch anything from a host its author chose: our bots write in the chat
and read mail and pages from outside, so an address in a message could carry something private away without a
click. Link previews are off until a person turns them on in Manage plugins, and the pictures the app may load
are listed in `mac/layer.json` (`csp`). A message's picture or video from elsewhere shows as its address, a link
the reader may open (`mac/files/src/features/messages/outside-media.tsx`). A player loads from this computer only the app's own listener; the policy
cannot say that, so the patch does. The build stops when upstream changes its content policy.

After the build, `mac-run` starts the app on another fresh machine with a key made there (`tools/mac_run.py`):
it copies the key from Buzz's record, refuses programs, survives a Sign out in Buzz, runs no plugin from the
data folder while stock Buzz does, and asks no address that is switched off. The app is signed ad hoc there
with our rights file, so this says nothing about how the Keychain treats a Developer ID signature.

## Live cards in the Mac app

A bot's message can carry a card: HTML with levers, inside the signed message, beside a picture of it. The plugin
`mac/files/src/bundled/nomad-card/` runs it in the feed, in the app's own `ScriptFrame`; the phone, stock Buzz and every
failure show the picture. It needs macOS 26.2.

- **Who is believed.** Only a message signed by a key in `bots.js`. That list is the switch of the whole feature: with an
  empty one the plugin does nothing. `test/mac.test` holds the agreed keys, and `mac.py check-app` refuses an app whose
  built pages have other keys or anything of the stand below.
- **The cage.** `card-frame.js` is the bridge's own file, the same for the bridge, the Mac and the phone. It is never
  edited here; `test/mac.test` holds its hash. It gives no element an address: WebKit connects to the host of a link into
  a new window before anybody is asked, and neither a policy nor a content rule stops that. A card with a link in it is
  its picture.
- **The network.** Our content policy has no page of the network in `frame-src` (upstream has one), for a card can speak to
  every frame of the window.
- **Endless loops.** A card shares the app's process, so a loop in it stops the app, once. A Worker then writes the live
  cards down, and the last thousand written there do not run on that Mac again. A page that is stuck by pieces may be a slow
  Mac as well: then nothing is written, and the cards of that moment are pictures until the next start of the app. So are
  those that ran when the page's process died. If the Worker or its file does not start, all cards stay pictures, and
  Manage plugins shows why beside the plugin.
- **The keyboard.** A card that takes the focus from a field of the app by itself is over: what a person types to somebody
  else does not go into a card.

`mac-cards` is the stand of attacks (`test/cards/`): the real app and upstream's own server on a throwaway machine, hostile
cards in signed messages, every way to the network with a host name of its own. Its `links` part runs the bridge's
own list of links (`links.json`, made from the bridge's `test/stubs/links.ts`), its `guards` part takes away each native
guard in turn and has to see something get out. The app of the stand is built apart (`test/cards/dress.py`): it believes
the stand's bot, runs the stand's code in its page, and is never signed.

## Trying the signed release before anyone's Mac

`trial-mac` runs the signed disk image beside stock Buzz on a throwaway machine with a temporary key. It can
be started once it is on `main` (GitHub's rule for hand-started workflows):

```sh
gh workflow run trial-mac.yml -f dmg_url=ADDRESS -f dmg_sha256=SHA256
```

The address is masked in the log. The report (`report.json`) lists what was checked, what macOS asked, and the
steps a person still has to do.

## What the Mac app talks to

`net-mac` records every host NomadHub for Mac reaches on a throwaway machine: start, sign-in with a throwaway
key, five minutes, a channel with our picture, a ready avatar and a GitHub link, a channel with an outside link
and picture, messages that name a local port (nothing may arrive there), the settings pages, the dashboard
entry, quitting. Upstream's own
server (the release ours runs) stands on the same machine as `team.nomadhouse.ai`; everything else is the real
network. It fails on a host of the app that is not in `mac/hosts.txt`, and when a step could not be driven.
Start it by hand (required for nothing):

```sh
gh workflow run net-mac.yml            # or -f run_id=BUILD_MAC_RUN
```

`tools/mac_net.py` takes every packet of the machine with the process it belongs to (tcpdump), and keeps
names and ports only. It does not see the name inside QUIC (taken from the DNS answer), nor hosts that only a
real account, a real message or a click on a page would reach.

## Which pull requests build what

A pull request that touches only the phone's files leaves the Mac jobs' heavy steps out, and the other way
round; the checks still report green (`tools/affected.py`). Shared and new files build both. A push to `main`
and a run started by hand always build both, because signing takes the archive of the last green run on `main`.

## Watching upstream

A schedule runs `tools/watch.py` every hour on one Mac. No job of this repository may write to it. The script
runs nothing of upstream's, never merges and cannot sign.

It compares the world as it is now with our pins, so it remembers nothing: what is unresolved is found again
next hour, and missed runs lose nothing.

Put a checkout in an empty folder on a commit of `main` you have read, with the noreply identity the watch's
commits carry. It never updates itself; move it by hand when it says it is older than `main`.

```sh
git clone -c user.name=NAME -c user.email=NOREPLY https://github.com/nomadhouse-ai/team-chat-builds repo
git -C repo checkout --detach COMMIT
```

It uses the `gh` and git sign-in of that Mac.

| Command | What it does |
|---|---|
| `python3 -I repo/tools/watch.py look` | Changes nothing on GitHub. Exit 0 wakes somebody, 1 is quiet |
| `python3 -I repo/tools/watch.py propose mac` (or `phone`) | Looks again and opens the pull request |

`look` reads our pins and `skip.txt` from GitHub at the commit `main` names, and wakes on every run while
something needs a person:

- a new version to propose: for the Mac the highest stable tag `vX.Y.Z` above ours whose release has the disk
  image; for the phone a new App Store version, taken at the last `rc` of it made before it came out;
- a published security advisory of `block/buzz-app`, `block/buzz-mobile` or `block/buzz` not in `skip.txt`;
- a pinned tag that moved or is gone, which also stops every proposal;
- a pull request of the watch closed without a line in `skip.txt`;
- a tag whose disk image is still missing 24 hours after its commit;
- the checkout's `watch.py` or `risk.py` differing from `main`.

A version is proposed until an open pull request from this repository to `main` carries the whole pin:
repository, tag, commit and, for the Mac, the image's address and digest.

A source that does not answer, or answers in another shape, is tried three times and printed. One silent run is
quiet. The only thing kept is an empty file `looked` beside the checkout, touched when every source answered:
when it is missing, older than 3 hours or dated in the future, `look` wakes. So does an unexpected error.

`propose` works in a fresh clone at that commit of `main`, on a new branch
`upstream/<platform>-<tag>-<first 7 of main>`. It never writes to a branch that is already there: if the name
exists, look at it and delete it. The pull request carries the label `upstream`, what a script counted
(`tools/risk.py`) and upstream's release notes as data; the full report and the code difference stay in
`reports/` beside the checkout. A person reads it, merges it and starts the signing; to leave a version or an
advisory out, add a line with the reason to `skip.txt`.

Where the usual address of github.com is slow, `WATCH_GIT_RESOLVE=github.com:443:ADDRESS` in the schedule's
environment sends git there.
