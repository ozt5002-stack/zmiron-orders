"""Recordings -> text, on this computer (R-15, D-05). A recording never leaves the server.

Needs `requirements-audio.txt` and the model in `models/`. Without them, and in demo mode for a recording that has no
saved transcript, the message goes to a clerk with a player: "להאזין ולהקליד ידנית".
"""
import hashlib
import json
import logging
import threading
from pathlib import Path

from app.config import ROOT, Settings
from app.db import connect
from app.worker import IDLE_SECONDS, give_up, to_manual

log = logging.getLogger(__name__)
MODEL = ROOT / "models" / "ivrit-turbo"
SAVED = ROOT / "data" / "recorded_transcripts.json"  # sha256 of the file -> text, for demo mode
RATE = 16_000
MAX_SECONDS = 180  # exactly 3:00 is included
THREADS = 4
FRAME_SLACK = 0.1  # encoders pad the last frame, so a file of 3:00 decodes to slightly more

MAX_BYTES = 10 * 1024 * 1024
SIGNATURES = {"ogg": (0, b"OggS"), "wav": (0, b"RIFF"), "m4a": (4, b"ftyp"), "mp3": (0, b"ID3")}
MIME = {"ogg": "audio/ogg", "wav": "audio/wav", "m4a": "audio/mp4", "mp3": "audio/mpeg"}


class NoTranscript(Exception):
    """The recording cannot become text: too long, empty, broken, or there is no model."""


def audio_type(data: bytes) -> str | None:
    """From the content, never from the name: ogg (WhatsApp), mp3, m4a or wav."""
    for kind, (start, mark) in SIGNATURES.items():
        if data[start:start + len(mark)] == mark and (kind != "wav" or data[8:12] == b"WAVE"):
            return kind
    if len(data) > 2 and data[0] == 0xFF and data[1] & 0xE6 == 0xE2:  # mp3 without a title: MPEG layer 3
        return "mp3"
    return None


def decode(path: Path, max_seconds: float = MAX_SECONDS):
    """Mono sound at 16 kHz. Stops reading as soon as the recording is too long."""
    import av  # only live mode needs the audio packages
    import numpy as np

    limit, parts, samples = int((max_seconds + FRAME_SLACK) * RATE), [], 0
    try:
        with av.open(str(path)) as file:
            stream = file.streams.audio[0]
            if not 8_000 <= stream.codec_context.sample_rate <= 192_000:  # a small file that declares a huge rate would fill the memory
                raise NoTranscript("odd sample rate")
            if stream.duration and stream.duration * stream.time_base > 2 * max_seconds:  # twice: some files only guess it
                raise NoTranscript("too long")
            resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            for frame in file.decode(audio=0):
                for piece in resampler.resample(frame):
                    parts.append(piece.to_ndarray().reshape(-1))
                    samples += len(parts[-1])
                if samples > limit:
                    raise NoTranscript("too long")
            parts += [piece.to_ndarray().reshape(-1) for piece in resampler.resample(None)]
    except (av.FFmpegError, IndexError, ValueError) as error:
        raise NoTranscript(f"unreadable: {type(error).__name__}") from None
    if not samples:
        raise NoTranscript("empty")
    return np.concatenate(parts).astype(np.float32) / 32768


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_saved() -> dict[str, str]:
    return json.loads(SAVED.read_text(encoding="utf-8")) if SAVED.exists() else {}


class Transcriber:
    def __init__(self, mode: str, model: Path = MODEL, saved: dict[str, str] | None = None):
        self.mode, self.model, self.saved = mode, model, saved or {}
        self._whisper = None

    def text(self, path: Path) -> str:
        """Raises NoTranscript."""
        if self.mode == "off":
            raise NoTranscript("off")
        if self.mode == "replay":
            text = self.saved.get(fingerprint(path), "")
        else:
            text = self._listen(decode(path))
        if not text.strip():
            raise NoTranscript("empty")
        return text.strip()

    def load(self) -> None:
        """Takes about 15 seconds, so live mode does it at the start and not at the first recording."""
        if self.mode != "live" or self._whisper is not None:
            return
        if not self.model.exists():
            raise NoTranscript("the model is not installed")
        from faster_whisper import WhisperModel
        self._whisper = WhisperModel(str(self.model), device="cpu", compute_type="int8", cpu_threads=THREADS, local_files_only=True)

    def _listen(self, sound) -> str:
        self.load()
        # The fast settings of the speed check (docs/05-plan.md). The filter keeps silence from becoming invented words.
        segments, _ = self._whisper.transcribe(sound, language="he", beam_size=1, temperature=0, without_timestamps=True,
                                               condition_on_previous_text=False, vad_filter=True)
        return " ".join(segment.text.strip() for segment in segments)


def app_transcriber(settings: Settings) -> Transcriber:
    return Transcriber(settings.llm_mode, saved=load_saved() if settings.llm_mode == "replay" else None)


def transcribe_next(db_path: Path, folder: Path, transcriber: Transcriber) -> int | None:
    """Handle one recording. Returns its message id, or None when there is none."""
    with connect(db_path, write=True) as con:
        message = con.execute(
            "UPDATE messages SET status = 'transcribing', reason = NULL WHERE id = (SELECT id FROM messages"
            " WHERE status = 'queued' AND kind = 'audio' AND transcript IS NULL ORDER BY id LIMIT 1) RETURNING *").fetchone()
    if message is None:
        return None
    try:
        text = transcriber.text(folder / message["audio_path"])
        with connect(db_path, write=True) as con:
            con.execute("UPDATE messages SET transcript = ?, status = 'queued' WHERE id = ? AND status = 'transcribing'", (text, message["id"]))
    except Exception as error:  # the type or our own code only, never the words
        log.warning("recording of message %s: %s", message["id"], error if isinstance(error, NoTranscript) else type(error).__name__)
        to_manual(db_path, message, "recording", "transcribing")
    return message["id"]


class Listener:
    """Its own thread: written messages never wait for a recording."""

    def __init__(self, db_path: Path, folder: Path, transcriber: Transcriber, on_text=lambda: None):
        self.db_path, self.folder, self.transcriber, self.on_text = db_path, folder, transcriber, on_text
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, name="listener", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def alive(self) -> bool:
        return self._thread.is_alive()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        try:
            self.transcriber.load()
        except Exception as error:  # recordings go to a clerk until this is fixed; written messages are not affected
            log.warning("no transcription: %s", error if isinstance(error, NoTranscript) else type(error).__name__)
        while not self._stop.is_set():
            self._wake.clear()
            try:
                give_up(self.db_path, "transcribing", "recording")  # its transcript could not be stored
                while not self._stop.is_set() and transcribe_next(self.db_path, self.folder, self.transcriber) is not None:
                    self.on_text()
            except Exception as error:  # the database failed; the message is put back at the next start
                log.error("listener: %s", type(error).__name__)
            self._wake.wait(IDLE_SECONDS)
