"""Pictures made from words, or from other pictures: one class per company, and a limit per plan."""

import logging

from jarvis_ai.images.providers import GeminiImages, ImageError
from jarvis_ai.images.service import SHAPES, Images

logger = logging.getLogger(__name__)


def build_images(settings, billing, meter=None, files=None) -> Images | None:
    """None = off. Pictures are kept with the user's files, so they need those too."""
    if not settings.image_provider or files is None:
        return None
    if not settings.gemini_api_key:
        logger.error("images are off: IMAGE_PROVIDER=gemini needs GEMINI_API_KEY")
        return None
    billing.images_on = True
    files.images = Images(GeminiImages(settings.gemini_api_key, settings.image_model), files, billing, meter)
    return files.images


__all__ = ["SHAPES", "GeminiImages", "ImageError", "Images", "build_images"]
