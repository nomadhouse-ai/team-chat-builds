# team-chat-builds

Builds our team chat app for iPhone, NomadHub, from [block/buzz-mobile](https://github.com/block/buzz-mobile)
(Apache-2.0) and a thin layer of our own. Not affiliated with Block. No upstream code is stored here.

| What | Where |
|---|---|
| Pinned upstream tag and commit | `upstream.json` |
| Every string and picture we replace | `mobile/layer.json`, files in `mobile/files/` |
| Build (unsigned) | `.github/workflows/build-ios.yml` |
| Tests | `test/apply.test` |

## Move to a new upstream tag

1. Find the commit behind the tag (take the `^{}` line if there is one):
   `git ls-remote https://github.com/block/buzz-mobile 'refs/tags/TAG*'`
2. Put the tag and the full SHA into `upstream.json` and open a pull request.
3. A red build names the file that no longer fits. Read what upstream changed, then update
   `mobile/layer.json`. To try it locally against a checkout of the new tag:
   `UPSTREAM_DIR=/path/to/checkout test/apply.test`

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
