import asyncio
import json
from pathlib import Path

import pytest

from services.song_library import chart_audio, library_chart_path, list_charts


def write_chart(path, headers="", encoding="utf-8-sig"):
    text = "#ARTIST:Renée\n#TITLE:La nuit\n#BPM:120,5\n" + headers + "\n: 0 2 60 nuit\nE\n"
    path.write_bytes(text.encode(encoding))
    return path


def test_nested_charts_indexed_by_metadata_not_filename(tmp_path):
    album = tmp_path / "Collection"
    album.mkdir()
    write_chart(album / "track.TXT", encoding="cp1252")
    (album / "lyrics.txt").write_text("ordinary text")
    (album / "invalid.txt").write_text("#BPM:nan\n: 0 2 1 hi")
    assert list_charts(str(tmp_path)) == [
        {"artist": "Renée", "title": "La nuit", "chart": "Collection/track.TXT"}
    ]


def test_mix_and_vocal_references_relative_to_the_chart(tmp_path):
    (tmp_path / "tracks").mkdir()
    mix = tmp_path / "tracks" / "Song.ogg"
    vocals = tmp_path / "vocal.flac"
    mix.touch()
    vocals.touch()
    chart = write_chart(tmp_path / "song.txt", "#AUDIO:tracks\\song.ogg\n#VOCALS:vocal.flac")
    selected_mix, selected_vocals = chart_audio(chart)
    assert selected_mix.samefile(mix) and selected_vocals.samefile(vocals)


def test_missing_mix_header_can_match_one_audio_but_never_guess_between_two(tmp_path):
    chart = write_chart(tmp_path / "notes.txt")
    mix = tmp_path / "audio.mp3"
    mix.touch()
    assert chart_audio(chart) == (mix, None)
    (tmp_path / "another.ogg").touch()
    with pytest.raises(ValueError, match="No matching audio"):
        chart_audio(chart)


def test_chart_and_audio_cannot_escape_the_library(tmp_path):
    library = tmp_path / "songs"
    library.mkdir()
    outside = tmp_path / "outside.mp3"
    outside.touch()
    for ref in ("../outside.mp3", str(outside), "C:\\outside.mp3"):
        chart = write_chart(library / "notes.txt", f"#MP3:{ref}")
        with pytest.raises(ValueError, match="No matching audio"):
            chart_audio(chart)
    outside_chart = write_chart(tmp_path / "outside.txt")
    with pytest.raises(ValueError, match="missing"):
        library_chart_path(str(library), "../outside.txt")
    try:
        (library / "jump.txt").symlink_to(outside_chart)
        (library / "jump.mp3").symlink_to(outside)
    except OSError:
        pytest.skip("Symlinks unavailable")
    assert all(row["chart"] != "jump.txt" for row in list_charts(str(library)))
    with pytest.raises(ValueError, match="missing"):
        library_chart_path(str(library), "jump.txt")
    with pytest.raises(ValueError, match="No matching audio"):
        chart_audio(write_chart(library / "notes.txt", "#MP3:jump.mp3"))


class LibraryRequest:
    def __init__(self, path, chart="notes.txt", origin="tauri://localhost"):
        self.body = {"folder": str(path), "chart": chart}
        self.headers = {"origin": origin, "content-type": "application/json"}

    async def json(self):
        return self.body


def test_both_endpoints_require_the_app_origin(tmp_path):
    import main
    from fastapi import HTTPException

    request = LibraryRequest(tmp_path, origin="https://other.invalid")
    for route in [main.scan_song_library, main.open_library_chart]:
        with pytest.raises(HTTPException) as error:
            asyncio.run(route(request))
        assert error.value.status_code == 403


def test_open_copies_audio_and_reopens_the_saved_edit(tmp_path, monkeypatch):
    import main
    import librosa

    library = tmp_path / "library"
    library.mkdir()
    src_chart = write_chart(library / "notes.txt", "#MP3:mix.wav", encoding="cp1252")
    source = src_chart.read_bytes()
    (library / "mix.wav").write_bytes(b"mixed track")
    for setting in ("UPLOAD_DIR", "SESSIONS_DIR", "DOWNLOADS_DIR"):
        directory = tmp_path / setting
        directory.mkdir()
        monkeypatch.setattr(main, setting, str(directory))
    monkeypatch.setattr(main, "sessions", {})
    monkeypatch.setattr(main, "_normalize_audio_to_wav", lambda path, name: (path, name))
    monkeypatch.setattr(librosa, "get_duration", lambda **kwargs: 1)
    request = LibraryRequest(library)

    async def check():
        rows = await main.scan_song_library(request)
        assert rows["charts"][0]["chart"] == "notes.txt"
        opened = await main.open_library_chart(request)
        session_id = opened["session_id"]
        saved = main.sessions[session_id]
        assert saved["artist"] == "Renée" and opened["has_result"]
        assert Path(saved["original_audio"]).read_bytes() == b"mixed track"
        assert not Path(saved["original_audio"]).is_relative_to(library)
        saved["title"] = "Edited title"
        main.save_session(session_id)
        main.sessions.clear()
        main.load_sessions()
        reopened = json.loads((await main.open_library_chart(request)).body)
        assert reopened["session_id"] == session_id and reopened["title"] == "Edited title"
        assert set(main.sessions) == {session_id}

    asyncio.run(check())
    assert src_chart.read_bytes() == source
