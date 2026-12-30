#!/usr/bin/env python3
"""Fetch the pinned upstream source, put our layer on it, check the result.

Standard library only. The layer is listed in mobile/layer.json.
"""
import argparse
import hashlib
import json
import plistlib
import re
import shutil
import subprocess
import sys
import os
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAG = re.compile(r"mobile-v(\d+\.\d+\.\d+)(-rc\.\d+)?")


class Refused(Exception):
    pass


def git(where, *args):
    command = ["git", "-C", str(where), "-c", "core.hooksPath=/dev/null", *args]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise Refused(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def read_pin(path):
    pin = json.loads(Path(path).read_text())
    if not re.fullmatch(r"[0-9a-f]{40}", pin["commit"]):
        raise Refused(f"{path}: commit must be a full SHA")
    if not TAG.fullmatch(pin["tag"]):
        raise Refused(f"{path}: tag {pin['tag']!r} is not mobile-vX.Y.Z[-rc.N]")
    if pin["repository"].startswith("-"):
        raise Refused(f"{path}: bad repository")
    return pin


def version(pin):
    return TAG.fullmatch(pin["tag"]).group(1)


def fetch(dest, pin):
    ref = f"refs/tags/{pin['tag']}"
    listed = git(ROOT, "ls-remote", pin["repository"], ref, ref + "^{}")
    refs = dict(line.split("\t")[::-1] for line in listed.splitlines())
    # An annotated tag lists its own object first; "^{}" is the commit it names.
    found = refs.get(ref + "^{}") or refs.get(ref)
    if found != pin["commit"]:
        raise Refused(
            f"upstream.json: tag {pin['tag']} points to {found or 'nothing'}, pinned {pin['commit']}"
        )
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        raise Refused(f"{dest}: not empty")
    git(dest, "init", "-q")
    git(dest, "fetch", "-q", "--depth", "1", "--no-tags", pin["repository"], pin["commit"])
    git(dest, "checkout", "-q", "--detach", "FETCH_HEAD")
    if git(dest, "rev-parse", "HEAD").strip() != pin["commit"]:
        raise Refused("upstream.json: checked out a different commit")


LISTS = ("new", "pictures", "patches", "tests", "settings")
TABLES = ("expect", "words", "replace")


def load_layer(layer, platform=None):
    """What all builds share and, for a platform that has its own section, that too."""
    spec = json.loads((layer / "layer.json").read_text())
    android = spec.pop("android")
    listed = {"layer.json", "risk.txt"}
    for section in (spec, android):
        ours = [*section["new"], *section["pictures"], *section["tests"], *section["settings"], *section["replace"]]
        for folder, names in section.get("folders", {}).items():
            ours += [f"{folder}/{name}" for name in names]
        listed |= {*section["patches"], *(f"files/{name}" for name in ours)}
    if platform == "android":
        for key, value in android.items():
            if key in LISTS:
                spec[key] = spec[key] + value
            elif key in TABLES:
                spec[key] = {**spec[key], **value}
            else:
                spec[key] = value
    present = {
        path.relative_to(layer).as_posix()
        for path in layer.rglob("*")
        if path.is_symlink() or not path.is_dir()
    }
    problems = [f"{layer.name}/{name}: not listed in layer.json" for name in sorted(present - listed)]
    problems += [f"{layer.name}/{name}: listed but missing" for name in sorted(listed - present)]
    problems += [
        f"{layer.name}/{name}: must not be a link"
        for name in sorted(present)
        if (layer / name).is_symlink()
    ]
    if problems:
        raise Refused("\n".join(problems))
    return spec


def patch_fits(tree, patch, reverse=False):
    """None, or git's words for why the patch does not fit; they name the file and line."""
    try:
        git(tree, "apply", "--check", *(["--reverse"] if reverse else []), str(patch))
    except Refused as error:
        return str(error)
    return None


def apply(tree, layer, tests_only=False, platform=None):
    """Check every change first and write only when all of them fit.

    The first patch, the tests and the settings they name go in alone, so the
    build can see our tests fail before the rest of the layer is applied.
    """
    spec = load_layer(layer, platform)
    tree, layer = tree.resolve(), layer.resolve()
    problems = []

    def target(name):
        path = tree / name
        # Upstream must not be able to redirect a write through a link.
        if path.resolve() != path:
            problems.append(f"{name}: is reached through a link")
            return None
        return path

    def text_of(name):
        path = target(name)
        if path is None:
            return None, None
        if not path.is_file():
            problems.append(f"{name}: no such file upstream")
            return None, None
        return path, path.read_bytes().decode()

    patches = []
    for index, patch in enumerate(layer / name for name in spec["patches"]):
        if tests_only and index:
            break
        names = re.findall(r"^\+\+\+ b/(.+)$", patch.read_text(), re.M)
        if None in [target(name) for name in names]:
            continue
        if index == 0 and not tests_only and not patch_fits(tree, patch, reverse=True):
            continue
        if problem := patch_fits(tree, patch):
            problems.append(f"{patch.name} no longer fits upstream: {problem}")
        else:
            patches.append(patch)

    added = [*spec["tests"], *spec["settings"]]
    for name in added:
        path = target(name)
        if path is None:
            continue
        if not path.parent.parent.is_dir():
            problems.append(f"{name}: upstream lost its folder")
        elif path.exists() and path.read_bytes() != (layer / "files" / name).read_bytes():
            problems.append(f"{name}: upstream has this file now")

    def put(names):
        for patch in patches:
            git(tree, "apply", str(patch))
            # git skips, without failing, files outside the repository folder it finds.
            if problem := patch_fits(tree, patch, reverse=True):
                raise Refused(f"{patch.name}: did not apply ({problem})")
        for name in names:
            (tree / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(layer / "files" / name, tree / name)

    if tests_only:
        if problems:
            raise Refused("\n".join(problems))
        put(added)
        print(f"tests applied: {len(added)} files, {len(patches)} patch")
        return

    for name, digest in spec["replace"].items():
        path = target(name)
        if path is None:
            continue
        if not path.is_file():
            problems.append(f"{name}: no such file upstream")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append(f"{name}: upstream changed this file, which we replace whole")

    for name, lines in spec["expect"].items():
        _, text = text_of(name)
        if text is not None:
            have = text.splitlines()
            problems += [f"{name}: expected line not found: {line}" for line in lines if have.count(line) != 1]

    forbidden = re.compile(rf"<string>[^<]*\b{re.escape(spec['name_that_must_not_remain'])}\b[^<]*</string>")
    rewritten = {}
    for name, pairs in spec["words"].items():
        path, text = text_of(name)
        if text is None:
            continue
        for old, new in pairs:
            if text.count(old) != 1:
                problems.append(f"{name}: expected once, found {text.count(old)} times: {old!r}")
            else:
                text = text.replace(old, new)
        problems += [f"{name}: still shows the upstream name: {match}" for match in forbidden.findall(text)]
        rewritten[path] = text

    # The build leaves the app under upstream's product name; other targets take theirs from the target.
    product = spec["product"]
    _, text = text_of(product["named_in"])
    if text is not None:
        names = sorted(set(re.findall(r'PRODUCT_NAME = "?([^"$;]+)"?;', text)))
        if names != [product["name"]]:
            problems.append(f"{product['named_in']}: the app is no longer named {product['name']}, found {names}")

    for name in spec["pictures"]:
        path = target(name)
        if path is not None and not path.is_file():
            problems.append(f"{name}: no such file upstream")
    # A one-pass apply creates the same folders as apply-tests followed by apply.
    added_folders = {(tree / name).parent for name in added}
    for name in spec["new"]:
        path = target(name)
        if path is not None and (path.exists() or (not path.parent.is_dir() and path.parent not in added_folders)):
            problems.append(f"{name}: upstream has this file now, or lost its folder")
    for folder in spec["folders"]:
        path = target(folder)
        if path is not None and not (path / "Contents.json").is_file():
            problems.append(f"{folder}: no such folder upstream")

    if problems:
        raise Refused("\n".join(problems))

    for path, text in rewritten.items():
        path.write_bytes(text.encode())
    for folder in spec["folders"]:
        shutil.rmtree(tree / folder)
        (tree / folder).mkdir()
    copied = [*spec["new"], *spec["pictures"], *spec["replace"], *added]
    copied += [f"{folder}/{name}" for folder, names in spec["folders"].items() for name in names]
    put(copied)
    strings = sum(map(len, spec["words"].values()))
    print(f"layer applied: {len(copied)} files, {strings} strings, {len(spec['patches'])} patches")


def swift_pins(text):
    return {
        (pin["identity"].lower(), pin["location"].lower(), pin["state"]["revision"])
        for pin in json.loads(text)["pins"]
    }


def check_locks(tree):
    """After the build: nothing was resolved that the upstream lock files do not name."""
    problems = []
    changed = git(tree, "diff", "--name-only", "HEAD", "--", "pubspec.lock", "*/pubspec.lock")
    problems += [f"{name}: changed during the build" for name in changed.split()]
    for name in git(tree, "ls-files", "--", "*Package.resolved").splitlines():
        path = tree / name
        if not path.is_file():
            problems.append(f"{name}: removed during the build")
        elif not swift_pins(path.read_text()) <= swift_pins(git(tree, "show", f"HEAD:{name}")):
            problems.append(f"{name}: a dependency was added or moved")
    # `swift test` writes a lock that upstream ignores: it may only repeat upstream's pins.
    package = "ios/BuzzPushKit/Package.resolved"
    if (tree / package).is_file():
        locks = git(tree, "ls-files", "--", "*Package.resolved").splitlines()
        pinned = set().union(*(swift_pins(git(tree, "show", f"HEAD:{name}")) for name in locks))
        if not swift_pins((tree / package).read_text()) <= pinned:
            problems.append(f"{package}: a dependency upstream does not pin")
    new = git(tree, "ls-files", "--others", "--exclude-standard", "--", "*Package.resolved", "*pubspec.lock")
    problems += [f"{name}: a lock file upstream does not have" for name in new.splitlines()]
    if problems:
        raise Refused("\n".join(problems))
    print("lock files: unchanged")


def check_app(app, build_number, pin, layer):
    """After the build: the app carries our identifiers, name and numbers."""
    want = load_layer(layer)["app"]

    def info(bundle):
        try:
            with (bundle / "Info.plist").open("rb") as handle:
                return plistlib.load(handle)
        except (OSError, plistlib.InvalidFileException):
            raise Refused(f"{bundle}: no app here, or its Info.plist cannot be read") from None

    problems = []
    main = info(app)
    expected = {
        "CFBundleIdentifier": want["identifier"],
        "CFBundleName": want["name"],
        "CFBundleDisplayName": want["name"],
        "CFBundleShortVersionString": version(pin),
        "CFBundleVersion": build_number,
    }
    for key, value in expected.items():
        if main.get(key) != value:
            problems.append(f"{app.name}: {key} is {main.get(key)!r}, expected {value!r}")
    found = sorted(info(path)["CFBundleIdentifier"] for path in app.rglob("*.appex"))
    wanted = sorted(f"{want['identifier']}.{suffix}" for suffix in want["extensions"])
    if found != wanted:
        problems.append(f"{app.name}: extensions are {found}, expected {wanted}")
    # What the layer sets must be in the programs, or the setting did nothing.
    for program, values in want["compiled_in"].items():
        code = (app / program).read_bytes() if (app / program).is_file() else b""
        problems += [f"{app.name}/{program}: {value} is not compiled in" for value in values if value.encode() not in code]
    if problems:
        raise Refused("\n".join(problems))
    print(f"app: {want['identifier']} {version(pin)} ({build_number}), {len(found)} extensions")


FIREBASE_SHAPES = {
    "BUZZ_FIREBASE_APP_ID": r"1:(\d+):android:[0-9a-f]+",
    "BUZZ_FIREBASE_API_KEY": r"AIza[0-9A-Za-z_-]{35}",
    "BUZZ_FIREBASE_PROJECT_ID": r"[a-z][a-z0-9-]{4,28}[a-z0-9]",
    "BUZZ_FIREBASE_SENDER_ID": r"\d{6,}",
}


def firebase(layer):
    """The four Firebase values, or none while they are placeholders (empty).

    They are not secret. Without them the app builds and has no notifications, so
    such a build must not be signed.
    """
    values = load_layer(layer, "android")["firebase"]
    if not any(values.values()):
        return {}
    problems = [
        f"layer.json: {name} is missing or of the wrong shape"
        for name, shape in FIREBASE_SHAPES.items()
        if not re.fullmatch(shape, values.get(name, ""))
    ]
    app_id = re.fullmatch(FIREBASE_SHAPES["BUZZ_FIREBASE_APP_ID"], values.get("BUZZ_FIREBASE_APP_ID", ""))
    if not problems and app_id[1] != values["BUZZ_FIREBASE_SENDER_ID"]:
        problems.append("layer.json: BUZZ_FIREBASE_SENDER_ID is not the number in BUZZ_FIREBASE_APP_ID")
    if problems:
        raise Refused("\n".join(problems))
    return values


def android_env(layer):
    settings = {**load_layer(layer, "android")["env"], **firebase(layer)}
    return "".join(f"{key}={value}\n" for key, value in settings.items())


# The resource each Firebase setting ends up in (android/app/build.gradle.kts).
FIREBASE_RESOURCES = {
    "BUZZ_FIREBASE_APP_ID": "google_app_id",
    "BUZZ_FIREBASE_API_KEY": "google_api_key",
    "BUZZ_FIREBASE_PROJECT_ID": "project_id",
    "BUZZ_FIREBASE_SENDER_ID": "gcm_defaultSenderId",
}
VERIFICATION = "android/gradle/verification-metadata.xml"
WRAPPER = "android/gradle/wrapper/gradle-wrapper.jar"


def string_values(table, name):
    """(variant, value) of one string resource in every variant, from `aapt2 dump resources`."""
    values, inside = [], False
    for line in table.splitlines():
        if line.lstrip().startswith(("resource ", "type ")):
            inside = line.split()[-1] == f"string/{name}"
        elif inside and (found := re.fullmatch(r'\s+\(([^)]*)\) "(.*)"', line)):
            values.append((found[1], found[2]))
        elif inside:
            values.append((None, None))  # Not a plain string: whatever it is, it is not ours.
    return values


def tamper(tree):
    """Change one sum in the list, to see the build refuse it."""
    path = tree / VERIFICATION
    text = path.read_text()
    found = re.search(
        r'<component group="com\.android\.tools\.build" name="gradle" version="([^"]+)">\s*'
        r'(?:<artifact [^>]*>\s*(?:<sha256 [^>]*/>\s*)+</artifact>\s*)*?'
        r'<artifact name="gradle-\1\.jar">\s*<sha256 value="([0-9a-f]{64})"',
        text,
    )
    if not found:
        raise Refused(f"{VERIFICATION}: no sum for the Android Gradle plugin")
    start, end = found.span(2)
    wrong = "0" * 64 if found[2] != "0" * 64 else "1" * 64
    path.write_text(text[:start] + wrong + text[end:])
    print(f"sum changed: com.android.tools.build:gradle:{found[1]}")


def check_wrapper(tree, layer):
    """The wrapper's jar is put there by Flutter and runs before any verification."""
    want = load_layer(layer, "android")["wrapper_sha256"]
    path = tree / WRAPPER
    found = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "nothing"
    if found != want:
        raise Refused(f"{WRAPPER}: sum is {found}, expected {want}")
    print("wrapper jar: as expected")


def find_aapt2():
    home = Path(os.environ.get("ANDROID_HOME", ""))
    found = sorted(home.glob("build-tools/*/aapt2"), key=lambda p: [int(n) for n in re.findall(r"\d+", p.parent.name)])
    if not found:
        raise Refused("no aapt2 under ANDROID_HOME/build-tools")
    return found[-1]


def check_apk(apk, build_number, pin, layer, aapt2):
    """After the build: the APK is ours, unsigned, and carries what the layer set."""
    want = load_layer(layer, "android")["app"]
    def dump(what):
        result = subprocess.run([str(aapt2), "dump", what, str(apk)], capture_output=True, text=True)
        if result.returncode:
            raise Refused(f"{apk.name}: aapt2 cannot read it: {result.stderr.strip()}")
        return result.stdout

    badging = dump("badging")

    def value(pattern):
        found = re.search(pattern, badging, re.M)
        return found[1] if found else None

    problems = []
    for name, have, expected in (
        ("package", value(r"^package: name='([^']*)'"), want["identifier"]),
        ("versionCode", value(r"^package:.* versionCode='([^']*)'"), build_number),
        ("versionName", value(r"^package:.* versionName='([^']*)'"), version(pin)),
        ("label", value(r"^application-label:'([^']*)'"), want["name"]),
        ("minSdkVersion", value(r"^(?:minSdkVersion|sdkVersion):'([^']*)'"), want["min_sdk"]),
    ):
        if have != expected:
            problems.append(f"{apk.name}: {name} is {have!r}, expected {expected!r}")

    with zipfile.ZipFile(apk) as archive:
        names = archive.namelist()
        abis = sorted({n.split("/")[1] for n in names if n.startswith("lib/") and n.count("/") >= 2})
        if abis != sorted(want["abis"]):
            problems.append(f"{apk.name}: processors are {abis}, expected {sorted(want['abis'])}")
        # Signing is ours and happens elsewhere: neither scheme may be present already.
        signed = [n for n in names if re.fullmatch(r"META-INF/[^/]+\.(RSA|DSA|EC|SF)", n)]
        if signed or b"APK Sig Block 42" in apk.read_bytes():
            problems.append(f"{apk.name}: already signed {signed}")
        for abi in abis:
            program = f"lib/{abi}/libapp.so"
            code = archive.read(program) if program in names else b""
            problems += [f"{apk.name}/{program}: {v} is not compiled in" for v in want["compiled_in"] if v.encode() not in code]
    if values := firebase(layer):
        table = dump("resources")
        for setting, resource in FIREBASE_RESOURCES.items():
            found = string_values(table, resource)
            # One value without a qualifier, for every Android version; no variant may differ from it.
            if [variant for variant, _ in found].count("") != 1 or any(value != values[setting] for _, value in found):
                problems.append(
                    f"{apk.name}: resource {resource} is {found} (variant, value), expected {values[setting]!r} "
                    "without a qualifier and in every variant"
                )
    if problems:
        raise Refused("\n".join(problems))
    print(f"apk: {want['identifier']} {version(pin)} ({build_number}), {', '.join(abis)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, arguments in {
        "fetch": ["dest"],
        "version": [],
        "product": [],
        "dart-defines": [],
        "releasable": [],
        "android-env": [],
        "tamper": ["tree"],
        "check-wrapper": ["tree"],
        "apply-tests": ["tree"],
        "apply": ["tree"],
        "check-locks": ["tree"],
        "check-app": ["app", "build_number"],
        "check-apk": ["apk", "build_number"],
    }.items():
        command = commands.add_parser(name)
        for argument in arguments:
            command.add_argument(argument)
        command.add_argument("--pin", default=ROOT / "upstream.json")
        command.add_argument("--layer", default=ROOT / "mobile")
        if name in ("apply", "apply-tests"):
            command.add_argument("--platform", choices=["android"])
        if name == "check-apk":
            command.add_argument("--aapt2")
    args = parser.parse_args()
    try:
        if args.command == "fetch":
            fetch(Path(args.dest), read_pin(args.pin))
        elif args.command == "version":
            print(version(read_pin(args.pin)))
        elif args.command == "product":
            print(load_layer(Path(args.layer))["product"]["name"])
        elif args.command == "dart-defines":
            defines = load_layer(Path(args.layer))["dart_defines"]
            if "NOMADHUB_UPSTREAM_TESTS" in defines:
                raise Refused("NOMADHUB_UPSTREAM_TESTS is reserved for upstream tests")
            print(json.dumps(defines))
        elif args.command in ("apply", "apply-tests"):
            tests_only = args.command == "apply-tests"
            apply(Path(args.tree), Path(args.layer), tests_only=tests_only, platform=args.platform)
        elif args.command == "releasable":
            print("true" if firebase(Path(args.layer)) else "false")
        elif args.command == "tamper":
            tamper(Path(args.tree))
        elif args.command == "check-wrapper":
            check_wrapper(Path(args.tree), Path(args.layer))
        elif args.command == "android-env":
            print(android_env(Path(args.layer)), end="")
        elif args.command == "check-apk":
            aapt2 = args.aapt2 or find_aapt2()
            check_apk(Path(args.apk), args.build_number, read_pin(args.pin), Path(args.layer), aapt2)
        elif args.command == "check-locks":
            check_locks(Path(args.tree))
        else:
            check_app(Path(args.app), args.build_number, read_pin(args.pin), Path(args.layer))
    except Refused as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
