import subprocess
import sys
from pathlib import Path

import pytest

from scripts.check_files import bad_files
from scripts.scan_secrets import scan_bytes

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
KEY = "sk-" + "ant-" + "a1B2" * 8  # built here so this file itself stays clean
VOICE_KEY = "sk" + "_" + "a1b2" * 12


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=tmp_path, check=True, capture_output=True)

    def commit(name, data):
        (tmp_path / name).write_bytes(data)
        git("add", "-f", "-A")
        git("commit", "-q", "-m", name)

    git("init", "-q")
    commit("ok.txt", b"the prefix sk-ant- alone is not a key")
    return tmp_path, commit


def run(script, cwd):
    return subprocess.run([sys.executable, str(SCRIPTS / script)], cwd=cwd, capture_output=True, text=True)


def test_clean_repo_passes_both_checks(repo):
    path, _ = repo
    assert run("scan_secrets.py", path).returncode == 0
    assert run("check_files.py", path).returncode == 0


@pytest.mark.parametrize("key", [KEY, VOICE_KEY])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_planted_key_is_found_and_not_printed(key, encoding):
    hits = scan_bytes(f"first line\nkey = {key}\n".encode(encoding), "notes.txt")
    assert len(hits) == 1 and hits[0].startswith("notes.txt:2:")
    assert key not in hits[0]


def test_a_key_fails_the_check_even_after_it_was_removed(repo):
    path, commit = repo
    commit("notes.txt", KEY.encode())
    now = run("scan_secrets.py", path)
    assert now.returncode == 1 and "notes.txt:1:" in now.stdout
    commit("notes.txt", b"clean")
    later = run("scan_secrets.py", path)
    assert later.returncode == 1
    assert "history, commit" in later.stdout and "notes.txt" in later.stdout
    assert KEY not in now.stdout + later.stdout + now.stderr + later.stderr


def test_tracked_private_file_fails_the_check(repo):
    path, commit = repo
    commit(".env", b"X=1")
    assert run("check_files.py", path).returncode == 1


@pytest.mark.parametrize("name", [
    ".env", ".env.local", "prod.env", ".ENV", "zmiron.db", "zmiron.DB", "zmiron.db.bak", "a/x.db-wal", "x.sqlite-wal",
    "exports/1.json", "app/exports/1.json", "data/uploads/a.ogg", "models/m.bin",
])
def test_private_files_are_refused(name):
    assert bad_files([name]) == [name]


@pytest.mark.parametrize("name", [".env.example", "app/db.py", "data/recordings/one.mp3", "docs/exports.md", "app/environment.py"])
def test_normal_files_are_allowed(name):
    assert bad_files([name]) == []
