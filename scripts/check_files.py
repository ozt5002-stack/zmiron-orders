"""Fail if a file that must stay private is tracked by git."""
import re
import subprocess
import sys

FORBIDDEN = re.compile(
    r"(^|/)\.env(\.(?!example$)[^/]*)?$|\.db(-wal|-shm|-journal)?$|\.sqlite3?$|^(exports|uploads|models|\.venv)/"
)


def bad_files(files: list[str]) -> list[str]:
    return [f for f in files if FORBIDDEN.search(f)]


if __name__ == "__main__":
    listed = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    bad = bad_files(listed.decode("utf-8").split("\0"))
    for name in bad:
        print(f"must not be in git: {name}")
    sys.exit(1 if bad else 0)
