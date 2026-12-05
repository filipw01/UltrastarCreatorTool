"""Write game-ready song files without running media conversions on every chart edit."""

import asyncio
import json
import re
import subprocess
import tempfile
from pathlib import Path
from threading import Event

from services.audio_export import AUDIO_FORMATS, audio_for_export
from services.lyrics_search import normalize
from services.song_export import export_file
from services.ultrastar import format_for_download
from services.youtube import VIDEO_HEIGHTS, video_id

DEFAULT_SETTINGS = {"folder": "", "video_height": 720, "audio_format": "mp3"}

_MEDIA = {
    "MP3": ("original_audio", ""),
    "VOCALS": ("vocal_audio", " [VOC]"),
    "INSTRUMENTAL": ("instrumental_audio", " [INSTR]"),
    "COVER": ("cover_file", " [CO]"),
    "BACKGROUND": ("bgimage_file", " [BG]"),
}


def read_settings(path):
    try:
        return {**DEFAULT_SETTINGS, **json.loads(Path(path).read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        return DEFAULT_SETTINGS.copy()


def write_settings(path, values):
    folder = str(values.get("folder") or "").strip()
    if folder:
        folder_path = Path(folder).expanduser()
        if not folder_path.is_absolute() or not folder_path.is_dir():
            raise ValueError("Choose an existing folder for your songs.")
        folder = str(folder_path.resolve())
    height = values.get("video_height", DEFAULT_SETTINGS["video_height"])
    fmt = values.get("audio_format", DEFAULT_SETTINGS["audio_format"])
    if height not in VIDEO_HEIGHTS or fmt not in AUDIO_FORMATS:
        raise ValueError("Choose a supported video quality and audio format.")
    settings = {"folder": folder, "video_height": height, "audio_format": fmt}
    export_file(str(path), json.dumps(settings).encode())
    return settings


def output_folder(root, stem, session_id, previous=None):
    if previous:
        target = Path(previous)
        marker = target / ".ultrastar-creator"
        if target.is_symlink() or marker.is_symlink() or not marker.is_file() or marker.read_text() != session_id:
            raise ValueError("The song's output folder was moved or changed. Restore it to resume autosaving.")
        return target
    root = Path(root)
    if not root.is_dir():
        raise ValueError("The songs folder is unavailable. Check the folder in Settings.")
    # Existing folders may be unrelated songs. Reserve a new one without overwriting them.
    number = 1
    while True:
        target = root / (stem if number == 1 else f"{stem} ({number})")
        try:
            target.mkdir()
        except FileExistsError:
            number += 1
            continue
        (target / ".ultrastar-creator").write_text(session_id)
        return target


def source_signature(path):
    info = Path(path).stat()
    return [str(path), info.st_size, info.st_mtime_ns]


def sync_media(directory, stem, session, saved, audio_format, ffmpeg):
    media = {}
    for tag, (key, label) in _MEDIA.items():
        path = session.get(key)
        if not path or not Path(path).is_file():
            continue
        audio = tag in {"MP3", "VOCALS", "INSTRUMENTAL"}
        signature = [*source_signature(path), audio_format if audio else None]
        old = saved.get(tag, {})
        if old.get("signature") == signature and (directory / old["name"]).is_file():
            media[tag] = old
            continue
        source, temporary = audio_for_export(path, audio_format, ffmpeg) if audio else (path, False)
        name = f"{stem}{label}{Path(source).suffix.lower()}"
        try:
            export_file(str(directory / name), source)
        finally:
            if temporary:
                Path(source).unlink(missing_ok=True)
        media[tag] = {"name": name, "signature": signature}
    return media


def write_chart(directory, stem, content, media, include_video):
    owned = {*_MEDIA, "AUDIO", "VIDEO"}
    if not include_video or "VIDEO" not in media:
        owned.add("VIDEOGAP")
    game_chart = format_for_download(content)
    lines = [line for line in game_chart.splitlines()
             if not (line.startswith("#") and line[1:].partition(":")[0].upper() in owned)]
    if "MP3" not in media and "VOCALS" in media:
        media = {**media, "MP3": media["VOCALS"]}
    first_note = next((i for i, line in enumerate(lines) if not line.startswith("#")), len(lines))
    lines[first_note:first_note] = [f"#{tag}:{asset['name']}" for tag, asset in media.items()]
    text = "\r\n".join(lines) + "\r\n"
    path = directory / f"{stem}.txt"
    data = text.encode("utf-8")
    if not path.is_file() or path.read_bytes() != data:
        export_file(str(path), data)
    return str(path)


def find_video(youtube, artist, title):
    if not artist or not title:
        raise ValueError("Enter the artist and title or set a video link.")
    wanted = normalize(artist), normalize(title)
    videos = youtube.search(f"{artist} {title} official music video"[:200])
    fallback = None
    for video in videos:
        song = video["song"]
        if (normalize(song["artist"]), normalize(song["title"])) != wanted:
            continue
        vid = video_id(video["url"])
        if re.search(r"\bofficial (?:music )?video\b", video["title"], re.IGNORECASE):
            return vid
        if not re.search(r"\b(?:lyric(?:s)?(?: video)?|official audio|audio only)\b", video["title"], re.IGNORECASE):
            fallback = fallback or vid
    if fallback:
        return fallback
    raise ValueError("No matching music video found. Set a YouTube video link in Song files.")


def prepare_video(youtube_factory, ffmpeg, settings, session, work_dir, cancelled):
    height = settings["video_height"]
    local = session.get("video_file")
    override = session.get("song_video_url")
    if local and Path(local).is_file() and not override and not session.get("video_source"):
        video = Path(work_dir, "video.mp4")
        result = subprocess.run(
            [ffmpeg or "ffmpeg", "-y", "-i", local, "-map", "0:v:0", "-map", "0:a:0?",
             "-vf", f"scale=-2:trunc(min(ih\\,{height})/2)*2", "-c:v", "libx264", "-crf", "24", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "128k", str(video)],
            capture_output=True, timeout=600,
        )
        if result.returncode:
            raise ValueError("Couldn't prepare the local video at the preferred quality.")
        return str(video)
    youtube = youtube_factory()
    vid = video_id(override or session.get("youtube_url") or "")
    vid = vid or find_video(youtube, session.get("artist"), session.get("title"))
    return youtube.download_video(vid, str(work_dir), cancelled=cancelled, max_height=height)


def video_spec(session, settings):
    if session.get("song_video_excluded"):
        return None
    local = session.get("video_file")
    url = session.get("song_video_url") or session.get("youtube_url")
    height = settings["video_height"]
    if local and Path(local).is_file() and not session.get("song_video_url") and not session.get("video_source"):
        return [height, "local", *source_signature(local)]
    return [height, "youtube", video_id(url)] if url else [height, "search", session.get("artist"), session.get("title")]


class SongAutosave:
    def __init__(self, settings, persist, song_name, youtube, ffmpeg):
        self.settings = settings
        self.persist = persist
        self.song_name = song_name
        self.youtube = youtube
        self.ffmpeg = ffmpeg
        self.jobs = {}

    def status(self, session):
        job = self.jobs.get(session["id"], {})
        output = session.get("song_output", {})
        return {"path": output.get("path"), "saving": bool(job.get("writer")),
                "error": job.get("error"), "video_status": job.get("video_status"),
                "include_video": not session.get("song_video_excluded"),
                "video_url": session.get("song_video_url") or "",
                "video_gap": session.get("video_gap") or 0}

    def schedule(self, session, *, retry_video=False):
        if not (session.get("result") or {}).get("ultrastar_content"):
            return
        sid = session["id"]
        job = self.jobs.setdefault(sid, {})
        job["dirty"] = True
        if retry_video:
            job.pop("failed_video", None)
        if not job.get("writer"):
            job["writer"] = asyncio.create_task(self._save(session, job))

    async def _save(self, session, job):
        try:
            while job.pop("dirty", False):
                try:
                    await self._write(session, job, self.settings())
                    job.pop("error", None)
                except (OSError, ValueError) as error:
                    job["error"] = str(error)
        finally:
            job.pop("writer", None)

    async def _write(self, session, job, settings):
        output = session.get("song_output", {})
        if not settings["folder"] and not output.get("directory"):
            return
        stem = output.get("stem") or self.song_name(session)
        directory = output_folder(settings["folder"], stem, session["id"], output.get("directory"))
        if not output:
            output = session["song_output"] = {"directory": str(directory), "stem": stem}
            self.persist(session["id"])
        previous = output.get("media", {})
        media = await asyncio.to_thread(sync_media, directory, stem, dict(session), previous,
                                        settings["audio_format"], self.ffmpeg())
        spec = video_spec(session, settings)
        video = output.get("video", {})
        if spec is not None and video.get("spec") == spec and (directory / video["name"]).is_file():
            media["VIDEO"] = video
            job["video_status"] = "Video saved"
        content = session["result"]["ultrastar_content"]
        # Video timing comes from the current song options, including changes made between chart edits.
        content = "\n".join(line for line in content.splitlines() if not line.upper().startswith("#VIDEOGAP:"))
        if "VIDEO" in media and session.get("video_gap"):
            content = f"#VIDEOGAP:{session['video_gap']}\n" + content
        output["path"] = await asyncio.to_thread(write_chart, directory, stem, content, media, spec is not None)
        output["media"] = {tag: value for tag, value in media.items() if tag != "VIDEO"}
        self.persist(session["id"])
        # Remove obsolete app-owned files only after publishing the new chart.
        names = {asset["name"] for asset in media.values()}
        for entry in previous.values():
            if entry["name"] not in names:
                (directory / entry["name"]).unlink(missing_ok=True)
        obsolete = output.pop("obsolete_video", None)
        if obsolete and obsolete not in names:
            (directory / obsolete).unlink(missing_ok=True)
        if spec is None:
            job["video_status"] = "Video excluded"
            if video:
                (directory / video["name"]).unlink(missing_ok=True)
                output.pop("video", None)
                self.persist(session["id"])
        active = job.get("video_job")
        if active and active[0] != spec:
            active[1].set()
        if spec is not None and "VIDEO" not in media and not active and job.get("failed_video") != spec:
            cancelled = Event()
            job["video_status"] = "Preparing video…"
            job["video_job"] = (spec, cancelled)
            asyncio.create_task(self._video(session, job, directory, stem, settings, spec, cancelled))

    async def _video(self, session, job, directory, stem, settings, spec, cancelled):
        try:
            with tempfile.TemporaryDirectory(prefix="ust-video-") as work:
                source = await asyncio.to_thread(prepare_video, self.youtube, self.ffmpeg(), settings,
                                                 dict(session), work, cancelled)
                if cancelled.is_set() or spec != video_spec(session, self.settings()):
                    return
                name = f"{stem}{Path(source).suffix.lower()}"
                output = session["song_output"]
                previous = output.get("video", {})
                # Publish a file of the new quality before switching the chart's reference.
                await asyncio.to_thread(export_file, str(directory / name), source)
                output["video"] = {"spec": spec, "name": name}
                if previous.get("name") and previous["name"] != name:
                    output["obsolete_video"] = previous["name"]
                self.persist(session["id"])
        except Exception as error:
            if not cancelled.is_set():
                job["failed_video"] = spec
                job["video_status"] = str(error)
        finally:
            job.pop("video_job", None)
            self.schedule(session)
