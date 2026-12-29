"""Short videos made from words, pictures or another video: one class per company, made in the background, and a strict limit per plan."""

import logging

from jarvis_ai.videos.providers import GeminiVideos, VideoError
from jarvis_ai.videos.service import SHAPES, VIDEO_JOB_KIND, Videos

logger = logging.getLogger(__name__)


def build_videos(settings, billing, meter=None, files=None, notifier=None) -> Videos | None:
    """None = off. Videos are kept with the user's files, so they need those too. notifier = who tells the user when one is ready."""
    if not settings.video_provider or files is None:
        return None
    if not settings.gemini_api_key:
        logger.error("videos are off: VIDEO_PROVIDER=gemini needs GEMINI_API_KEY")
        return None
    billing.videos_on = True
    files.videos = Videos(GeminiVideos(settings.gemini_api_key, settings.video_model), files, billing, meter, notifier)
    return files.videos


__all__ = ["SHAPES", "VIDEO_JOB_KIND", "GeminiVideos", "VideoError", "Videos", "build_videos"]
