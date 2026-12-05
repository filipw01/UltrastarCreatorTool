"""Launcher batch processing uses real session, lyric, and resume logic with the external stages stubbed."""

import asyncio
import io
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from fastapi import HTTPException, UploadFile
import pytest

from services.processing_queue import ProcessingQueue


def test_queued_uploads_run_in_order_and_a_missing_match_keeps_the_next_song_running(tmp_path, monkeypatch):
    import main

    sessions = {}
    for key in ('UPLOAD_DIR', 'SESSIONS_DIR', 'DOWNLOADS_DIR'):
        directory = tmp_path / key
        directory.mkdir()
        monkeypatch.setattr(main, key, str(directory))
    monkeypatch.setattr(main, 'sessions', sessions)
    monkeypatch.setattr(main, '_ffprobe_path', lambda: None)
    monkeypatch.setattr(main, '_normalize_audio_to_wav', lambda path, name: (path, name))

    async def run():
        allow_separation = asyncio.Event()
        calls = []

        async def separate(sid):
            calls.append(('separate', sid))
            await allow_separation.wait()
            sessions[sid]['vocal_audio'] = sessions[sid]['original_audio']

        async def find(sid, artist, title):
            calls.append(('find', sid))
            assert artist == 'Singer'
            if title == 'Missing':
                return {'found': False, 'candidates': [{'text': 'Different song'}]}
            return {'found': True, 'text': 'Away again'}

        def generate(sid):
            calls.append(('generate', sid))
            assert sessions[sid]['lyrics'].lower() == 'a-way a-gain'
            assert sessions[sid]['parsed_lyrics']
            sessions[sid]['result'] = {'alignment_method': 'Forced alignment'}

        queue = ProcessingQueue(sessions, main.save_session, separate, find, main.submit_lyrics, generate)
        monkeypatch.setattr(main, 'processing_queue', queue)
        ids = []
        for title in ('First', 'Missing', 'Third'):
            file = UploadFile(io.BytesIO(b'audio'), filename=f'Singer - {title}.mp3')
            response = await main.upload_audio(file, queue_language='en')
            ids.append(response['session_id'])
        first, missing, third = ids
        assert all(item['queue_active'] for item in (await main.list_all_sessions())['sessions'])
        for action in (main.delete_session_endpoint, main.resume_specific_session):
            with pytest.raises(HTTPException) as error:
                await action(first)
            assert error.value.status_code == 409
        allow_separation.set()
        await queue.worker
        assert calls == [('separate', first), ('find', first), ('generate', first),
                         ('separate', missing), ('find', missing), ('separate', third), ('find', third), ('generate', third)]
        assert [item['state'] for item in (await main.get_processing_queue())['items']] == ['ready', 'failed', 'ready']
        assert 'No matching lyrics' in sessions[missing]['processing_queue']['error']
        assert not any(item['queue_active'] for item in (await main.list_all_sessions())['sessions'])
        assert json.loads((await main.resume_specific_session(first)).body)['has_result']
        assert sessions[first]['lyrics_sources']['sides']['left']['lrclib']['text'] == 'Away again'
        sessions.clear()
        main.load_sessions()
        assert [item['state'] for item in queue.items()] == ['ready', 'failed', 'ready']
        assert json.loads((await main.resume_specific_session(third)).body)['has_result']

    asyncio.run(run())


def test_restart_finishes_partial_jobs_without_repeating_completed_stages():
    sessions = {
        'done': {'id': 'done', 'processing_queue': {'state': 'generating', 'added': 1}, 'result': {'txt_file': 'done.txt'}},
        'partial': {'id': 'partial', 'processing_queue': {'state': 'generating', 'added': 2},
                    'vocal_audio': 'vocals.wav', 'lyrics': 'hello'},
    }
    separate, find, submit, generate = AsyncMock(), AsyncMock(), AsyncMock(), Mock()
    queue = ProcessingQueue(sessions, Mock(), separate, find, submit, generate)

    async def restart():
        queue.start()
        await queue.worker

    asyncio.run(restart())
    separate.assert_not_called()
    find.assert_not_called()
    submit.assert_not_called()
    generate.assert_called_once_with('partial')
    assert [item['state'] for item in queue.items()] == ['ready', 'ready']


