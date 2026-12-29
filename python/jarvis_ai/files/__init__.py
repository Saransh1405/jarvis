"""Files people attach and Jarvis makes: private storage, a record of each, and limits per plan."""

import logging

from jarvis_ai.files.look import FileError
from jarvis_ai.files.service import Files
from jarvis_ai.files.storage import build_storage
from jarvis_ai.files.store import FilesRepository, InMemoryFiles, files_store
from jarvis_ai.files.transcribe import GeminiTranscriber

logger = logging.getLogger(__name__)


def build_files(settings, pool, billing, embedder=None) -> Files | None:
    """None = files are off, because no storage is set up."""
    storage = build_storage(settings)
    if storage is None:
        return None
    billing.files_on = True
    return Files(files_store(pool), storage, billing, embedder)


def build_recordings(settings, billing, meter=None, files=None) -> None:
    """Listening to recordings. Off unless a company for it is set up, and files are on."""
    if not settings.recording_provider or files is None:
        return
    if not settings.gemini_api_key:
        logger.error("recordings are off: RECORDING_PROVIDER=gemini needs GEMINI_API_KEY")
        return
    billing.recordings_on = True
    files.transcriber, files.meter = GeminiTranscriber(settings.gemini_api_key, settings.transcribe_model), meter


__all__ = ["FileError", "Files", "FilesRepository", "InMemoryFiles", "build_files", "build_recordings"]
