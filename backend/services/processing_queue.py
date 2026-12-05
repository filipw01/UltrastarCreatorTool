"""One background worker for song projects added from the launcher."""

import asyncio
import time

from services.hyphenation import hyphenate_lyrics
from services.lyrics_sources import merge


ACTIVE = {'waiting', 'downloading', 'separating', 'lyrics', 'generating'}


def queue_active(session):
    return session.get('processing_queue', {}).get('state') in ACTIVE


class ProcessingQueue:
    def __init__(self, sessions, save, separate, find_lyrics, submit, generate, download=None):
        self.sessions = sessions
        self.save = save
        self.separate = separate
        self.find_lyrics = find_lyrics
        self.submit = submit
        self.generate = generate
        self.download = download
        self.worker = None

    def enqueue(self, session, filename, language):
        session['language'] = language
        session['processing_queue'] = {'filename': filename, 'added': time.time(), 'state': 'waiting'}
        self.save(session['id'])
        self.start()

    def start(self):
        """Called on enqueue and after persisted sessions have been restored at startup."""
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(self._drain())

    def _set_state(self, session, state, error=None):
        item = session['processing_queue']
        item['state'] = state
        if error:
            item['error'] = error
        self.save(session['id'])

    async def _drain(self):
        while True:
            # Stage transitions and new submissions all happen on the server's event loop.
            active = (s for s in self.sessions.values() if queue_active(s))
            session = min(active, key=lambda s: s['processing_queue']['added'], default=None)
            if session is None:
                return
            try:
                # A restart resumes from the last saved stage. A finished chart is never regenerated.
                if not session.get('result'):
                    await self._process(session)
                self._set_state(session, 'ready')
            except Exception as exc:
                message = getattr(exc, 'detail', '') or str(exc) or type(exc).__name__
                self._set_state(session, 'failed', str(message))

    async def _process(self, session):
        sid = session['id']
        if session.get('youtube_download_id') and not session.get('original_audio'):
            self._set_state(session, 'downloading')
            await self.download(session)
            self.save(sid)
        if not session.get('vocal_audio'):
            self._set_state(session, 'separating')
            await self.separate(sid)
        if not session.get('lyrics'):
            self._set_state(session, 'lyrics')
            artist, title = session.get('artist'), session.get('title')
            if not artist or not title:
                raise ValueError('Artist and title are needed to find lyrics. Open this song to enter them.')
            match = await self.find_lyrics(sid, artist, title)
            if not match['found'] or not (match.get('text') or '').strip():
                raise ValueError('No matching lyrics on LRCLIB. Open this song to choose or enter lyrics.')
            text = match['text']
            session['lyrics_sources'] = merge(session.get('lyrics_sources') or {}, {
                'sides': {'left': {'lrclib': {'text': text, 'info': {'message': f'{artist} – {title} on LRCLIB'}}}},
                'tabs': {'left': 'lrclib'},
            })
            language = session['language']
            split = await asyncio.to_thread(hyphenate_lyrics, text, language, session.get('language2'))
            await self.submit(sid, split['hyphenated'], artist, title, language)
        self._set_state(session, 'generating')
        await asyncio.to_thread(self.generate, sid)

    def items(self):
        items = []
        for session in self.sessions.values():
            item = session.get('processing_queue')
            if item:
                result = session.get('result')
                row = {**item, 'id': session['id'], 'artist': session.get('artist'), 'title': session.get('title'),
                       'alignment': (result or {}).get('alignment_method'), 'progress': session.get('generation_progress')}
                # The worker may have failed before the user completed the chart manually.
                if row['state'] == 'failed' and result is not None:
                    row['state'] = 'ready'
                    row.pop('error', None)
                items.append(row)
        return sorted(items, key=lambda item: item['added'])
