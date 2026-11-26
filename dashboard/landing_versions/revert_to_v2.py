"""Restore the KubePilot landing page to the state saved just before the sidebar mascot (landing page + base.html + ui-overrides.css).

Usage (from the project root):  python dashboard/landing_versions/revert_to_v2.py

Copies every file in landing_versions/v2_pre_mascot/ back over its live location under dashboard/,
then verifies each restored file against v2_pre_mascot/SHA256SUMS. Touches nothing else.
"""
import hashlib
import shutil
import sys
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent
SNAPSHOT = Path(__file__).resolve().parent / "v2_pre_mascot"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    sums = {}
    for line in (SNAPSHOT / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(" *", 1)
        sums[name.removeprefix("./")] = digest

    failures = 0
    for rel, digest in sums.items():
        src = SNAPSHOT / rel
        dst = DASHBOARD / rel
        if sha256(src) != digest:
            print(f"SNAPSHOT CORRUPT: {rel}")
            failures += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        ok = sha256(dst) == digest
        failures += not ok
        print(f"{'restored' if ok else 'MISMATCH'}: {rel}")

    print("Pre-mascot version restored." if not failures else f"{failures} problem(s) found.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
