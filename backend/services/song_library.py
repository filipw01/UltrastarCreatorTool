"""Find UltraStar charts and their audio inside a user-selected songs folder."""

import math
import os
import re
import shutil
import tempfile
from pathlib import Path, PureWindowsPath

AUDIO_TYPES = {".mp3", ".ogg", ".oga", ".opus", ".wav", ".m4a", ".aac", ".flac", ".mp4", ".webm"}


def decode_chart(data: bytes) -> str:
    """Older song packs often use Windows-1252."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _root(folder: str) -> Path:
    root = Path(folder).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("Choose an existing songs folder using its full path.")
    return root.resolve()


def _headers(path: Path) -> dict:
    # Only the headers and first note are needed for the index, even for long charts.
    with path.open("rb") as source:
        raw = source.read(65536)
        # Drop a partial final line from a long file before choosing its encoding.
        if len(raw) == 65536:
            raw = raw[:max(raw.rfind(b"\n"), raw.rfind(b"\r"), 0)]
        sample = decode_chart(raw)
    headers = {}
    for line in sample.splitlines():
        line = line.strip()
        if line.startswith("#") and ":" in line:
            key, value = line[1:].split(":", 1)
            headers[key.upper()] = value.strip()
        elif re.match(r"^(?:[:*RGF]|[RF]:)\s+-?\d+\s+\d+\s+-?\d+", line):
            try:
                bpm = float(headers.get("BPM", "").replace(",", "."))
            except ValueError:
                return {}
            return headers if math.isfinite(bpm) and bpm > 0 else {}
    return {}


def list_charts(folder: str) -> list:
    root = _root(folder)
    charts = []

    def walk_error(exc):
        if Path(exc.filename) == root:
            raise exc

    for directory, dirs, files in os.walk(root, onerror=walk_error):
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        for name in files:
            if name.startswith(".") or not name.lower().endswith(".txt"):
                continue
            path = Path(directory, name)
            if path.is_symlink() or not path.is_file():
                continue
            try:
                headers = _headers(path)
            except OSError:
                continue
            if headers:
                charts.append({"chart": path.relative_to(root).as_posix(), "artist": headers.get("ARTIST", ""),
                               "title": headers.get("TITLE") or path.stem})
    return sorted(charts, key=lambda row: (row["artist"].casefold(), row["title"].casefold(), row["chart"]))


def _relative_file(directory: Path, name: str, suffixes: set) -> Path | None:
    relative = Path(name.replace("\\", "/"))
    if not name or relative.is_absolute() or PureWindowsPath(name).drive or ".." in relative.parts:
        return None
    path = directory / relative
    if path.suffix.lower() not in suffixes:
        return None
    # Match the spelling exactly first. Charts from case-insensitive file systems
    # can also refer to SONG.MP3 as song.mp3.
    parent = path.parent.resolve()
    if not parent.is_relative_to(directory) or not parent.is_dir():
        return None
    if not path.exists():
        matches = [p for p in parent.iterdir() if p.name.casefold() == path.name.casefold()]
        if len(matches) != 1:
            return None
        path = matches[0]
    resolved = path.resolve()
    return resolved if (resolved.is_relative_to(directory) and resolved.suffix.lower() in suffixes
                        and resolved.is_file()) else None


def library_chart_path(folder: str, chart: str) -> Path:
    root = _root(folder)
    path = _relative_file(root, chart, {".txt"})
    if not path:
        raise ValueError("The chart is missing from the selected songs folder. Refresh the list.")
    return path


def chart_media(path: Path, require_audio: bool = True) -> dict:
    headers = _headers(path)
    if not headers:
        raise ValueError("This file is missing UltraStar notes or a valid BPM.")
    directory = path.parent
    vocals = _relative_file(directory, headers.get("VOCALS", ""), AUDIO_TYPES)
    mix_name = headers.get("AUDIO") or headers.get("MP3")
    mix = _relative_file(directory, mix_name, AUDIO_TYPES) if mix_name else None
    media = {}
    images = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
    videos = {".mp4", ".m4v", ".webm", ".mkv", ".avi", ".mov", ".mpg", ".mpeg", ".wmv", ".flv"}
    for key, header, types in (("cover_file", "COVER", images), ("bgimage_file", "BACKGROUND", images),
                               ("video_file", "VIDEO", videos), ("instrumental_audio", "INSTRUMENTAL", AUDIO_TYPES)):
        media[key] = _relative_file(directory, headers.get(header, ""), types)
    if not mix_name:
        # Without a mix header, prefer an audio file named after the chart.
        reserved = [f for f in (vocals, media["instrumental_audio"], media["video_file"]) if f]
        candidates = [p for p in directory.iterdir() if p.suffix.lower() in AUDIO_TYPES and not p.is_symlink()
                      and p.is_file() and not any(p.samefile(asset) for asset in reserved)]
        matching = [p for p in candidates if p.stem.casefold() == path.stem.casefold()]
        pool = matching or candidates
        if len(pool) == 1:
            mix = pool[0]
    if require_audio and not mix and not vocals:
        raise ValueError("No matching audio found. Check the chart’s #MP3, #AUDIO or #VOCALS filename.")
    if vocals and mix and vocals.samefile(mix):
        vocals = None
    media.update(original_audio=mix, vocal_audio=vocals)
    return {key: source for key, source in media.items() if source}


def copy_library_media(sources: dict, session_dir: Path, normalize_audio) -> dict:
    """Copy a set of assets before publishing any paths. A failed copy leaves earlier edits and assets intact."""
    if not sources:
        return {}
    session_dir.mkdir(parents=True, exist_ok=True)
    target = Path(tempfile.mkdtemp(prefix="library-", dir=session_dir))
    copied = {}
    try:
        for key, source in sources.items():
            dest = target / (key + source.suffix.lower())
            shutil.copyfile(source, dest)
            filename = str(dest)
            if key in ("original_audio", "vocal_audio", "instrumental_audio"):
                filename, _ = normalize_audio(filename, dest.name)
            copied[key] = filename
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return copied
