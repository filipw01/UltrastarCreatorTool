import asyncio
import io

from fastapi import HTTPException, UploadFile
import pytest


@pytest.mark.parametrize("origin", ["https://other.invalid", "null"])
def test_queue_upload_rejects_foreign_origins_before_creating_a_project(tmp_path, monkeypatch, origin):
    import main

    sessions = {}
    monkeypatch.setattr(main, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(main, "sessions", sessions)
    upload = UploadFile(io.BytesIO(b"audio"), filename="Singer - Song.wav")

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.upload_audio(upload, queue_language="en", origin=origin))

    assert error.value.status_code == 403
    assert not list(tmp_path.iterdir())
    assert not sessions