def test_manually_generated_chart_is_ready_for_review_after_queue_failure(tmp_path, monkeypatch):
    import main
    from services import bpm_detection

    vocals = tmp_path / 'vocals.wav'
    vocals.touch()
    session = {'id': 'song', 'vocal_audio': str(vocals), 'artist': 'Singer', 'title': 'Song',
               'processing_queue': {'state': 'failed', 'added': 1, 'error': 'No matching lyrics'}}
    sessions = {'song': session}
    monkeypatch.setattr(main, 'sessions', sessions)
    monkeypatch.setattr(main.processing_queue, 'sessions', sessions)
    monkeypatch.setattr(main, 'DOWNLOADS_DIR', str(tmp_path))
    monkeypatch.setattr(main, 'SESSIONS_DIR', str(tmp_path))
    monkeypatch.setattr(bpm_detection, 'detect_bpm', Mock(return_value=120))
    monkeypatch.setattr(bpm_detection, 'get_audio_duration', Mock(return_value=30))
    monkeypatch.setattr(bpm_detection, 'detect_beat_phase', Mock(return_value=0))

    assert main.processing_queue.items()[0]['state'] == 'failed'
    main.generate_lyrics_only('song')
    sessions.clear()
    main.load_sessions()
    row, = asyncio.run(main.get_processing_queue())['items']
    assert row['state'] == 'ready'
    assert 'error' not in row
    assert row['alignment'] == sessions['song']['result']['alignment_method']
    assert json.loads(asyncio.run(main.resume_specific_session('song')).body)['has_result']


def test_confirming_youtube_persists_a_job_before_downloading(tmp_path, monkeypatch):
    import main
    from starlette.requests import Request

    sessions = {}
    monkeypatch.setattr(main, 'sessions', sessions)
    monkeypatch.setattr(main, 'SESSIONS_DIR', str(tmp_path))
    download = AsyncMock()
    queue = ProcessingQueue(sessions, main.save_session, None, None, None, None, download)
    monkeypatch.setattr(queue, 'start', Mock())
    monkeypatch.setattr(main, 'processing_queue', queue)

    def request(origin):
        return Request({'type': 'http', 'headers': [(b'origin', origin)]})

    async def confirm():
        url = 'https://youtu.be/abcdefghijk'
        with pytest.raises(HTTPException) as error:
            await main.queue_youtube_song(request(b'https://other.invalid'), url, 'Singer', 'Song', 'en')
        assert error.value.status_code == 403
        assert queue.items() == []

        app = request(b'tauri://localhost')
        with pytest.raises(HTTPException) as error:
            await main.queue_youtube_song(app, 'https://example.com/song', 'Singer', 'Song', 'en')
        assert error.value.status_code == 400
        return await main.queue_youtube_song(app, url, 'Singer', 'Corrected', 'en', 'de')

    sid = asyncio.run(confirm())['session_id']
    queue.start.assert_called_once()
    download.assert_not_awaited()
    row, = queue.items()
    assert (row['id'], row['state'], row['artist'], row['title']) == (sid, 'waiting', 'Singer', 'Corrected')
    persisted = json.loads((tmp_path / (sid + '.json')).read_text())
    assert persisted['song_confirmed'] and persisted['language'] == 'en' and persisted['language2'] == 'de'
    assert persisted['youtube_url'] == 'https://www.youtube.com/watch?v=abcdefghijk'
    assert persisted['original_audio'] is None


def test_restarted_youtube_queue_downloads_before_separating_and_reuses_saved_audio():
    sessions = {
        'pending': {'id': 'pending', 'youtube_download_id': 'abcdefghijk',
                    'processing_queue': {'state': 'downloading', 'added': 1}, 'lyrics': 'hello'},
        'downloaded': {'id': 'downloaded', 'youtube_download_id': 'abcdefghijk', 'original_audio': 'other.wav',
                       'processing_queue': {'state': 'separating', 'added': 2}, 'lyrics': 'hello'},
    }
    events = []

    async def download(session):
        assert session['processing_queue']['state'] == 'downloading'
        events.append(('download', session['id']))
        session['original_audio'] = 'download.wav'

    async def separate(sid):
        events.append(('separate', sid, sessions[sid]['original_audio']))

    queue = ProcessingQueue(sessions, Mock(), separate, None, None, Mock(), download)

    async def restart():
        queue.start()
        await queue.worker

    asyncio.run(restart())
    assert events == [('download', 'pending'), ('separate', 'pending', 'download.wav'),
                      ('separate', 'downloaded', 'other.wav')]
    assert [item['state'] for item in queue.items()] == ['ready', 'ready']


def test_queued_download_names_the_audio_after_the_confirmed_song(tmp_path, monkeypatch):
    import main

    def download(vid, folder):
        assert vid == 'abcdefghijk'
        path = Path(folder, 'youtube_audio.wav')
        path.write_bytes(b'audio')
        return str(path)

    monkeypatch.setattr(main, 'UPLOAD_DIR', str(tmp_path))
    monkeypatch.setattr(main, '_youtube', lambda: Mock(download_audio=download))
    monkeypatch.setattr(main, '_normalize_audio_to_wav', lambda path, name: (path, name))
    session = {'id': 'job', 'artist': 'Singer', 'title': 'Corrected', 'language': 'en',
               'youtube_download_id': 'abcdefghijk'}

    asyncio.run(main._download_queued_song(session))
    assert session['filename'] == 'Singer - Corrected.wav'
    assert Path(session['original_audio']).read_bytes() == b'audio'
    assert (session['artist'], session['title'], session['language']) == ('Singer', 'Corrected', 'en')
