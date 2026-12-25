import hashlib
import io
import wave

import pytest

from app import transcriber
from app.db import connect
from app.transcriber import RATE, NoTranscript, Transcriber, audio_type, decode, transcribe_next
from app.worker import process_next
from tests.test_api import ORIGIN, filled, signed_in  # noqa: F401 (fixture)

PHONE = "+972000000001"


def sound(seconds: float, rate: int = 8000) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x00\x10" * int(seconds * rate))
    return file.getvalue()


def upload(client, data=None, phone=PHONE, **headers):
    return client.post("/api/recordings", content=sound(1) if data is None else data,
                       headers={**ORIGIN, "Content-Type": "application/octet-stream", "X-Phone": phone, **headers})


class Says:
    """A transcriber with one answer."""

    def __init__(self, answer):
        self.answer = answer

    def text(self, path):
        assert path.is_file()
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def stopped(filled, monkeypatch):  # noqa: F811
    """The background thread does nothing, so that a test takes the steps itself."""
    monkeypatch.setattr("app.transcriber.transcribe_next", lambda *a: None)


@pytest.mark.parametrize("data, kind", [
    (b"OggS\x00\x02", "ogg"), (sound(0.1), "wav"), (b"\x00\x00\x00\x20ftypM4A ", "m4a"), (b"ID3\x04\x00", "mp3"), (b"\xff\xfb\x90\x64", "mp3"),
    (b"\xff\xf3\x90\x64", "mp3"), (b"RIFF\x00\x00\x00\x00AVI ", None), (b"%PDF-1.7", None), (b"<html>", None), (b"MZ\x90\x00", None), (b"", None),
    (b"\xff\xfe\x00\x00", None)])
def test_the_type_comes_from_the_content(data, kind):
    assert audio_type(data) == kind


@pytest.mark.parametrize("seconds, fits", [(1, True), (179, True), (180, True), (181, False)])
def test_three_minutes_are_included(tmp_path, seconds, fits):
    file = tmp_path / "a.wav"
    file.write_bytes(sound(seconds))
    if fits:
        assert abs(len(decode(file)) / RATE - seconds) < 0.1
    else:
        with pytest.raises(NoTranscript, match="too long"):
            decode(file)


@pytest.mark.parametrize("data", [sound(0), b"OggS" + b"\x00" * 200, sound(1)[:20], b""])
def test_a_broken_or_empty_file_has_no_transcript(tmp_path, data):
    file = tmp_path / "a.wav"
    file.write_bytes(data)
    with pytest.raises(NoTranscript):
        decode(file)


def test_an_odd_sample_rate_is_refused_before_decoding(tmp_path):
    file = tmp_path / "a.wav"
    file.write_bytes(sound(0.0005, rate=200_000_000))
    with pytest.raises(NoTranscript, match="sample rate"):
        decode(file)


def test_a_declared_length_is_checked_before_decoding(tmp_path):
    file = tmp_path / "a.wav"
    file.write_bytes(sound(400))
    with pytest.raises(NoTranscript, match="too long"):
        decode(file)


def test_a_transcript_that_could_not_be_stored_reaches_a_clerk(signed_in, settings):  # noqa: F811
    new = upload(signed_in).json()["id"]
    with connect(settings.db_path) as con:
        con.execute("UPDATE messages SET status = 'transcribing', reason = NULL WHERE id = ?", (new,))
    signed_in.app.state.listener.wake()
    for _ in range(300):
        seen = signed_in.get(f"/api/messages/{new}").json()
        if seen["status"] == "manual":
            break
    assert (seen["status"], seen["reason"]) == ("manual", "recording")


def test_a_late_failure_does_not_touch_a_message_that_is_read_already(stopped, signed_in, settings):  # noqa: F811
    new = upload(signed_in).json()["id"]

    class Late(Says):
        def text(self, path):  # another server finished the same recording meanwhile
            with connect(settings.db_path) as con:
                con.execute("UPDATE messages SET status = 'processing', transcript = 'x' WHERE id = ?", (new,))
            raise NoTranscript("empty")

    transcribe_next(settings.db_path, settings.upload_path, Late(""))
    assert rows(settings, "SELECT status FROM messages WHERE id = ?", new) == [("processing",)]


