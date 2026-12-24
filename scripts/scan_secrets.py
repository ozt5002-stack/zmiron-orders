"""Fail if a tracked file holds something that looks like an API key. Never prints the key."""
import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "Anthropic key": re.compile(rb"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "GitHub token": re.compile(rb"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
    "private key": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def scan(paths: list[Path]) -> list[str]:
    found = []
    for path in paths:
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_bytes().splitlines(), 1):
            found += [f"{path}:{number}: {kind}" for kind, p in PATTERNS.items() if p.search(line)]
    return found


if __name__ == "__main__":
    listed = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    hits = scan([Path(p) for p in listed.decode("utf-8").split("\0") if p])
    print("\n".join(hits) or "no secrets found")
    sys.exit(1 if hits else 0)
