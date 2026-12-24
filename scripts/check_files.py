"""Fail if a file that must stay private is tracked by git."""
import re
import subprocess
import sys

FORBIDDEN = re.compile(
    r"(^|/)[^/]*\.env(\.(?!example$)[^/]*)?$"  # .env, .env.local, prod.env, but not .env.example
    r"|\.(db|sqlite3?)([-.][^/]*)?$"  # databases with their side files and copies
    r"|(^|/)(exports|uploads|models|\.venv)/",
    re.IGNORECASE,
)


def bad_files(files: list[str]) -> list[str]:
    return [f for f in files if FORBIDDEN.search(f)]


def main() -> int:
    listed = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    bad = bad_files(listed.decode("utf-8").split("\0"))
    for name in bad:
        print(f"must not be in git: {name}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
