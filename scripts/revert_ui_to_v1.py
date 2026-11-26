"""Restore the KubePilot dashboard UI to "Version 1".

Version 1 is the git tag below: the dashboard exactly as it was before the chart redesign
(created 2026-11-26). An older pre-UX-overhaul snapshot is still available as tag
`kubepilot-ui-v1` and can be restored with:  python scripts/revert_ui_to_v1.py kubepilot-ui-v1

What is restored: everything under dashboard/ plus the UI test files (tests/test_ui_*.py,
tests/test_dashboard_*.py). Files in those areas added after the tag are deleted.
Nothing else is touched (controller, scaling logic, k8s manifests, benchmark data, ...).

Usage (from the project root):  python scripts/revert_ui_to_v1.py [TAG]
"""
import fnmatch
import os
import subprocess
import sys

TAG = sys.argv[1] if len(sys.argv) > 1 else "kubepilot-v1-pre-chart-redesign"
UI_TEST_GLOBS = ("tests/test_ui_*.py", "tests/test_dashboard_*.py")


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def in_scope(path):
    return path.startswith("dashboard/") or any(fnmatch.fnmatch(path, g) for g in UI_TEST_GLOBS)


os.chdir(git("rev-parse", "--show-toplevel").strip())
git("rev-parse", "--verify", f"{TAG}^{{commit}}")

tagged = {p for p in git("ls-tree", "-r", "--name-only", TAG, "--", "dashboard/", "tests/").split() if in_scope(p)}
current = {p for p in (git("ls-files", "--", "dashboard/", "tests/").split()
                       + git("ls-files", "--others", "--exclude-standard", "--", "dashboard/", "tests/").split())
           if in_scope(p)}

added_since = sorted(current - tagged)
for path in added_since:
    subprocess.run(["git", "rm", "-q", "--cached", "--ignore-unmatch", path], check=False)
    try:
        os.remove(path)
    except FileNotFoundError:
        pass

git("checkout", TAG, "--", *sorted(tagged))
print(f"Dashboard UI restored to {TAG} ({len(tagged)} files).")
if added_since:
    print("Removed files added after that version:", *added_since, sep="\n  ")
