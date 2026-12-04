import asyncio
import json
from pathlib import Path

import pytest

from services.song_library import chart_media, library_chart_path, list_charts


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
    media = chart_media(chart)
    assert media["original_audio"].samefile(mix) and media["vocal_audio"].samefile(vocals)


def test_missing_mix_header_can_match_one_audio_but_never_guess_between_two(tmp_path):
    chart = write_chart(tmp_path / "notes.txt", "#VIDEO:video.mp4")
    video = tmp_path / "video.mp4"
    video.touch()
    mix = tmp_path / "audio.mp3"
    mix.touch()
    assert chart_media(chart) == {"original_audio": mix, "video_file": video}
    (tmp_path / "another.ogg").touch()
    with pytest.raises(ValueError, match="No matching audio"):
        chart_media(chart)


def test_chart_and_audio_cannot_escape_the_library(tmp_path):
    library = tmp_path / "songs"
    library.mkdir()
    outside = tmp_path / "outside.mp3"
    outside.touch()
    for ref in ("../outside.mp3", str(outside), "C:\\outside.mp3"):
        chart = write_chart(library / "notes.txt", f"#MP3:{ref}")
        with pytest.raises(ValueError, match="No matching audio"):
            chart_media(chart)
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
        chart_media(write_chart(library / "notes.txt", "#MP3:jump.mp3"))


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


@pytest.fixture
def library(tmp_path, monkeypatch):
    import main
    import librosa

    library = tmp_path / "library"
    library.mkdir()
    for setting in ("UPLOAD_DIR", "SESSIONS_DIR", "DOWNLOADS_DIR"):
        directory = tmp_path / setting
        directory.mkdir()
        monkeypatch.setattr(main, setting, str(directory))
    monkeypatch.setattr(main, "sessions", {})
    monkeypatch.setattr(main, "_normalize_audio_to_wav", lambda path, name: (path, name))
    monkeypatch.setattr(librosa, "get_duration", lambda **kwargs: 1)
    return library


def test_open_recovers_missing_audio_and_reopens_the_saved_edit(library):
    import main

    src_chart = write_chart(library / "notes.txt", "#MP3:mix.wav\n#VOCALS:vocals.ogg", encoding="cp1252")
    source = src_chart.read_bytes()
    (library / "mix.wav").write_bytes(b"mixed track")
    (library / "vocals.ogg").write_bytes(b"vocal track")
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
        chart_file = Path(main.DOWNLOADS_DIR, saved["result"]["txt_file"])
        chart_file.write_text(chart_file.read_text().replace(": 0 2 60 nuit", ": 3 4 65 edited"))
        Path(saved["original_audio"]).unlink()
        Path(saved["vocal_audio"]).unlink()
        main.save_session(session_id)
        main.sessions.clear()
        main.load_sessions()
        reopened = json.loads((await main.open_library_chart(request)).body)
        assert reopened["session_id"] == session_id and reopened["title"] == "Edited title"
        assert ": 3 4 65 edited" in reopened["result"]["ultrastar_content"]
        assert reopened["has_original"] and reopened["has_vocals"]
        restored = main.sessions[session_id]
        assert Path(restored["original_audio"]).read_bytes() == b"mixed track"
        assert Path(restored["vocal_audio"]).read_bytes() == b"vocal track"
        Path(restored["vocal_audio"]).unlink()
        (library / "vocals.ogg").unlink()
        reopened = json.loads((await main.open_library_chart(request)).body)
        assert reopened["has_original"] and not reopened["has_vocals"]
        assert "#VOCALS:" not in reopened["result"]["ultrastar_content"]
        assert set(main.sessions) == {session_id}

    asyncio.run(check())
    assert src_chart.read_bytes() == source


def test_library_export_contains_owned_media_and_matching_chart_references(library, tmp_path):
    import main

    media = {"mix.mp3": b"mix", "picture.png": b"cover bytes", "wallpaper.jpg": b"background bytes",
             "video.webm": b"video bytes", "backing.mp3": b"instrumental bytes"}
    for name, content in media.items():
        (library / name).write_bytes(content)
    write_chart(library / "notes.txt", "#MP3:mix.mp3\n#COVER:picture.png\n#BACKGROUND:wallpaper.jpg\n"
                "#VIDEO:video.webm\n#VIDEOGAP:0,5\n#INSTRUMENTAL:backing.mp3\n#YOUTUBE:abcdefghijk")
    request = LibraryRequest(library)
    session_id = asyncio.run(main.open_library_chart(request))["session_id"]
    session = main.sessions[session_id]
    # Saving file metadata (as Export does) must not remove a local video with an independent YouTube link.
    request.body = {"youtube_url": "https://youtu.be/other000000", "video_gap": 0.5}
    asyncio.run(main.save_assets_meta(session_id, request))
    assert asyncio.run(main.get_cover(session_id)).media_type == "image/png"
    assert asyncio.run(main.get_bgimage(session_id)).media_type == "image/jpeg"
    includes = {"video": True, "instrumental": True}
    export_root = tmp_path / "export"
    export_root.mkdir()
    request.body = {"folder": str(export_root), "include": includes}
    result = asyncio.run(main.export_to_folder(session_id, request))
    exported = Path(result["path"])
    chart = next(exported.glob("*.txt")).read_text(encoding="utf-8")
    headers = dict(line[1:].split(":", 1) for line in chart.splitlines() if line.startswith("#"))
    assert float(headers["VIDEOGAP"]) == 0.5
    for field, tag, name in (("original_audio", "MP3", "mix.mp3"), ("cover_file", "COVER", "picture.png"),
                             ("bgimage_file", "BACKGROUND", "wallpaper.jpg"), ("video_file", "VIDEO", "video.webm"),
                             ("instrumental_audio", "INSTRUMENTAL", "backing.mp3")):
        owned_copy = Path(session[field])
        assert owned_copy.is_relative_to(Path(main.UPLOAD_DIR, session_id))
        assert (exported / headers[tag]).suffix == Path(name).suffix
        assert (exported / headers[tag]).read_bytes() == owned_copy.read_bytes() == media[name]
    asyncio.run(main.delete_session_endpoint(session_id))
    for name, content in media.items():
        assert (library / name).read_bytes() == content


def test_existing_library_session_recovers_missing_assets_once_and_keeps_replacements(library):
    import main

    (library / "mix.mp3").write_bytes(b"mix")
    (library / "original.jpg").write_bytes(b"source cover")
    (library / "bg.png").write_bytes(b"source background")
    write_chart(library / "notes.txt", "#MP3:mix.mp3\n#COVER:original.jpg\n#BACKGROUND:bg.png")
    request = LibraryRequest(library)
    session_id = asyncio.run(main.open_library_chart(request))["session_id"]
    session = main.sessions[session_id]
    # A previous-version session already has a hand-edited cover but lost the background header.
    asyncio.run(main.delete_bgimage(session_id))
    session.pop("library_assets_imported")
    replacement = Path(session["cover_file"])
    replacement.write_bytes(b"replacement cover")
    session["title"] = "Already edited"
    resumed = json.loads(asyncio.run(main.open_library_chart(request)).body)
    assert resumed["title"] == "Already edited"
    assert Path(session["cover_file"]) == replacement and replacement.read_bytes() == b"replacement cover"
    assert Path(session["bgimage_file"]).read_bytes() == b"source background"
    assert "#BACKGROUND:" in resumed["result"]["ultrastar_content"]
    asyncio.run(main.delete_bgimage(session_id))
    asyncio.run(main.open_library_chart(request))
    assert "bgimage_file" not in session
