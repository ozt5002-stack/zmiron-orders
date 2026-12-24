import pytest

from scripts.check_files import bad_files
from scripts.scan_secrets import scan


def test_planted_key_is_found_and_not_printed(tmp_path):
    key = "sk-" + "ant-" + "a1B2" * 8  # built here so this file itself stays clean
    f = tmp_path / "notes.txt"
    f.write_text(f"first line\nkey = {key}\n")
    hits = scan([f])
    assert len(hits) == 1 and hits[0].endswith(":2: Anthropic key")
    assert key not in hits[0]


def test_clean_file_passes(tmp_path):
    f = tmp_path / "ok.txt"
    f.write_text("the prefix sk-ant- alone is not a key")
    assert scan([f]) == []


@pytest.mark.parametrize("name", [".env", ".env.local", "zmiron.db", "a/x.db-wal", "exports/1.json", "uploads/a.ogg", "models/m.bin"])
def test_private_files_are_refused(name):
    assert bad_files([name]) == [name]


@pytest.mark.parametrize("name", [".env.example", "app/db.py", "data/recordings/one.mp3", "docs/exports.md"])
def test_normal_files_are_allowed(name):
    assert bad_files([name]) == []