def test_a_recording_becomes_a_draft_with_its_transcript_and_player(stopped, signed_in, settings):  # noqa: F811
    data = sound(1)
    new = upload(signed_in, data).json()["id"]
    seen = signed_in.get(f"/api/messages/{new}").json()
    assert (seen["status"], seen["kind"], seen["text"], seen["has_audio"]) == ("queued", "audio", "", True) and "audio_path" not in seen
    assert process_next(settings.db_path, None) is None  # nothing to read before the transcript
    assert transcribe_next(settings.db_path, settings.upload_path, Says("5 עגבניות")) == new
    assert transcribe_next(settings.db_path, settings.upload_path, Says("x")) is None
    assert signed_in.get(f"/api/messages/{new}").json()["text"] == "5 עגבניות"
    r = signed_in.get(f"/api/messages/{new}/audio")
    assert r.content == data and r.headers["content-type"] == "audio/wav"
    assert signed_in.get(f"/api/messages/{new}/audio", headers={"Range": "bytes=0-3"}).content == b"RIFF"
    signed_in.cookies.clear()
    assert signed_in.get(f"/api/messages/{new}/audio").status_code == 401


@pytest.mark.parametrize("problem", [NoTranscript("too long"), NoTranscript("empty"), RuntimeError("secret words"), MemoryError()])
def test_without_a_transcript_a_clerk_listens(stopped, signed_in, settings, problem, caplog):  # noqa: F811
    new = upload(signed_in).json()["id"]
    transcribe_next(settings.db_path, settings.upload_path, Says(problem))
    seen = signed_in.get(f"/api/messages/{new}").json()
    assert (seen["status"], seen["reason_text"], seen["has_audio"]) == ("manual", "להאזין ולהקליד ידנית", True)
    assert seen["customer"] and seen["draft"] is None  # who it is comes from the phone
    assert "secret" not in caplog.text


def test_one_bad_recording_does_not_stop_the_next(stopped, signed_in, settings):  # noqa: F811
    first, second = (upload(signed_in).json()["id"] for _ in range(2))
    (settings.upload_path / next(iter(rows(settings, "SELECT audio_path FROM messages WHERE id = ?", first)))[0]).unlink()

    class Reads(Says):
        def text(self, path):
            path.read_bytes()
            return self.answer

    assert [transcribe_next(settings.db_path, settings.upload_path, Reads("5 עגבניות")) for _ in range(3)] == [first, second, None]
    assert [r[0] for r in rows(settings, "SELECT status FROM messages WHERE id IN (?, ?) ORDER BY id", first, second)] == ["manual", "queued"]


def rows(settings, sql, *values):
    with connect(settings.db_path) as con:
        return [tuple(r) for r in con.execute(sql, values)]


def test_what_is_refused_leaves_nothing(signed_in, settings, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.api.MAX_BYTES", 1000)
    before = rows(settings, "SELECT count(*) FROM messages")
    for r, status in ((upload(signed_in, b"%PDF-1.7"), 415), (upload(signed_in, b""), 415), (upload(signed_in, b"OggS" + b"\0" * 997), 413),
                      (upload(signed_in, phone="12"), 422), (upload(signed_in, phone=""), 422), (upload(signed_in, Origin="http://evil.example"), 403)):
        assert r.status_code == status and r.json()["error"]
    assert rows(settings, "SELECT count(*) FROM messages") == before and not settings.upload_path.exists()
    assert upload(signed_in, b"OggS" + b"\0" * 996).status_code == 200  # exactly at the limit


def test_recordings_count_in_the_hourly_limit(signed_in, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.api.MESSAGES_PER_HOUR", 1)
    assert [upload(signed_in).status_code for _ in range(2)] == [200, 429]


def test_the_name_of_the_file_on_disk_is_ours(stopped, signed_in, settings):  # noqa: F811
    upload(signed_in, **{"X-File-Name": "../../evil.exe"})
    file, = settings.upload_path.iterdir()
    assert file.suffix == ".wav" and len(file.stem) == 36


def test_modes(tmp_path):
    file = tmp_path / "a.wav"
    file.write_bytes(sound(1))
    key = hashlib.sha256(sound(1)).hexdigest()
    assert Transcriber("replay", saved={key: " שלום "}).text(file) == "שלום"
    for silent in (Transcriber("replay"), Transcriber("off", saved={key: "x"}), Transcriber("live", model=tmp_path / "no model")):
        with pytest.raises(NoTranscript):
            silent.text(file)


def test_the_background_thread_does_the_work(signed_in, settings):  # noqa: F811
    """Mode "off" has no transcripts, so the message must reach a clerk without anybody asking."""
    new = upload(signed_in).json()["id"]
    for _ in range(200):
        if signed_in.get(f"/api/messages/{new}").json()["status"] == "manual":
            return
    pytest.fail("still waiting")


def test_health_sees_a_dead_listener(client):
    assert client.get("/health").status_code == 200
    client.app.state.listener.stop()
    assert client.get("/health").status_code == 503
