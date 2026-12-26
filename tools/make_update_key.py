"""Makes the key that updates are signed with. Needed once, before the first release.

Run with: python tools/make_update_key.py

The private half goes in your user folder and never in the project. Keep a copy somewhere
safe: without it, FG-Slim can't be updated any more, and whoever has it can send updates.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from Crypto.PublicKey import ECC

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "fg_slim" / "core" / "update_key.py"
PRIVATE = Path.home() / ".fg-slim" / "update-key.pem"


def main() -> None:
    if PRIVATE.exists():
        key = ECC.import_key(PRIVATE.read_text())
        print(f"Using the key that's already in {PRIVATE}")
    else:
        if re.search(r'^PUBLIC = "\w', PUBLIC.read_text(encoding="utf-8"), re.M):
            sys.exit(f"FG-Slim already has a key, but its private half isn't in {PRIVATE}. Put your copy back there.")
        key = ECC.generate(curve="Ed25519")
        PRIVATE.parent.mkdir(exist_ok=True)
        PRIVATE.write_text(key.export_key(format="PEM"))
        print(f"Made a new key: {PRIVATE}\nKeep a copy of that file somewhere safe, and don't share it.")
    public = key.public_key().export_key(format="raw").hex()
    text = PUBLIC.read_text(encoding="utf-8")
    PUBLIC.write_text(re.sub(r'^PUBLIC = ".*"', f'PUBLIC = "{public}"', text, flags=re.M), encoding="utf-8")
    print(f"FG-Slim now accepts updates signed with it ({PUBLIC.relative_to(ROOT)}).")


if __name__ == "__main__":
    main()
