#!/usr/bin/env python3
"""Turn upstream's tree with our layer into the source of the stand's app (test/cards/stand.py); never into a build for people.

It gets one bot whose key anybody can count, a plugin that runs the stand's code in the page, and switches that leave
out one of the native guards for a start with CARDS_WITHOUT.
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import mac  # noqa: E402
import mac_net  # noqa: E402

# No secret: only the stand's app believes it, and that app is thrown away with its machine.
SECRET = hashlib.sha256(b"the bot of the stand of attacks").digest()


def edit(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise mac.Refused(f"{path.name}: no single {old!r}")
    path.write_text(text.replace(old, new))


def believe(module):
    """The stand's bot in place of whoever is listed. An item in the page's storage empties the list again (S-715)."""
    if not module.is_file():
        raise mac.Refused(f"{module.name}: no such module")
    module.write_text(f'export default {{ nomadCardBots: localStorage.getItem("stand-no-bots") ? [] : ["{mac_net.public_key(SECRET)}"] }};\n')


def dress(tree):
    mac.patch_apply(tree, HERE / "weak.patch")
    bundled = tree / "src/bundled"
    believe(bundled / "nomad-card/bots.js")
    shutil.copytree(HERE / "hook", bundled / "nomad-stand")
    edit(bundled / "org.ts", 'import * as nomadCard', 'import * as nomadStand from "./nomad-stand/plugin.js";\nimport * as nomadCard')
    edit(bundled / "org.ts", '  "nomadhouse.card": nomadCard,', '  "nomadhouse.stand": nomadStand,\n  "nomadhouse.card": nomadCard,')
    listed = json.loads((bundled / "org.json").read_text())
    stand = {"id": "nomadhouse.stand", "name": "Stand", "apiVersion": 1, "minBuzzVersion": "1.0.23",
             "description": "The stand of attacks."}
    (bundled / "org.json").write_text(json.dumps([*listed, {"manifest": stand, "enabledByDefault": True}], ensure_ascii=False))


if __name__ == "__main__":
    dress(Path(sys.argv[1]).resolve())
