"""Fail if something that looks like an API key is in a tracked file or anywhere in the history.

Never prints the key.
"""
import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "Anthropic key": re.compile(rb"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "ElevenLabs key": re.compile(rb"\bsk_[A-Za-z0-9]{32,}"),
    "GitHub token": re.compile(rb"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
    "private key": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def scan_bytes(data: bytes, where: str) -> list[str]:
    data = data.replace(b"\0", b"")  # UTF-16 files, which Windows PowerShell writes
    return [
        f"{where}:{number}: {kind}"
        for number, line in enumerate(data.splitlines(), 1)
        for kind, pattern in PATTERNS.items()
        if pattern.search(line)
    ]


def scan_history(log: bytes) -> list[str]:
    """Scan `git log -p` output and name the commit and file of each hit."""
    hits, commit, name = [], "?", "?"
    for line in log.replace(b"\0", b"").splitlines():
        if line.startswith(b"commit "):
            commit, name = line[7:15].decode(), "commit message"
        elif line.startswith(b"diff --"):
            name = line.split(b" ")[-1].decode("utf-8", "replace")
        hits += [f"history, commit {commit}, {name}: {kind}" for kind, p in PATTERNS.items() if p.search(line)]
    return list(dict.fromkeys(hits))


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def main() -> int:
    hits = []
    for name in git("ls-files", "-z").decode("utf-8").split("\0"):
        if name and Path(name).is_file():
            hits += scan_bytes(Path(name).read_bytes(), name)
    # --text: git would otherwise hide the content of files it considers binary
    hits += scan_history(git("log", "-p", "--all", "--text", "--no-color"))
    print("\n".join(hits) or "no secrets found")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
