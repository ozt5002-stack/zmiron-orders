"""Save the model's answers for demo mode.  python -m evals.record

Runs every sample message through the product itself, in a temporary database. An answer that is already saved for the
same prompt and input is used again; only what is missing calls Claude (needs a key, costs money). Answers that nothing asks
for any more are dropped. New recordings are transcribed on this computer.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import anthropic

from app import transcriber
from app.config import Settings, load_settings
from app.db import connect, init_db
from app.llm import RECORDINGS, Llm, RunLedger, live_client, load_recordings, recording_key
from app.seed import load_messages, load_samples
from app.worker import process_next


class Recorder(Llm):
    def __init__(self, known: dict, model: str, cap: float):
        super().__init__("live", model, RunLedger(cap), live_client())
        self.known, self.used = known, {}

    def ask(self, step, system, user, shape):
        key = recording_key(step, system, user, anthropic.transform_schema(shape))
        answer = shape.model_validate(self.known[key]) if key in self.known else super().ask(step, system, user, shape)
        self.used[key] = answer.model_dump()
        return answer


class Listener(transcriber.Transcriber):
    """Keeps what it hears by the content of the file, as demo mode looks it up."""

    def __init__(self, known: dict):
        super().__init__("live")
        self.known, self.used = known, {}

    def text(self, path: Path) -> str:
        key = transcriber.fingerprint(path)
        self.used[key] = self.known.get(key) or super().text(path)
        return self.used[key]


def save(path: Path, content: dict) -> None:
    path.write_text(json.dumps(content, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cap", type=float, default=1.0)
    args = parser.parse_args()
    load_settings()  # reads .env
    llm = Recorder(load_recordings(), Settings.llm_model, args.cap)
    listener = Listener(transcriber.load_saved())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        db, uploads = Path(folder) / "record.db", Path(folder) / "uploads"
        init_db(db)
        load_samples(db)
        count = load_messages(db, uploads)
        while transcriber.transcribe_next(db, uploads, listener) is not None or process_next(db, llm) is not None:
            pass
        with connect(db) as con:
            failed = [tuple(r) for r in con.execute("SELECT external_id, reason FROM messages WHERE reason IN ('failed', 'cap', 'recording')")]
    print(f"{count} messages, {len(llm.used)} answers, {len(listener.used)} transcripts, new calls {len(llm.ledger.calls)},"
          f" cost {llm.ledger.spent():.4f} USD, failed {failed}")
    if failed:
        return 1  # keep the old files
    save(RECORDINGS, llm.used)
    save(transcriber.SAVED, listener.used)
    return 0


if __name__ == "__main__":
    sys.exit(main())
