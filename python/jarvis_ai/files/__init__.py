"""Files people attach and Jarvis makes: private storage, a record of each, and limits per plan."""

from jarvis_ai.files.look import FileError
from jarvis_ai.files.service import Files
from jarvis_ai.files.storage import build_storage
from jarvis_ai.files.store import FilesRepository, InMemoryFiles, files_store


def build_files(settings, pool, billing, embedder=None) -> Files | None:
    """None = files are off, because no storage is set up."""
    storage = build_storage(settings)
    if storage is None:
        return None
    billing.files_on = True
    return Files(files_store(pool), storage, billing, embedder)


__all__ = ["FileError", "Files", "FilesRepository", "InMemoryFiles", "build_files"]
