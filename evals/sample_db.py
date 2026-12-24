"""A temporary database with the sample data, for evals and tests."""
import tempfile
from pathlib import Path

from app.db import connect, init_db
from app.matcher import Catalogue, load_catalogue
from app.seed import load_samples


def build(folder: Path) -> Path:
    path = folder / "samples.db"
    init_db(path)
    load_samples(path)
    return path


def sample_catalogue() -> Catalogue:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, connect(build(Path(folder))) as con:
        return load_catalogue(con)
