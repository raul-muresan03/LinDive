"""Model providers. Every provider returns the same PlannedAction contract."""

from lindive.providers.base import Provider
from lindive.providers.cloud import OpenAICompatibleProvider
from lindive.providers.fake import FakeProvider
from lindive.providers.ollama import OllamaProvider

__all__ = ["FakeProvider", "OllamaProvider", "OpenAICompatibleProvider", "Provider"]
