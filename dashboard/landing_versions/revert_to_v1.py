"""Restore the KubePilot landing page to the saved Version 1 snapshot.

Usage (from the project root):  python dashboard/landing_versions/revert_to_v1.py

Copies every file in landing_versions/v1/ back over its live location under dashboard/,
then verifies each restored file against v1/SHA256SUMS. Touches nothing else.
"""
import hashlib
import shutil
import sys
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent
SNAPSHOT = Path(__file__).resolve().parent / "v1"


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

    print("Version 1 restored." if not failures else f"{failures} problem(s) found.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
